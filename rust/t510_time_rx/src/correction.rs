//! Small live correlation monitor. Packet workers own their accumulators;
//! control I/O and disk writes never run in a packet-receive callback.
use crate::{T510Header, RAW_SAMPLE_RATE_HZ};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::VecDeque;
use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::PathBuf;
use std::sync::{Arc, Mutex, RwLock, mpsc};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct MonitorConfig {
    pub reference: usize,
    pub target: usize,
    pub bins: Vec<u16>,
    #[serde(default)] pub enabled: bool,
}
impl Default for MonitorConfig {
    fn default() -> Self { Self { reference:0,target:1,bins:vec![256],enabled:false } }
}
#[derive(Debug, Clone)]
struct ActiveConfig { config: MonitorConfig, directory: PathBuf }
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Row {
    pub sequence:u64, pub generation:u64, pub board_id:u16,
    pub correction_id:String, pub model_tag:String, pub configuration_crc32:u32,
    pub effective_sample0:String, pub sample0_start:String, pub sample0_end:String,
    pub model_reference_sample0:String, pub model_valid_until_sample0:String,
    pub source_epoch:String, pub source_model_id:String,
    pub data_time_s:f64, pub sample_rate_hz:u32, pub bin:u16,
    pub baseband_hz:f64, pub reference:usize, pub target:usize,
    pub n_valid:u64, pub n_invalid:u64, pub gaps:u64,
    pub cross_re:f64, pub cross_im:f64, pub power_reference:f64, pub power_target:f64,
    pub phase_deg:Option<f64>, pub unwrapped_phase_deg:Option<f64>,
    pub coherence_amplitude:Option<f64>, pub snr_db:Option<f64>,
}
#[derive(Debug, Default)]
struct Bucket {
    key:Option<(u64,crate::CorrectionIdentity,u16,u64,u64,u32)>, first:Option<T510Header>, last:Option<T510Header>,
    n:u64, invalid:u64, gaps:u64, re:f64, im:f64, pa:f64, pb:f64, noise:f64,
    previous_phase:Option<f64>, unwrapped:f64,
}
#[derive(Debug, Default)]
pub struct Worker {
    generation:u64, config:Option<ActiveConfig>, buckets:Vec<Bucket>,
    previous:[Option<(u64,u32,u64)>;16],
}
#[derive(Debug)]
pub struct Monitor {
    generation:AtomicU64, sequence:AtomicU64,
    config:RwLock<ActiveConfig>, rows:Mutex<VecDeque<Row>>,
    root:PathBuf, agent_url:Option<String>,
    log:mpsc::SyncSender<LogMessage>, log_errors:Arc<AtomicU64>,
    events:Mutex<VecDeque<Value>>,
}
#[derive(Debug)]
enum LogMessage { Record(PathBuf,Value), Flush(mpsc::Sender<()>) }
impl Monitor {
    pub fn new(root:PathBuf, agent_url:Option<String>) -> Self {
        let (tx,rx)=mpsc::sync_channel::<LogMessage>(4096);
        let log_errors=Arc::new(AtomicU64::new(0)); let errors=log_errors.clone();
        std::thread::Builder::new().name("correction-journal".into()).spawn(move || {
            while let Ok(message)=rx.recv() {
                let (directory,value)=match message { LogMessage::Record(d,v)=>(d,v),LogMessage::Flush(ack)=>{let _=ack.send(());continue;} };
                let result=(|| -> std::io::Result<()> {
                    fs::create_dir_all(&directory)?;
                    let mut f=OpenOptions::new().create(true).append(true).open(directory.join("records.jsonl"))?;
                    serde_json::to_writer(&mut f,&value)?; f.write_all(b"\n")
                })();
                if result.is_err() { errors.fetch_add(1,Ordering::Relaxed); }
            }
        }).expect("correction journal worker");
        Self { generation:AtomicU64::new(0),sequence:AtomicU64::new(0),
            config:RwLock::new(ActiveConfig { config:MonitorConfig::default(),directory:root.clone() }),
            rows:Mutex::new(VecDeque::new()),root,agent_url,log:tx,log_errors,
            events:Mutex::new(VecDeque::new()) }
    }
    pub fn configure(&self, config:MonitorConfig) -> Result<Value,String> {
        if config.reference>7 || config.target>7 || config.reference==config.target || config.bins.is_empty() || config.bins.len()>8 ||
           config.bins.iter().any(|x| *x>=4096) || config.bins.iter().enumerate().any(|(i,x)| config.bins[..i].contains(x)) {
            return Err("choose two different inputs in 0..7 and 1..8 unique bins in 0..4095".into());
        }
        let stamp=SystemTime::now().duration_since(UNIX_EPOCH).map_err(|e| e.to_string())?.as_nanos();
        let directory=self.root.join(format!("correction-{stamp}"));
        fs::create_dir_all(&directory).map_err(|e| e.to_string())?;
        *self.config.write().map_err(|_| "monitor lock poisoned")?=ActiveConfig { config:config.clone(),directory:directory.clone() };
        let generation=self.generation.fetch_add(1,Ordering::AcqRel)+1;
        self.rows.lock().map_err(|_| "monitor lock poisoned")?.clear();
        self.event(json!({"kind":"monitor_config","generation":generation,"config":config,"directory":directory}));
        Ok(self.snapshot(0))
    }
    pub fn event(&self, value:Value) {
        if let Ok(mut events)=self.events.lock() { events.push_back(value.clone()); while events.len()>256 { events.pop_front(); } }
        if let Ok(config)=self.config.read() {
            if self.log.try_send(LogMessage::Record(config.directory.clone(),value)).is_err() { self.log_errors.fetch_add(1,Ordering::Relaxed); }
        }
    }
    pub fn proxy(&self, method:&str, body:&[u8]) -> Result<(u16,Value),String> {
        let base=self.agent_url.as_deref().ok_or("Board Agent address is not configured (--board-agent-url)")?;
        let authority=base.strip_prefix("http://").ok_or("Board Agent URL must use http://")?.trim_end_matches('/');
        if authority.contains('/') || authority.contains('@') || authority.contains(['\r','\n']) { return Err("invalid Board Agent URL".into()); }
        let host=if authority.contains(':') { authority.to_string() } else { format!("{authority}:80") };
        let address=host.to_socket_addrs().map_err(|e| e.to_string())?.next().ok_or("Board Agent DNS returned no address")?;
        let mut stream=TcpStream::connect_timeout(&address,Duration::from_secs(3)).map_err(|e| e.to_string())?;
        stream.set_read_timeout(Some(Duration::from_secs(30))).map_err(|e| e.to_string())?;
        stream.set_write_timeout(Some(Duration::from_secs(3))).map_err(|e| e.to_string())?;
        write!(stream,"{method} /api/v2/correction HTTP/1.1\r\nHost: {authority}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",body.len()).map_err(|e| e.to_string())?;
        stream.write_all(body).map_err(|e| e.to_string())?;
        let mut response=Vec::new(); stream.take(262145).read_to_end(&mut response).map_err(|e| e.to_string())?;
        if response.len()>262144 { return Err("oversized Board Agent response".into()); }
        let split=response.windows(4).position(|x| x==b"\r\n\r\n").ok_or("invalid Agent HTTP response")?;
        let header=std::str::from_utf8(&response[..split]).map_err(|e| e.to_string())?;
        let status=header.split_whitespace().nth(1).ok_or("missing HTTP status")?.parse::<u16>().map_err(|e| e.to_string())?;
        let value:Value=serde_json::from_slice(&response[split+4..]).map_err(|e| format!("Agent JSON: {e}"))?;
        self.event(json!({"kind":"hardware_control","method":method,"request":serde_json::from_slice::<Value>(body).ok(),"status":status,"response":value}));
        Ok((status,value))
    }
    pub fn snapshot(&self,since:u64) -> Value {
        self.live_snapshot(since,true,false)
    }
    pub fn live_snapshot(&self,since:u64,include_events:bool,latest:bool) -> Value {
        let config=self.config.read().unwrap();
        let rows=self.rows.lock().unwrap();
        let mut selected:Vec<&Row>=if latest {rows.iter().rev().filter(|r|r.sequence>since).take(512).collect()}
            else {rows.iter().filter(|r|r.sequence>since).take(512).collect()};
        if latest {selected.reverse();}
        let mut result=json!({"config":config.config,"directory":config.directory,"agent_configured":self.agent_url.is_some(),
            "generation":self.generation.load(Ordering::Acquire),"log_errors":self.log_errors.load(Ordering::Relaxed),
            "rows":selected,"last_sequence":rows.back().map(|r| r.sequence).unwrap_or(0)});
        if include_events {result["events"]=json!(self.events.lock().unwrap().iter().cloned().collect::<Vec<_>>());}
        result
    }
    pub fn export(&self) -> Result<Value,String> {
        let (tx,rx)=mpsc::channel();
        self.log.send(LogMessage::Flush(tx)).map_err(|e|e.to_string())?;
        rx.recv_timeout(Duration::from_secs(3)).map_err(|e|e.to_string())?;
        let directory=self.config.read().map_err(|_|"monitor lock poisoned")?.directory.clone();
        let raw=match fs::read(directory.join("records.jsonl")) { Ok(v)=>v,Err(e) if e.kind()==std::io::ErrorKind::NotFound=>Vec::new(),Err(e)=>return Err(e.to_string()) };
        // Export a complete prefix if the running journal is appending a row.
        let end=raw.iter().rposition(|b|*b==b'\n').map(|n|n+1).unwrap_or(0);
        let records=raw[..end].split(|b|*b==b'\n').filter(|s|!s.is_empty()).map(serde_json::from_slice::<Value>).collect::<Result<Vec<_>,_>>().map_err(|e|e.to_string())?;
        Ok(json!({"format":"T510_CORRECTION_EXPERIMENT_V1","directory":directory,"records":records,
            "log_errors":self.log_errors.load(Ordering::Relaxed),"snapshot":self.snapshot(0)}))
    }
    pub fn csv(&self) -> Result<String,String> {
        let mut result=String::from("sequence,correction_id,model_tag,crc32,sample0_start,sample0_end,bin,reference,target,n_valid,n_invalid,gaps,phase_deg,coherence_amplitude,power_reference,power_target,snr_db,row_kind,duration_s,baseline_correction_id,baseline_sample0_start,baseline_sample0_end,theory_deg,measured_delta_deg,phase_error_deg,power_reference_change_db,power_target_change_db,status,errors_json,hardware_readback_json,baseline_json\n");
        let exported=self.export()?;
        let records=exported["records"].as_array().ok_or("missing records")?;
        let common=["sequence","correction_id","model_tag","configuration_crc32","sample0_start","sample0_end","bin","reference","target","n_valid","n_invalid","gaps","phase_deg","coherence_amplitude","power_reference","power_target","snr_db"];
        let extra=["duration_s","baseline_correction_id","baseline_sample0_start","baseline_sample0_end","theory_deg","measured_delta_deg","phase_error_deg","power_reference_change_db","power_target_change_db","status","errors","hardware_readback","baseline"];
        for record in records {
            let (kind,row)=if record["kind"]=="measurement" { ("measurement",&record["row"]) }
                else if record["kind"]=="operator_event" && record["event"]["type"]=="comparison" {
                    ("comparison",&record["event"]["comparison"])
                } else {continue;};
            let mut cells:Vec<String>=common.iter().map(|k|csv_cell(&row[*k])).collect();
            cells.push(kind.into());
            cells.extend(extra.iter().map(|k|csv_cell(&row[*k])));
            result.push_str(&cells.join(","));result.push('\n');
        }
        Ok(result)
    }
    fn publish(&self,generation:u64, config:&ActiveConfig, bin:u16,bucket:&mut Bucket) {
        let (Some(first),Some(last))=(bucket.first,bucket.last) else { return; };
        let n=bucket.n as f64;
        let phase=(bucket.n>0 && bucket.re.hypot(bucket.im)>0.0).then(|| bucket.im.atan2(bucket.re).to_degrees());
        if let Some(p)=phase {
            bucket.unwrapped=match bucket.previous_phase { Some(old)=>bucket.unwrapped+(p-old+180.0).rem_euclid(360.0)-180.0,None=>p };
            bucket.previous_phase=Some(p);
        }
        let signed=if bin<2048 { bin as i32 } else { bin as i32-4096 };
        let row=Row { sequence:self.sequence.fetch_add(1,Ordering::Relaxed)+1,generation,board_id:first.board_id,
            correction_id:first.correction_id.to_string(),model_tag:first.correction_model_tag.to_string(),configuration_crc32:first.correction_crc32,
            effective_sample0:first.correction_effective_sample0.to_string(),sample0_start:first.sample0.to_string(),sample0_end:last.sample0.to_string(),
            model_reference_sample0:first.model_reference_sample0.to_string(),model_valid_until_sample0:first.model_valid_until_sample0.to_string(),
            source_epoch:first.source_epoch.to_string(),source_model_id:first.source_model_id.to_string(),
            data_time_s:first.sample0 as f64/RAW_SAMPLE_RATE_HZ,sample_rate_hz:first.spec_sample_rate_hz,bin,
            baseband_hz:signed as f64*first.spec_sample_rate_hz as f64/4096.0,reference:config.config.reference,target:config.config.target,
            n_valid:bucket.n,n_invalid:bucket.invalid,gaps:bucket.gaps,
            cross_re:if n>0.0 {bucket.re/n} else {0.0},cross_im:if n>0.0 {bucket.im/n} else {0.0},
            power_reference:if n>0.0 {bucket.pa/n} else {0.0},power_target:if n>0.0 {bucket.pb/n} else {0.0},
            phase_deg:phase,unwrapped_phase_deg:phase.map(|_| bucket.unwrapped),
            coherence_amplitude:(bucket.pa>0.0 && bucket.pb>0.0).then(|| (bucket.re.hypot(bucket.im)/(bucket.pa*bucket.pb).sqrt()).min(1.0)),
            snr_db:(bucket.noise>0.0 && bucket.pa>0.0 && bucket.pb>0.0).then(|| (10.0*((bucket.pa+bucket.pb)/bucket.noise).log10()).max(-300.0)) };
        if self.generation.load(Ordering::Acquire)==generation {
            let mut rows=self.rows.lock().unwrap(); rows.push_back(row.clone()); while rows.len()>4096 { rows.pop_front(); }
        }
        if self.log.try_send(LogMessage::Record(config.directory.clone(),json!({"kind":"measurement","row":row}))).is_err() { self.log_errors.fetch_add(1,Ordering::Relaxed); }
        let previous=bucket.previous_phase; let unwrapped=bucket.unwrapped;
        *bucket=Bucket::default(); bucket.previous_phase=previous; bucket.unwrapped=unwrapped;
    }
    pub fn ingest(&self,worker:&mut Worker,header:&T510Header,payload:&[u8]) {
        let generation=self.generation.load(Ordering::Acquire);
        if generation==0 { return; }
        if worker.generation!=generation {
            worker.generation=generation; worker.config=self.config.read().ok().map(|c| c.clone());
            worker.buckets=(0..worker.config.as_ref().map(|x|x.config.bins.len()).unwrap_or(0)).map(|_|Bucket::default()).collect();
            worker.previous=[None;16];
        }
        let Some(config)=worker.config.as_ref() else { return; };
        if !config.config.enabled || header.stream_type!=0 || header.block_index>=16 { return; }
        let block=header.block_index as usize;
        let step=if header.spec_sample_rate_hz==160_000_000 {8192} else {4096};
        let gap=worker.previous[block].is_some_and(|(s,q,f)| header.sample0!=s+step || header.seq_no!=q.wrapping_add(16) || header.frame_id!=f.wrapping_add(16));
        worker.previous[block]=Some((header.sample0,header.seq_no,header.frame_id));
        let read=|local:usize,adc:usize| -> Option<(f64,f64)> {
            let offset=header.header_bytes as usize+(local*8+adc)*4;
            let bytes=payload.get(offset..offset+4)?;
            Some((i16::from_le_bytes([bytes[0],bytes[1]]) as f64,i16::from_le_bytes([bytes[2],bytes[3]]) as f64))
        };
        for (index,&bin) in config.config.bins.iter().enumerate() {
            if (bin as u32)<header.chan0 || (bin as u32)>=header.chan0+header.chan_count as u32 { continue; }
            let bucket=&mut worker.buckets[index];
            let key=(header.sample0/32_000_000,header.correction_identity(),
                header.board_id,header.sync_generation,header.sync_observation_tag,header.spec_sample_rate_hz);
            if bucket.key.is_some_and(|old| old!=key) { self.publish(generation,config,bin,bucket); }
            bucket.key=Some(key); bucket.first.get_or_insert(*header); bucket.last=Some(*header); bucket.gaps+=u64::from(gap);
            if !header.correction_valid() { bucket.invalid+=1; continue; }
            let local=(bin as u32-header.chan0) as usize;
            let (Some((ar,ai)),Some((br,bi)))=(read(local,config.config.reference),read(local,config.config.target)) else { bucket.invalid+=1;continue; };
            bucket.n+=1; bucket.re+=br*ar+bi*ai; bucket.im+=bi*ar-br*ai;
            bucket.pa+=ar*ar+ai*ai; bucket.pb+=br*br+bi*bi;
            let mut noise=0.0; let mut count=0;
            for delta in [-8,-7,-6,-5,-4,-3,3,4,5,6,7,8] {
                let neighbor=local as i32+delta;
                if !(0..header.chan_count as i32).contains(&neighbor) || config.config.bins.contains(&((header.chan0 as i32+neighbor) as u16)) { continue; }
                if let (Some((a,b)),Some((c,d)))=(read(neighbor as usize,config.config.reference),read(neighbor as usize,config.config.target)) {
                    noise+=a*a+b*b+c*c+d*d; count+=1;
                }
            }
            if count>0 { bucket.noise+=noise/count as f64; }
        }
    }
}

