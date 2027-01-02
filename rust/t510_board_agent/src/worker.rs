//! One owned worker per board hardware gate. Losing a request loses the worker;
//! no request whose result is unknown is replayed or routed to a fallback.
use crate::config::AgentConfig;
use serde_json::{json, Value};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::process::{Child, ChildStdin, ChildStdout, Command};
use tokio::sync::Mutex;
const PROTOCOL: &str = "T510_SCIENCE_WORKER_V1";
const LIMIT: usize = 8 * 1024 * 1024;

pub fn supported(name: &str) -> bool {
    matches!(
        name,
        "integrity-status"
            | "controller-idle"
            | "adc-idle"
            | "adc-capture"
            | "receiver-workpoint"
            | "source-workpoint"
            | "routing-status"
            | "routing-configure"
            | "flow-routing-status"
            | "flow-routing-configure"
            | "time-evidence"
            | "start"
            | "stop"
            | "stop-control"
            | "maintenance-receiver-status"
            | "maintenance-source-status"
            | "maintenance-receiver-append"
            | "maintenance-source-append"
            | "science-operation-status"
            | "independent-capabilities"
            | "independent-receiver-configuration"
            | "independent-receiver-configure"
            | "independent-pps-status"
            | "independent-receiver-status"
            | "independent-source-status"
            | "independent-source-configure"
            | "independent-source-output"
            | "independent-source-prepare"
            | "independent-receiver-load"
            | "independent-receiver-commit"
            | "independent-receiver-cancel"
            | "independent-receiver-reset"
            | "independent-source-load"
            | "independent-source-commit"
            | "independent-source-cancel"
            | "independent-source-reset"
            | "status"
            | "correction-status"
            | "gain-status"
            | "gain-apply"
            | "dsa-apply"
            | "sync-prepare"
            | "sync-arm"
            | "sync-abort"
            | "calibration-status"
            | "ocb1-status"
            | "clock-diagnostic-status"
            | "output-load-status"
            | "rfdc-power-status"
            | "sync-status"
            | "sync-progress"
            | "science-status"
            | "tracking-status"
            | "source-status"
            | "timing-status"
            | "tracking-load"
            | "tracking-commit"
            | "tracking-cancel"
            | "source-configure"
            | "timing-marker"
            | "timing-capture"
            | "timing-qualify"
            | "timing-reuse"
    )
}
struct Worker { child: Child, input: ChildStdin, output: BufReader<ChildStdout> }
#[derive(Default)]
pub struct Pool { process: Mutex<Option<Worker>>, sequence: AtomicU64, spawns: AtomicU64 }
impl Pool {
    pub async fn invalidate(&self) {
        if let Some(mut worker)=self.process.lock().await.take() { let _=worker.child.kill().await;let _=worker.child.wait().await; }
    }
    pub async fn diagnostics(&self)->Value {
        let g=self.process.lock().await;
        json!({"protocol":PROTOCOL,"worker_pid":g.as_ref().and_then(|w|w.child.id()),"spawns":self.spawns.load(Ordering::Relaxed),"requests":self.sequence.load(Ordering::Relaxed),"fallback":false})
    }
    pub async fn invoke(&self,cfg:&AgentConfig,command:&str,envelope:Value,seconds:u64)->Result<(i32,Value,String),String> {
        let mut slot=self.process.lock().await;
        // Taking ownership also handles cancellation: Child.kill_on_drop closes
        // this exchange instead of letting a later request consume its reply.
        if let Some(w)=slot.as_mut(){
            if w.child.try_wait().map_err(|e|e.to_string())?.is_some(){*slot=None;}
        }
        let cold=slot.is_none();
        tracing::debug!(command, cold, "science worker dispatch");
        let mut worker=if let Some(w)=slot.take(){w}else{
            let mut child=Command::new(&cfg.python_executable).arg(&cfg.helper_path).arg("--worker")
                .env("PYTHONPATH",&cfg.helper_pythonpath).env("PYTHONDONTWRITEBYTECODE","1").env("PYTHONUNBUFFERED","1").env("XILINX_XRT","/usr")
                .stdin(std::process::Stdio::piped()).stdout(std::process::Stdio::piped()).stderr(std::process::Stdio::inherit()).kill_on_drop(true).spawn().map_err(|e|e.to_string())?;
            self.spawns.fetch_add(1,Ordering::Relaxed);
            let input=child.stdin.take().unwrap();let output=BufReader::new(child.stdout.take().unwrap());Worker{child,input,output}
        };
        let sequence=self.sequence.fetch_add(1,Ordering::Relaxed).to_string();
        let mut bytes=serde_json::to_vec(&json!({"protocol":PROTOCOL,"sequence":sequence,"command":command,"envelope":envelope})).map_err(|e|e.to_string())?;
        if bytes.len()>LIMIT {return Err("worker request too large; outcome not executed".into())}
        bytes.push(b'\n');
        // Importing the PYNQ driver and opening existing mappings is a cold
        // start. The resident exchanges retain their ordinary short deadline.
        let budget = if cold { seconds.max(30) } else { seconds };
        let reply=tokio::time::timeout(Duration::from_secs(budget),async {
            worker.input.write_all(&bytes).await.map_err(|e|e.to_string())?;worker.input.flush().await.map_err(|e|e.to_string())?;
            let mut consumed=0;
            loop {
                let mut line=String::new();
                let n=(&mut worker.output).take((LIMIT+1) as u64).read_line(&mut line).await.map_err(|e|e.to_string())?;
                consumed+=n;
                if n==0{return Err("worker exited; outcome unknown; reconcile journal".to_string())}
                if consumed>LIMIT{return Err("worker output exceeds bound; outcome unknown".to_string())}
                let Ok(value)=serde_json::from_str::<Value>(&line)else{continue};
                if value["protocol"]!=PROTOCOL {continue}
                if value["sequence"]!=sequence {return Err("worker response identity mismatch; outcome unknown".to_string())}
                let code=value["exit_code"].as_i64().filter(|n|(0..=255).contains(n)).ok_or("worker exit code missing")? as i32;
                let payload=value.get("payload").cloned().ok_or("worker payload missing")?;
                return Ok((code,payload,value["stderr"].as_str().unwrap_or("").to_owned()));
            }
        }).await.map_err(|_|"worker timed out; outcome unknown; reconcile before new writes".to_string())??;
        *slot=Some(worker);
        Ok(reply)
    }
}