fn csv_cell(value:&Value)->String {
    let text=match value { Value::Null=>String::new(),Value::String(s)=>s.clone(),
        Value::Number(n) if n.is_f64()=>n.as_f64().unwrap().to_string(),other=>other.to_string() };
    if text.contains([',','"','\n','\r']) {format!("\"{}\"",text.replace('"',"\"\""))} else {text}
}

#[cfg(test)]
mod tests {
    use super::*;
    fn header(frame:u64,id:u64,valid:bool)->T510Header {
        T510Header { version:4,header_bytes:160,board_id:1,stream_type:0,
            sample0:frame*4096,seq_no:(frame as u32)*16,frame_id:frame*16,
            chan0:256,chan_count:256,ninput:8,block_index:1,
            spec_sample_rate_hz:320_000_000,correction_id:id,
            correction_flags:if valid {1} else {2},..T510Header::default() }
    }
    fn payload()->Vec<u8> {
        let mut data=vec![0u8;160+8192];
        for local in 0..256 {
            for adc in 0..8 {
                let offset=160+(local*8+adc)*4;
                let (i,q): (i16,i16)=if local==0 && adc==0 {(1000,0)} else if local==0 && adc==1 {(0,1000)} else {(1,0)};
                data[offset..offset+2].copy_from_slice(&i.to_le_bytes());
                data[offset+2..offset+4].copy_from_slice(&q.to_le_bytes());
            }
        }
        data
    }
    #[test]
    fn comparison_export_preserves_theory_measurement_and_hardware_identity() {
        let root=std::env::temp_dir().join(format!("t510-correction-comparison-{}",std::process::id()));
        let monitor=Monitor::new(root.clone(),None);
        monitor.configure(MonitorConfig {reference:0,target:1,bins:vec![256],enabled:true}).unwrap();
        monitor.event(json!({"kind":"operator_event","event":{"type":"comparison","comparison":{
            "correction_id":"9007199254740993","model_tag":"0","configuration_crc32":123,"bin":256,
            "duration_s":2.0,"baseline_correction_id":"9007199254740992","theory_deg":90.0,
            "measured_delta_deg":89.75,"phase_error_deg":-0.25,"status":"PASS","errors":[],
            "hardware_readback":{"board_id":1,"correction_id":"9007199254740993"}}}}));
        let exported=monitor.export().unwrap();
        let comparison=&exported["records"].as_array().unwrap().iter().find(|v|v["kind"]=="operator_event").unwrap()["event"]["comparison"];
        assert_eq!(comparison["phase_error_deg"],-0.25);
        assert_eq!(comparison["hardware_readback"]["correction_id"],"9007199254740993");
        let csv=monitor.csv().unwrap();
        assert!(csv.starts_with("sequence,correction_id,model_tag,crc32,"));
        assert!(csv.contains("theory_deg,measured_delta_deg,phase_error_deg"));
        assert!(csv.contains(",comparison,2,9007199254740992,,,90,89.75,-0.25,"));
        assert!(csv.contains("\"{\"\"board_id\"\":1,\"\"correction_id\"\":\"\"9007199254740993\"\"}\""));
        drop(monitor);let _=fs::remove_dir_all(root);
    }