#[cfg(test)]
mod tests {
 use super::*;
 fn fixture()->(tempfile::TempDir,AgentConfig){
  let d=tempfile::TempDir::new().unwrap();let helper=d.path().join("worker.py");
  std::fs::write(&helper,r#"import sys,json,os,time
for line in sys.stdin:
 r=json.loads(line);mode=r['envelope'].get('mode','read')
 if mode=='slow':time.sleep(1)
 seq='wrong' if mode=='wrong' else r['sequence']
 print(json.dumps({'protocol':'T510_SCIENCE_WORKER_V1','sequence':seq,'exit_code':0,'payload':{'ok':True,'result':{'pid':os.getpid(),'sequence':r['sequence'],'mapping_estimates':[182.74228306493342,0.9797322879018769]}},'stderr':''}),flush=True)
"#).unwrap();
  let c=AgentConfig{listen:"127.0.0.1:0".into(),management_interface:"lo".into(),python_executable:"/usr/bin/python3".into(),helper_path:helper,helper_pythonpath:d.path().into(),default_bitstream_id:"fengine-current".into(),diagnostic_only:false,science_worker:true,configure_timeout_seconds:10,operation_timeout_seconds:10,bitstreams:vec![]};(d,c)
 }
 #[tokio::test]
 async fn preserves_python_timing_estimates_exactly_for_mapping_digest(){
  let (_d,c)=fixture();let pool=Pool::default();
  let reply=pool.invoke(&c,"timing-status",json!({}),2).await.unwrap();
  let serialized=serde_json::to_string(&reply.1["result"]["mapping_estimates"]).unwrap();
  assert_eq!(serialized,"[182.74228306493342,0.9797322879018769]");
 }
 #[tokio::test]
 async fn reuses_one_process_and_explicit_configuration_invalidates_it(){
  let (_d,c)=fixture();let pool=Pool::default();
  let a=pool.invoke(&c,"tracking-status",json!({}),2).await.unwrap();let b=pool.invoke(&c,"tracking-status",json!({}),2).await.unwrap();
  assert_eq!(a.1["result"]["pid"],b.1["result"]["pid"]);assert_eq!(pool.diagnostics().await["spawns"],1);
  pool.invalidate().await;let next=pool.invoke(&c,"tracking-status",json!({}),2).await.unwrap();assert_ne!(a.1["result"]["pid"],next.1["result"]["pid"]);assert_eq!(pool.diagnostics().await["spawns"],2);
 }
 #[tokio::test]
 async fn hot_gain_and_sync_share_the_supervised_worker() {
    let (_d, c) = fixture();
    let pool = Pool::default();
    for name in ["gain-status", "gain-apply", "gain-status", "sync-prepare",
                 "sync-arm", "independent-receiver-commit", "dsa-apply", "sync-abort"] {
        assert!(supported(name));
        pool.invoke(&c, name, json!({}), 2).await.unwrap();
    }
    assert_eq!(pool.diagnostics().await["spawns"], 1);
    assert!(!supported("configure"));
 }
 #[tokio::test]
 async fn maintenance_read_can_warm_once_and_then_reuse_the_worker(){
  let (_d,c)=fixture();let pool=Pool::default();
  let first=pool.invoke(&c,"maintenance-receiver-status",json!({"mode":"slow"}),0).await.unwrap();
  let next=pool.invoke(&c,"maintenance-receiver-status",json!({}),1).await.unwrap();
  assert_eq!(first.1["result"]["pid"],next.1["result"]["pid"]);
  assert_eq!(pool.diagnostics().await["spawns"],1);
 }
 #[tokio::test]
 async fn canceled_exchange_kills_worker_and_never_consumes_a_stale_reply(){
  let (_d,c)=fixture();let pool=Pool::default();
  assert!(tokio::time::timeout(Duration::from_millis(40),pool.invoke(&c,"tracking-load",json!({"mode":"slow"}),5)).await.is_err());
  let b=pool.invoke(&c,"tracking-status",json!({}),2).await.unwrap();assert_eq!(b.1["result"]["sequence"],"1");let v=pool.diagnostics().await;assert_eq!(v["spawns"],2);assert_eq!(v["requests"],2);
 }
 #[tokio::test]
 async fn mismatched_response_is_unknown_without_replay_or_fallback(){
  let (_d,c)=fixture();let pool=Pool::default();assert!(pool.invoke(&c,"tracking-load",json!({"mode":"wrong"}),2).await.unwrap_err().contains("identity mismatch"));
  assert!(pool.diagnostics().await["worker_pid"].is_null());assert_eq!(pool.diagnostics().await["requests"],1);
 }
}