    #[test]
    fn real_cross_products_exclude_transitions_and_separate_models() {
        let root=std::env::temp_dir().join(format!("t510-correction-monitor-{}",std::process::id()));
        let monitor=Monitor::new(root.clone(),None);
        monitor.configure(MonitorConfig {reference:0,target:1,bins:vec![256],enabled:true}).unwrap();
        let mut worker=Worker::default(); let data=payload();
        for frame in 0..7814 {monitor.ingest(&mut worker,&header(frame,1,frame!=10),&data);}
        let snapshot=monitor.snapshot(0);
        let row=&snapshot["rows"][0];
        assert_eq!(row["n_valid"],7812); assert_eq!(row["n_invalid"],1); assert_eq!(row["gaps"],0);
        assert_eq!(row["phase_deg"],90.0); assert_eq!(row["coherence_amplitude"],1.0);
        assert!(row["snr_db"].as_f64().unwrap()>50.0);
        monitor.ingest(&mut worker,&header(7814,2,true),&data);
        monitor.ingest(&mut worker,&header(15625,2,true),&data);
        let all=monitor.snapshot(0);
        assert!(all["rows"].as_array().unwrap().iter().any(|r|r["correction_id"]=="2"));
        let exported=monitor.export().unwrap();
        assert!(exported["records"].as_array().unwrap().iter().any(|r|r["kind"]=="measurement"));
        assert_eq!(exported["log_errors"],0);
        assert!(monitor.csv().unwrap().contains(",7812,1,0,90,"));
        drop(monitor); let _=fs::remove_dir_all(root);
    }
    #[test]
    fn compact_live_reads_keep_latest_rows_without_discarding_journal_events() {
        let root=std::env::temp_dir().join(format!("t510-correction-live-{}",std::process::id()));
        let monitor=Monitor::new(root.clone(),None);
        monitor.configure(MonitorConfig {reference:0,target:1,bins:vec![256],enabled:true}).unwrap();
        let mut worker=Worker::default();let data=payload();
        for frame in 0..7814 {monitor.ingest(&mut worker,&header(frame,1,true),&data);}
        let mut template=monitor.rows.lock().unwrap().front().unwrap().clone();
        {
            let mut rows=monitor.rows.lock().unwrap();rows.clear();
            for sequence in 1..=600 {template.sequence=sequence;rows.push_back(template.clone());}
        }
        monitor.event(json!({"kind":"operator_event","event":{"type":"baseline","id":"keep"}}));
        let latest=monitor.live_snapshot(0,false,true);
        assert!(latest.get("events").is_none());
        assert_eq!(latest["rows"].as_array().unwrap().len(),512);
        assert_eq!(latest["rows"][0]["sequence"],89);
        assert_eq!(latest["rows"][511]["sequence"],600);
        assert_eq!(latest["rows"][0]["sample0_start"],template.sample0_start);
        let full=monitor.snapshot(0);
        assert_eq!(full["rows"][0]["sequence"],1);
        assert!(full["events"].as_array().unwrap().iter().any(|r|r["event"]["id"]=="keep"));
        let exported=monitor.export().unwrap();
        assert!(exported["records"].as_array().unwrap().iter().any(|r|r["event"]["id"]=="keep"));
        drop(monitor);let _=fs::remove_dir_all(root);
    }
    #[test]
    fn config_rejects_duplicate_bins_and_identical_inputs() {
        let monitor=Monitor::new(std::env::temp_dir().join("t510-correction-invalid"),None);
        assert!(monitor.configure(MonitorConfig {reference:0,target:0,bins:vec![256],enabled:true}).is_err());
        assert!(monitor.configure(MonitorConfig {reference:0,target:1,bins:vec![256,256],enabled:true}).is_err());
        assert!(monitor.proxy("GET",b"").is_err());
    }
    #[test]
    fn proxy_propagates_hardware_rejection_and_records_actual_response() {
        use std::net::TcpListener;
        let listener=TcpListener::bind("127.0.0.1:0").unwrap();
        let address=listener.local_addr().unwrap();
        let thread=std::thread::spawn(move || {
            let (mut stream,_)=listener.accept().unwrap();
            let mut request=Vec::new();
            loop { let mut b=[0u8;1]; stream.read_exact(&mut b).unwrap(); request.push(b[0]); if request.ends_with(b"\r\n\r\n") {break;} }
            assert!(std::str::from_utf8(&request).unwrap().starts_with("POST /api/v2/correction HTTP/1.1"));
            let mut body=[0u8;2];stream.read_exact(&mut body).unwrap();assert_eq!(&body,b"{}");
            let body=b"{\"error\":\"stale model\"}";
            write!(stream,"HTTP/1.1 409 Conflict\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",body.len()).unwrap();stream.write_all(body).unwrap();
        });
        let root=std::env::temp_dir().join(format!("t510-correction-proxy-{}",std::process::id()));
        let monitor=Monitor::new(root.clone(),Some(format!("http://{address}")));
        let (status,response)=monitor.proxy("POST",b"{}").unwrap();
        assert_eq!(status,409);assert_eq!(response["error"],"stale model");thread.join().unwrap();
        let export=monitor.export().unwrap();assert!(export["records"].as_array().unwrap().iter().any(|r|r["status"]==409));
        drop(monitor);let _=fs::remove_dir_all(root);
    }
}
