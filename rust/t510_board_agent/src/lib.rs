mod controller;
pub mod boot;
pub mod config;
pub mod model;
pub mod system;
mod worker;
mod request_log;
mod runtime_store;

use axum::body::Body;
use axum::extract::rejection::JsonRejection;
use axum::extract::{DefaultBodyLimit, Query, State, Request};
use axum::middleware::{self, Next};
use axum::http::{header, HeaderValue, StatusCode};
use axum::response::{Html, IntoResponse, Response};
use axum::routing::{get, post, put};
use axum::{Json, Router};
use config::{HelperBitstream, RuntimeConfig};
use model::{
    CalibrationRequest, ClockDiagnosticPrepareRequest, ClockDiagnosticRestoreRequest,
    ClockReference, ConfigureRequest, DacRequest, DiagnosticMutationRequest,
    ExpectedBoardRequest, GainRequest, CorrectionRequest, Ocb1Request, OutputLoadRequest, ScheduledSyncPrepareRequest,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use tokio::io::AsyncWriteExt;
use tokio::process::Command;
use tokio::sync::Mutex;
use tracing::Instrument;

tokio::task_local! { static SCIENCE_CONTEXT: Option<Value>; }

const HELP_HTML: &str = include_str!("../assets/help.html");
const OPENAPI_JSON: &str = include_str!("../assets/openapi.json");
const REFERENCE_WATCHDOG_STATE_PATH: &str = "/run/t510-ref-watchdog.json";
const OCB1_STATE_PATH: &str = "/run/t510-ocb1.json";
const CLOCK_DIAGNOSTIC_STATE_PATH: &str = "/run/t510-clock-diagnostic.json";
const OUTPUT_LOAD_STATE_PATH: &str = "/run/t510-output-load.json";
const RFDC_POWER_STATE_PATH: &str = "/run/t510-rfdc-power.json";
const POWER_THERMAL_TELEMETRY_PATH: &str = "/run/t510-power-thermal.ring";

#[derive(Clone)]
pub struct AppState {
    controller: Arc<tokio::sync::RwLock<()>>,
    booting: Arc<std::sync::atomic::AtomicBool>,
    pub runtime: Arc<RuntimeConfig>,
    hardware: Arc<Mutex<()>>,
    request_counter: Arc<AtomicU64>,
    worker: Arc<worker::Pool>,
}

impl AppState {
    pub fn new(runtime: RuntimeConfig) -> Self {
        invalidate_ocb1_transaction_on_agent_start();
        invalidate_clock_transaction_on_agent_start();
        invalidate_diagnostic_transaction_on_agent_start(
            OUTPUT_LOAD_STATE_PATH,
            "state",
            "ACTIVE",
            "output_load_transaction_id",
        );
        invalidate_diagnostic_transaction_on_agent_start(
            RFDC_POWER_STATE_PATH,
            "state",
            "DAC_SHUTDOWN",
            "rfdc_power_transaction_id",
        );
        Self {
            runtime: Arc::new(runtime),
            hardware: Arc::new(Mutex::new(())),
            booting: Default::default(),
            controller: Default::default(),
            request_counter: Arc::new(AtomicU64::new(1)),
            worker: Arc::new(worker::Pool::default()),
        }
    }

    fn request_id(&self) -> String {
        if let Some(id) = request_log::current_id() {
            return id;
        }
        let millis = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_millis();
        let counter = self.request_counter.fetch_add(1, Ordering::Relaxed);
        format!("t510-{millis:x}-{counter:x}")
    }
}

fn invalidate_diagnostic_transaction_on_agent_start(
    path: &str,
    state_key: &str,
    active_state: &str,
    transaction_key: &str,
) {
    let Ok(raw) = std::fs::read_to_string(path) else {
        return;
    };
    let Ok(mut value) = serde_json::from_str::<Value>(&raw) else {
        return;
    };
    let Some(state) = value.as_object_mut() else {
        return;
    };
    if state.get(state_key).and_then(Value::as_str) != Some(active_state) {
        return;
    }
    state.insert(state_key.into(), Value::String("RESTORE_REQUIRED".into()));
    state.insert(transaction_key.into(), Value::Null);
    state.insert("transaction_valid".into(), Value::Bool(false));
    state.insert("restore_required".into(), Value::Bool(true));
    state.insert(
        "invalid_reason".into(),
        Value::String("BOARD_AGENT_RESTART".into()),
    );
    let millis = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis()
        .min(u64::MAX as u128) as u64;
    state.insert("updated_at_unix_ms".into(), Value::from(millis));
    let temporary = format!("{path}.tmp");
    if let Ok(encoded) = serde_json::to_vec(&value) {
        if std::fs::write(&temporary, encoded).is_ok() {
            let _ = std::fs::rename(temporary, path);
        }
    }
}

fn invalidate_clock_transaction_on_agent_start() {
    let Ok(raw) = std::fs::read_to_string(CLOCK_DIAGNOSTIC_STATE_PATH) else {
        return;
    };
    let Ok(mut value) = serde_json::from_str::<Value>(&raw) else {
        return;
    };
    let Some(state) = value.as_object_mut() else {
        return;
    };
    if state.get("state").and_then(Value::as_str) != Some("ACTIVE") {
        return;
    }
    state.insert("state".into(), Value::String("RESTORE_REQUIRED".into()));
    state.insert("clock_transaction_id".into(), Value::Null);
    state.insert("clock_transaction_valid".into(), Value::Bool(false));
    state.insert("restore_required".into(), Value::Bool(true));
    state.insert(
        "invalid_reason".into(),
        Value::String("BOARD_AGENT_RESTART".into()),
    );
    let millis = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis()
        .min(u64::MAX as u128) as u64;
    state.insert("updated_at_unix_ms".into(), Value::from(millis));
    let temporary = format!("{CLOCK_DIAGNOSTIC_STATE_PATH}.tmp");
    if let Ok(encoded) = serde_json::to_vec(&value) {
        if std::fs::write(&temporary, encoded).is_ok() {
            let _ = std::fs::rename(temporary, CLOCK_DIAGNOSTIC_STATE_PATH);
        }
    }
}

fn invalidate_ocb1_transaction_on_agent_start() {
    let Ok(raw) = std::fs::read_to_string(OCB1_STATE_PATH) else {
        return;
    };
    let Ok(mut value) = serde_json::from_str::<Value>(&raw) else {
        return;
    };
    let Some(state) = value.as_object_mut() else {
        return;
    };
    if state.get("ocb1_override_state").and_then(Value::as_str) != Some("OVERRIDE_ACTIVE") {
        return;
    }
    state.insert(
        "ocb1_override_state".into(),
        Value::String("RECONFIGURE_REQUIRED".into()),
    );
    state.insert("ocb1_transaction_id".into(), Value::Null);
    state.insert("ocb1_transaction_valid".into(), Value::Bool(false));
    state.insert("ocb1_restore_required".into(), Value::Bool(true));
    state.insert(
        "invalid_reason".into(),
        Value::String("BOARD_AGENT_RESTART".into()),
    );
    let millis = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis()
        .min(u64::MAX as u128) as u64;
    state.insert("updated_at_unix_ms".into(), Value::from(millis));
    let temporary = format!("{OCB1_STATE_PATH}.tmp");
    if let Ok(encoded) = serde_json::to_vec(&value) {
        if std::fs::write(&temporary, encoded).is_ok() {
            let _ = std::fs::rename(temporary, OCB1_STATE_PATH);
        }
    }
}

#[derive(Debug, Serialize)]
struct ErrorBody {
    request_id: String,
    code: String,
    message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    details: Option<Value>,
}

#[derive(Debug)]
struct ApiError {
    status: StatusCode,
    body: ErrorBody,
}

impl ApiError {
    fn new(
        state: &AppState,
        status: StatusCode,
        code: impl Into<String>,
        message: impl Into<String>,
        details: Option<Value>,
    ) -> Self {
        Self {
            status,
            body: ErrorBody {
                request_id: state.request_id(),
                code: code.into(),
                message: message.into(),
                details,
            },
        }
    }
}

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        (self.status, Json(self.body)).into_response()
    }
}

fn json_rejection(state: &AppState, rejection: JsonRejection) -> ApiError {
    ApiError::new(
        state,
        StatusCode::BAD_REQUEST,
        "INVALID_JSON",
        "request body does not match the API schema",
        Some(json!({"reason": rejection.body_text()})),
    )
}

fn success(state: &AppState, result: Value) -> Json<Value> {
    Json(json!({"request_id": state.request_id(), "result": result}))
}

async fn root() -> Response {
    let mut response = Response::new(Body::empty());
    *response.status_mut() = StatusCode::FOUND;
    response
        .headers_mut()
        .insert(header::LOCATION, HeaderValue::from_static("/api/help"));
    response
}

async fn help() -> Html<&'static str> {
    Html(HELP_HTML)
}

async fn openapi() -> Response {
    let mut response = Response::new(Body::from(OPENAPI_JSON));
    response.headers_mut().insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("application/json; charset=utf-8"),
    );
    response
}

async fn live(State(state): State<AppState>) -> Json<Value> {
    success(
        &state,
        json!({
            "live": true,
            "agent_version": env!("CARGO_PKG_VERSION"),
            "security_mode": "none"
        }),
    )
}

async fn ready(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    let errors = state.runtime.ready_errors();
    if errors.is_empty() {
        Ok(success(
            &state,
            json!({"ready": true, "hardware_accessed": false}),
        ))
    } else {
        Err(ApiError::new(
            &state,
            StatusCode::SERVICE_UNAVAILABLE,
            "AGENT_NOT_READY",
            "one or more local Agent files are unavailable",
            Some(json!({"errors": errors, "hardware_accessed": false})),
        ))
    }
}

async fn info(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    let interface = &state.runtime.config.management_interface;
    let mac = system::interface_mac(interface).map_err(|message| {
        ApiError::new(
            &state,
            StatusCode::SERVICE_UNAVAILABLE,
            "DEVICE_INFO_UNAVAILABLE",
            message,
            None,
        )
    })?;
    let addresses = system::network_addresses(interface).map_err(|message| {
        ApiError::new(
            &state,
            StatusCode::SERVICE_UNAVAILABLE,
            "DEVICE_INFO_UNAVAILABLE",
            message,
            None,
        )
    })?;
    let memory = system::memory_info().map_err(|message| {
        ApiError::new(
            &state,
            StatusCode::SERVICE_UNAVAILABLE,
            "DEVICE_INFO_UNAVAILABLE",
            message,
            None,
        )
    })?;
    let hostname = system::read_trimmed("/etc/hostname").unwrap_or_else(|_| "unknown".into());
    let machine_id =
        system::read_trimmed("/etc/machine-id").unwrap_or_else(|_| "unavailable".into());
    let management_addresses: Vec<&str> = addresses
        .iter()
        .filter(|item| item.management)
        .map(|item| item.address.as_str())
        .collect();
    let listen_port = state
        .runtime
        .config
        .listen
        .parse::<std::net::SocketAddr>()
        .map(|address| address.port())
        .unwrap_or(8010);
    Ok(success(
        &state,
        json!({
            "device_uid": system::device_uid(&mac),
            "hostname": hostname,
            "machine_id": machine_id,
            "architecture": std::env::consts::ARCH,
            "agent_version": env!("CARGO_PKG_VERSION"),
            "management_interface": interface,
            "management_mac": mac,
            "management_addresses": management_addresses,
            "addresses": addresses,
            "memory": memory,
            "listen": state.runtime.config.listen,
            "listen_port": listen_port,
            "security_mode": "none"
        }),
    ))
}

async fn capabilities(State(state): State<AppState>) -> Json<Value> {
    use sha2::{Digest, Sha256};
    let contract = include_bytes!("../../../config/contracts/current.json");
    let contracts_sha256 = format!("{:x}", Sha256::digest(contract));
    let contracts: Value = serde_json::from_slice(contract).expect("embedded component contract");
    let routing = json!({"path":"/api/v2/routing", "schema":"t510.routing.v1", "all_spec_blocks_required":true, "frequency_selection":"receiver_only", "requires_stopped_unarmed":true, "owner_headers_required":true});
    let common_time = json!({"path":"/api/v2/time/evidence", "schema":"t510.time-evidence.v1", "real_multiboard_qualified":false});
    let mut features = json!({
            "security_mode": "none",
            "cors": false,
            "stateless": true,
            "science_worker": {"enabled":state.runtime.config.science_worker,"protocol":"T510_SCIENCE_WORKER_V1","cold_start_timeout_seconds":30,"identity_per_request":true,"fallback":false},
            "hardware_serialization": "agent_local_try_lock",
            "board_id_assignment": "configure_request",
            "start_modes": ["IMMEDIATE", "SCHEDULED_PPS"],
            "clock_references": {
                "external_10mhz": {"sync_mode": "external_pps"},
                "onboard_tcxo": {"sync_mode": "free_run", "external_10mhz_required": false, "external_pps_required": false}
            },
            "scheduled_pps_requires_clock_reference": "external_10mhz",
            "status": {
                "single_register_snapshot": true,
                "background_polling": false,
                "rates_or_trends": false,
                "waveform": false,
                "spectrum": false,
                "packet_capture": false
            },
            "operations": {
                "configure": true,
                "gain": {"per_adc": true, "independent_time_spec": true,
                    "digital_range": [0.0625, 16.0], "digital_step": 0.000244140625,
                    "dsa_db_range": [0, 27], "dsa_db_step": 1,
                    "requires_stopped_unarmed": true, "configure_resets_defaults": true,
                    "baseline": "current-default-qmc16383of8192-pfb16-fft0556",
                    "adu_target_std": 10, "adu_std_acceptance": [8, 12]},
                "clock_preserving_hot_update": {
                    "supported": true,
                    "hitless": false,
                    "requires_receiver_stream_accepting_false": true,
                    "requires_exact_live_clock_profile_and_dual_pll_lock": true
                },
                "start": true,
                "stop": true,
                "reset": true,
                "dac_atomic_update": true,
                "rfdc_calibration_observation": true,
                "rfdc_calibration_software_freeze": true,
                "rfdc_calibration_stopped_preview": true,
                "rfdc_ocb1_snapshot_override": true,
                "rfdc_ocb1_transaction_bound_start": true,
                "clock_diagnostic_profiles": true,
                "clock_transaction_bound_start": true,
                "sysref_mts_only_diagnostic": true,
                "scheduled_start": true,
                "scheduled_sync_prepare_arm_abort": true,
                "full_dual_clock_pipeline_flush": true,
                "streaming_data_path_health": true,
                "automatic_stop": true,
                "external_reference_watchdog": {
                    "enabled": true,
                    "source": "LMK04828_SPI_PLL1_PLL2",
                    "state_path": "/run/t510-ref-watchdog.json",
                    "start_arm_fail_closed": true
                },
                "fixed_correction": {"supported": true, "live_apply": true,
                    "inputs": 8, "delay_samples_min": -4095, "delay_samples_max": 4095,
                    "time_varying": false, "scheduled_apply": false, "multiboard_verified": false},
                "delay_schedule": false,
                "maintenance_lease": false
            },
            "coordination": {
                "jupyter_managed": false,
                "notebook_locking": false,
                "hub_registration": false
            }
        });
    features["operations"]["spectrum_quality"] = contracts["data"]["spectrum_quality"].clone();
    features["operations"]["spec_quantization"] = json!({
        "path":"/api/v2/receiver/configuration","capabilities":"/api/v2/interferometer/capabilities",
        "protocol_version":contracts["data"]["spec_version"],"spectra_per_packet_by_bits":{"16":1,"8":2,"4":4},
        "header_bytes_by_bits":{"16":256,"8":384,"4":640},"payload_bytes":8192,
        "field":"spec_quantization","default_bits":16,"requires_stopped_disarmed":true});
    features["rf_workpoints"] = json!({"schema":"t510.rf-workpoints.v1",
        "sha256":format!("{:x}",Sha256::digest(include_bytes!("../../../config/contracts/rf-workpoints-v1.json"))),
        "receiver_path":"/api/v2/receiver/workpoint","source_path":"/api/v2/source/workpoint"});
    features["operations"]["routing"] = routing;
    features["operations"]["flow_routing"] = json!({
        "path": "/api/v2/routing/flows",
        "schema": "t510.flow-routing.v1",
        "profiles_msps": {
            "160": ["time_only", "spec_only", "time_spec"],
            "320": ["time_only", "spec_only"]
        },
        "endpoint_ids": {"TIME": (0..8).collect::<Vec<_>>(), "SPEC": (8..24).collect::<Vec<_>>()},
        "time_multiflow_assignment": "packet_sequence_modulo_flow_count",
        "spec_bins_per_block": 256,
        "adc_inputs_per_board": 8,
        "route_write_scope": "complete_active_profile",
        "owner_scope": "board",
        "start_stop_scope": "board_receiver",
        "model_scope": "one_receiver_queue_per_board",
        "requires_stopped_unarmed": true,
        "requires_receiver_stream_accepting_false": true,
        "owner_headers_required": true,
        "source_may_remain_running": true,
        "requires_expected_route_sha256": true,
        "operation_receipt_path": "/api/v2/operations/{operation}",
        "hit_count_scope": "board_route",
        "receiver_evidence": "not_assessed"
    });
    features["data_origin"] = json!("hardware");
    features["component_contracts_sha256"] = json!(contracts_sha256);
    features["operations"]["common_time"] = common_time;
    features["operations"]["resident_control"] = json!({
        "enabled":state.runtime.config.science_worker,
        "compact_sync_receipts":true,"commands":["sync-progress","sync-prepare","sync-arm","sync-abort","gain-apply","dsa-apply","independent-receiver-commit"]
    });
    features["operations"]["online_dsa"] = json!({
        "path":"/api/v2/gain/dsa","method":"POST","supported":true,"schema":"t510.dsa.v1",
        "requires_receiver_isolation":true,"requires_science_headers":true,
        "requires_scheduled_stream":true,"sample0_rate_hz":320000000,
        "hardware_quality_marker":false,"settling_verified":false
    });
    features["operations"]["boot"] = json!({
        "status":"/api/v2/boot/status","profile":"/api/v2/boot/profile",
        "prepare":"/api/v2/boot/prepare","automatic_streaming":false
    });
    features["operations"]["controller"] = json!({
        "binding":"/api/v2/controller","check":"/api/v2/controller/check",
        "transfer":"/api/v2/controller/transfer","generation_encoding":"decimal_string"
    });
    features["operations"]["adc_idle"] = json!({"path":"/api/v2/diagnostics/adc-idle","method":"POST","schema":"t510.adc.v1","samples_per_adc":1024,"requires_streaming":false,"requires_science_headers":true});
    features["operations"]["adc_diagnostics"] = json!({"path":"/api/v2/diagnostics/adc","method":"POST","schema":"t510.adc.v1","samples_per_adc":1024,"requires_streaming":true,"requires_science_headers":true});
    features["operations"]["integrity_diagnostics"] = json!({"path":"/api/v2/diagnostics/integrity","schema":"t510.integrity.v2","supported_schemas":["t510.integrity.v1","t510.integrity.v2"],"hardware_support":"read_magic_version_capability","science_qualified":false});
    features["diagnostic_only"] = json!(state.runtime.config.diagnostic_only);
    success(&state, features)
}

async fn bitstreams(State(state): State<AppState>) -> Json<Value> {
    let mut items: Vec<_> = state
        .runtime
        .catalog
        .values()
        .map(|item| &item.public)
        .collect();
    items.sort_by(|left, right| left.id.cmp(&right.id));
    success(
        &state,
        json!({
            "default_bitstream_id": state.runtime.config.default_bitstream_id,
            "diagnostic_only": state.runtime.config.diagnostic_only,
            "bitstreams": items
        }),
    )
}

fn helper_error(
    state: &AppState,
    exit_code: Option<i32>,
    payload: Option<&Value>,
    stderr: &str,
) -> ApiError {
    let helper = payload
        .and_then(|value| value.get("error"))
        .and_then(Value::as_object);
    let helper_code = helper
        .and_then(|value| value.get("code"))
        .and_then(Value::as_str)
        .unwrap_or("HARDWARE_OPERATION_FAILED");
    let message = helper
        .and_then(|value| value.get("message"))
        .and_then(Value::as_str)
        .unwrap_or("Python helper failed");
    let details = helper
        .and_then(|value| value.get("details"))
        .cloned()
        .unwrap_or_else(|| json!({"python_exit_code": exit_code, "stderr": stderr}));
    let status = match exit_code {
        Some(2) => StatusCode::BAD_REQUEST,
        Some(3) => StatusCode::CONFLICT,
        Some(4..=6) | None => StatusCode::SERVICE_UNAVAILABLE,
        _ => StatusCode::SERVICE_UNAVAILABLE,
    };
    ApiError::new(state, status, helper_code, message, Some(details))
}

async fn run_hardware(
    state: &AppState,
    command_name: &str,
    bitstream: &HelperBitstream,
    request: Value,
    timeout_seconds: u64,
) -> Result<Json<Value>, ApiError> {
    // Once accepted, a hardware transaction belongs to the Agent, not the
    // lifetime of its HTTP connection. Keep the exclusive lock and bounded
    // helper alive when a client disconnects; its original journal receipt is
    // authoritative. Never cancel an MMIO write just because its reply is lost.
    let admission = state.controller.clone().try_read_owned().map_err(|_|ApiError::new(state,
        StatusCode::CONFLICT,"CONTROLLER_FENCE","controller transfer in progress",None))?;
    let owned = state.clone();
    let command = command_name.to_owned();
    let bitstream = bitstream.clone();
    let context = SCIENCE_CONTEXT.try_with(Clone::clone).ok().flatten();
    let request_id = request_log::current_id();
    tokio::spawn(async move {
        let _admission = admission;
        request_log::scope(request_id,
            SCIENCE_CONTEXT.scope(context, run_hardware_inner(&owned, &command, &bitstream, request, timeout_seconds))).await
    }.instrument(tracing::Span::current())).await.map_err(|e| ApiError::new(state, StatusCode::SERVICE_UNAVAILABLE,
        "HARDWARE_OUTCOME_UNKNOWN", e.to_string(), Some(json!({"retry_safe":false}))))?
}

async fn run_hardware_inner(
    state: &AppState,
    command_name: &str,
    bitstream: &HelperBitstream,
    request: Value,
    timeout_seconds: u64,
) -> Result<Json<Value>, ApiError> {
    let _guard = state.hardware.try_lock().map_err(|_| {
        ApiError::new(
            state,
            StatusCode::CONFLICT,
            "HARDWARE_BUSY",
            "another Agent hardware request is running",
            None,
        )
    })?;
    let context=SCIENCE_CONTEXT.try_with(Clone::clone).ok().flatten();
    let envelope = json!({"bitstream": bitstream, "request": request, "science_context":context});
    if state.runtime.config.science_worker && worker::supported(command_name) {
        let started=std::time::Instant::now();
        let operation_id=envelope["request"]["operation_id"].as_str()
            .or_else(|| envelope["science_context"]["operation_id"].as_str()).unwrap_or("untracked").to_owned();
        let (code,payload,stderr)=state.worker.invoke(&state.runtime.config,command_name,envelope,timeout_seconds).await.map_err(|error|ApiError::new(state,StatusCode::SERVICE_UNAVAILABLE,"SCIENCE_WORKER_OUTCOME_UNKNOWN",error,Some(json!({"retry_safe":false,"command":command_name}))))?;
        tracing::info!(command=command_name,operation_id=%operation_id,elapsed_ms=started.elapsed().as_millis() as u64,"science worker request completed");
        if !stderr.trim().is_empty(){tracing::info!(command=command_name,stderr=%stderr,"science worker diagnostics");}
        if code!=0 || payload.get("ok")!=Some(&Value::Bool(true)){return Err(helper_error(state,Some(code),Some(&payload),&stderr));}
        return Ok(success(state,payload.get("result").cloned().unwrap_or(Value::Null)));
    }
    // Configuration and legacy mutations can invalidate Python driver handles.
    state.worker.invalidate().await;
    let input = serde_json::to_vec(&envelope).expect("serializable helper request");
    let mut child = Command::new(&state.runtime.config.python_executable)
        .arg(&state.runtime.config.helper_path)
        .arg(command_name)
        .env("T510_BOOT_LOCK_WAIT_SECONDS",if command_name=="configure" && state.booting.load(Ordering::Acquire){
            timeout_seconds.saturating_sub(75).min(90)
        }else{0}.to_string())
        .env("PYTHONPATH", &state.runtime.config.helper_pythonpath)
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .env("PYTHONUNBUFFERED", "1")
        .env("XILINX_XRT", "/usr")
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped())
        .kill_on_drop(true)
        .spawn()
        .map_err(|error| {
            ApiError::new(
                state,
                StatusCode::SERVICE_UNAVAILABLE,
                "PYTHON_UNAVAILABLE",
                format!("cannot start Python helper: {error}"),
                None,
            )
        })?;
    child
        .stdin
        .as_mut()
        .expect("piped stdin")
        .write_all(&input)
        .await
        .map_err(|error| {
            ApiError::new(
                state,
                StatusCode::SERVICE_UNAVAILABLE,
                "PYTHON_IO_FAILED",
                format!("cannot write Python helper request: {error}"),
                None,
            )
        })?;
    drop(child.stdin.take());
    let output = tokio::time::timeout(
        Duration::from_secs(timeout_seconds),
        child.wait_with_output(),
    )
    .await
    .map_err(|_| {
        ApiError::new(
            state,
            StatusCode::GATEWAY_TIMEOUT,
            "PYTHON_TIMEOUT",
            format!("Python helper exceeded {timeout_seconds} seconds"),
            Some(json!({"command": command_name})),
        )
    })?
    .map_err(|error| {
        ApiError::new(
            state,
            StatusCode::SERVICE_UNAVAILABLE,
            "PYTHON_IO_FAILED",
            format!("cannot collect Python helper output: {error}"),
            None,
        )
    })?;
    let stdout = String::from_utf8_lossy(&output.stdout);
    let stderr = String::from_utf8_lossy(&output.stderr);
    if !stderr.trim().is_empty() {
        tracing::info!(
            command = command_name,
            stderr = %stderr.trim(),
            "Python helper diagnostics"
        );
    }
    let parsed_whole = serde_json::from_str(stdout.trim());
    let payload: Value = parsed_whole
        .or_else(|whole_error| {
            // libmetal writes a few RFDC driver diagnostics directly to the C
            // stdout file descriptor, bypassing Python's redirect_stdout.  The
            // helper contract remains its final JSON line; preserve earlier text
            // as diagnostics instead of hiding the structured hardware failure.
            stdout
                .lines()
                .rev()
                .find_map(|line| serde_json::from_str::<Value>(line.trim()).ok())
                .ok_or(whole_error)
        })
        .map_err(|error| {
            ApiError::new(
                state,
                StatusCode::SERVICE_UNAVAILABLE,
                "PYTHON_PROTOCOL_ERROR",
                "Python helper did not emit one valid JSON object",
                Some(json!({
                    "reason": error.to_string(),
                    "stdout": stdout.chars().take(2048).collect::<String>(),
                    "stderr": stderr.chars().take(2048).collect::<String>()
                })),
            )
        })?;
    if !output.status.success() || payload.get("ok") != Some(&Value::Bool(true)) {
        return Err(helper_error(
            state,
            output.status.code(),
            Some(&payload),
            &stderr,
        ));
    }
    let result = payload.get("result").cloned().unwrap_or(Value::Null);
    Ok(success(state, result))
}

async fn status(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware_inner(
        &state,
        "status",
        &state.runtime.default_bitstream().helper,
        json!({}),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn calibration_status(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware(
        &state,
        "calibration-status",
        &state.runtime.default_bitstream().helper,
        json!({}),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn calibration_monitor(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    let raw = std::fs::read_to_string(REFERENCE_WATCHDOG_STATE_PATH).map_err(|error| {
        ApiError::new(
            &state,
            StatusCode::SERVICE_UNAVAILABLE,
            "CALIBRATION_MONITOR_UNAVAILABLE",
            format!("cannot read resident calibration monitor: {error}"),
            Some(json!({"path": REFERENCE_WATCHDOG_STATE_PATH})),
        )
    })?;
    let watchdog: Value = serde_json::from_str(&raw).map_err(|error| {
        ApiError::new(
            &state,
            StatusCode::SERVICE_UNAVAILABLE,
            "CALIBRATION_MONITOR_INVALID",
            format!("resident calibration monitor is not valid JSON: {error}"),
            Some(json!({"path": REFERENCE_WATCHDOG_STATE_PATH})),
        )
    })?;
    let observation = watchdog
        .get("calibration_observation")
        .cloned()
        .ok_or_else(|| {
            ApiError::new(
                &state,
                StatusCode::SERVICE_UNAVAILABLE,
                "CALIBRATION_MONITOR_NOT_READY",
                "resident watchdog has not published a calibration observation",
                Some(json!({"path": REFERENCE_WATCHDOG_STATE_PATH})),
            )
        })?;
    let ocb1: Value = std::fs::read_to_string(OCB1_STATE_PATH)
        .ok()
        .and_then(|raw| serde_json::from_str(&raw).ok())
        .unwrap_or_else(|| {
            json!({
                "ocb1_override_state": "DYNAMIC",
                "ocb1_override_adc_mask": 0,
                "ocb1_transaction_id": null,
                "ocb1_transaction_valid": false,
                "ocb1_restore_required": false
            })
        });
    let current_hash = observation
        .pointer("/coefficient_sha256/ocb1")
        .and_then(Value::as_str);
    let expected_hash = ocb1.get("ocb1_snapshot_sha256").and_then(Value::as_str);
    let active = ocb1.get("ocb1_override_state").and_then(Value::as_str) == Some("OVERRIDE_ACTIVE");
    let ocb1_integrity_ok = !active
        || (ocb1.get("ocb1_transaction_valid").and_then(Value::as_bool) == Some(true)
            && current_hash.is_some()
            && current_hash == expected_hash);
    Ok(success(
        &state,
        json!({
            "source": "resident_reference_watchdog",
            "watchdog_updated_at_unix_ms": watchdog.get("updated_at_unix_ms"),
            "watchdog_mode": watchdog.get("mode"),
            "watchdog_healthy": watchdog.get("healthy"),
            "hardware": watchdog.get("hardware"),
            "calibration": observation,
            "ams": watchdog.get("ams_telemetry"),
            "power_thermal_telemetry": watchdog.get("power_thermal_telemetry"),
            "ocb1": {
                "state": ocb1,
                "current_sha256": current_hash,
                "integrity_ok": ocb1_integrity_ok,
            },
        }),
    ))
}

#[derive(Debug, Default, Deserialize)]
struct PowerThermalQuery {
    #[serde(default)]
    since_seq: u64,
}

async fn power_thermal_telemetry(
    State(state): State<AppState>,
    Query(query): Query<PowerThermalQuery>,
) -> Result<Json<Value>, ApiError> {
    let rows = tokio::task::spawn_blocking(move || {
        runtime_store::telemetry(Path::new(POWER_THERMAL_TELEMETRY_PATH), query.since_seq)
    })
    .await
    .map_err(std::io::Error::other)
    .and_then(|result| result)
    .map_err(|error| ApiError::new(
        &state, StatusCode::SERVICE_UNAVAILABLE, "POWER_THERMAL_TELEMETRY_UNAVAILABLE",
        error.to_string(), Some(json!({"path": POWER_THERMAL_TELEMETRY_PATH})),
    ))?;
    let first_sequence = rows
        .first()
        .and_then(|row| row.get("sequence"))
        .and_then(Value::as_u64);
    let last_sequence = rows
        .last()
        .and_then(|row| row.get("sequence"))
        .and_then(Value::as_u64);
    let epoch_id = rows
        .last()
        .and_then(|row| row.get("epoch_id"))
        .and_then(Value::as_str);
    Ok(success(
        &state,
        json!({
            "source": "resident_reference_watchdog",
            "path": POWER_THERMAL_TELEMETRY_PATH,
            "since_seq": query.since_seq,
            "record_count": rows.len(),
            "first_sequence": first_sequence,
            "last_sequence": last_sequence,
            "epoch_id": epoch_id,
            "records": rows,
        }),
    ))
}

fn science_headers(headers:&axum::http::HeaderMap)->Result<Option<Value>,String>{
    let fields=[("X-Science-Owner","owner_id"),("X-Science-Generation","owner_generation"),("X-Science-Observation","observation_id"),("X-Science-Operation","operation_id")];
    if fields.iter().all(|(h,_)|headers.get(*h).is_none()){return Ok(None)}
    let mut result=serde_json::Map::new();
    for (header,key) in fields {let value=headers.get(header).and_then(|v|v.to_str().ok()).ok_or_else(||format!("missing/invalid {header}"))?;if value.is_empty()||value.len()>160{return Err(format!("invalid {header}"))}result.insert(key.into(),json!(value));}
    let generation=result["owner_generation"].as_str().unwrap();let parsed=generation.parse::<u64>().map_err(|_|"invalid owner generation")?;if parsed==0||parsed.to_string()!=generation{return Err("owner generation must be a nonzero canonical uint64 string".into())}
    Ok(Some(Value::Object(result)))
}
async fn science_context(request:Request,next:Next)->Response{
    let context=match science_headers(request.headers()){Ok(v)=>v,Err(e)=>return (StatusCode::BAD_REQUEST,Json(json!({"code":"SCIENCE_CONTEXT_INVALID","message":e}))).into_response()};
    SCIENCE_CONTEXT.scope(context,next.run(request)).await
}
async fn science_read(state: AppState, command: &str) -> Result<Json<Value>, ApiError> {
    run_hardware_inner(
        &state,
        command,
        &state.runtime.default_bitstream().helper,
        json!({}),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}
async fn science_write(state:AppState,command:&str,payload:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{
    let Json(body)=payload.map_err(|e|ApiError::new(&state,StatusCode::BAD_REQUEST,"SCIENCE_BODY_INVALID",e.to_string(),None))?;
    run_hardware(&state,command,&state.runtime.default_bitstream().helper,body,state.runtime.config.operation_timeout_seconds).await
}
async fn independent_capabilities(State(s):State<AppState>)->Result<Json<Value>,ApiError>{science_read(s,"independent-capabilities").await}
async fn independent_receiver_configuration(State(s):State<AppState>)->Result<Json<Value>,ApiError>{science_read(s,"independent-receiver-configuration").await}
async fn independent_receiver_configure(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-receiver-configure",p).await}
async fn receiver_workpoint(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"receiver-workpoint",p).await}
async fn source_workpoint(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"source-workpoint",p).await}
async fn independent_pps_status(State(s):State<AppState>)->Result<Json<Value>,ApiError>{science_read(s,"independent-pps-status").await}
async fn time_evidence(State(s):State<AppState>)->Result<Json<Value>,ApiError>{science_read(s,"time-evidence").await}
async fn adc_idle(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"adc-idle",p).await}
async fn adc_capture(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"adc-capture",p).await}
async fn integrity_snapshot(State(s):State<AppState>)->Result<Json<Value>,ApiError>{science_read(s,"integrity-status").await}
async fn routing_status(State(s):State<AppState>)->Result<Json<Value>,ApiError>{science_read(s,"routing-status").await}
async fn routing_configure(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{
    owned_routing_write(s, "routing-configure", p).await
}
async fn flow_routing_status(State(s): State<AppState>) -> Result<Json<Value>, ApiError> {
    science_read(s, "flow-routing-status").await
}
async fn flow_routing_configure(
    State(s): State<AppState>,
    p: Result<Json<Value>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    owned_routing_write(s, "flow-routing-configure", p).await
}
async fn owned_routing_write(
    s: AppState,
    command: &str,
    p: Result<Json<Value>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    if SCIENCE_CONTEXT.try_with(Clone::clone).ok().flatten().is_none() {
        return Err(ApiError::new(
            &s,
            StatusCode::CONFLICT,
            "SCIENCE_OWNER_REQUIRED",
            "routing changes require all four X-Science owner and operation headers",
            None,
        ));
    }
    science_write(s, command, p).await
}
async fn model_operation_receipt(s: &AppState, operation: &str) -> Result<Option<Value>, ApiError> {
    let mut chars = operation.bytes().enumerate();
    if operation.len() != 36
        || !chars.all(|(i, c)| {
            if matches!(i, 8 | 13 | 18 | 23) {
                c == b'-'
            } else {
                c.is_ascii_digit() || (b'a'..=b'f').contains(&c)
            }
        })
    {
        return Err(ApiError::new(
            s,
            StatusCode::BAD_REQUEST,
            "OPERATION_ID_INVALID",
            "canonical UUID required",
            None,
        ));
    }
    let path = format!("/run/t510-model-operations/{operation}.json");
    let read = tokio::task::spawn_blocking(move || std::fs::read(path))
        .await
        .map_err(|e| {
            ApiError::new(
                s,
                StatusCode::SERVICE_UNAVAILABLE,
                "RECEIPT_UNAVAILABLE",
                e.to_string(),
                None,
            )
        })?;
    match read {
        Ok(bytes) => {
            let record: Value = serde_json::from_slice(&bytes).map_err(|e| {
                ApiError::new(
                    s,
                    StatusCode::SERVICE_UNAVAILABLE,
                    "RECEIPT_UNAVAILABLE",
                    e.to_string(),
                    None,
                )
            })?;
            if record["operation_id"] != operation {
                return Err(ApiError::new(
                    s,
                    StatusCode::SERVICE_UNAVAILABLE,
                    "RECEIPT_UNAVAILABLE",
                    "receipt identity mismatch",
                    None,
                ));
            }
            Ok(Some(record))
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            let retired = runtime_store::retired(Path::new("/run/t510-model-operations/.retired"), operation)
                .map_err(|e| ApiError::new(s, StatusCode::SERVICE_UNAVAILABLE,
                    "RECEIPT_UNAVAILABLE", e.to_string(), None))?;
            Ok(retired.then(|| json!({"operation_id":operation, "state":"EXPIRED"})))
        }
        Err(e) => Err(ApiError::new(
            s,
            StatusCode::SERVICE_UNAVAILABLE,
            "RECEIPT_UNAVAILABLE",
            e.to_string(),
            None,
        )),
    }
}

async fn operation_status(State(s):State<AppState>,axum::extract::Path(operation):axum::extract::Path<String>)->Result<Json<Value>,ApiError>{
    if let Some(record) = model_operation_receipt(&s, &operation).await? {
        return Ok(success(&s, record));
    }
    run_hardware_inner(
        &s,
        "science-operation-status",
        &s.runtime.default_bitstream().helper,
        json!({"operation_id":operation}),
        s.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn maintenance_operation_status(
    State(s): State<AppState>,
    axum::extract::Path(operation): axum::extract::Path<String>,
) -> Result<Json<Value>, ApiError> {
    let receipt = model_operation_receipt(&s, &operation)
        .await?
        .unwrap_or_else(|| json!({"state":"NOT_FOUND","operation_id":operation}));
    Ok(success(&s, receipt))
}

async fn maintenance_status(
    State(s): State<AppState>,
    axum::extract::Path(kind): axum::extract::Path<String>,
) -> Result<Json<Value>, ApiError> {
    if !matches!(kind.as_str(), "receiver" | "source") {
        return Err(ApiError::new(
            &s,
            StatusCode::NOT_FOUND,
            "QUEUE_KIND_INVALID",
            "unknown model queue",
            None,
        ));
    }
    run_hardware(
        &s,
        &format!("maintenance-{kind}-status"),
        &s.runtime.default_bitstream().helper,
        json!({}),
        3,
    )
    .await
}

async fn maintenance_append(
    State(s): State<AppState>,
    axum::extract::Path(kind): axum::extract::Path<String>,
    p: Result<Json<Value>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    if !matches!(kind.as_str(), "receiver" | "source") {
        return Err(ApiError::new(
            &s,
            StatusCode::NOT_FOUND,
            "QUEUE_KIND_INVALID",
            "unknown model queue",
            None,
        ));
    }
    owned_routing_write(s, &format!("maintenance-{kind}-append"), p).await
}

async fn control_stop(
    State(s): State<AppState>,
    p: Result<Json<Value>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    owned_routing_write(s, "stop-control", p).await
}
#[derive(Default,Deserialize)]
struct ModelStatusQuery { operation_id: Option<String> }
async fn independent_status(s:AppState,kind:&str,q:ModelStatusQuery)->Result<Json<Value>,ApiError>{
    let body=match q.operation_id {Some(id)=>json!({"operation_id":id}),None=>json!({})};
    run_hardware(&s,&format!("independent-{kind}-status"),&s.runtime.default_bitstream().helper,body,s.runtime.config.operation_timeout_seconds).await
}
async fn independent_receiver_status(State(s):State<AppState>,Query(q):Query<ModelStatusQuery>)->Result<Json<Value>,ApiError>{independent_status(s,"receiver",q).await}
async fn independent_receiver_load(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-receiver-load",p).await}
async fn independent_receiver_commit(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-receiver-commit",p).await}
async fn independent_receiver_cancel(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-receiver-cancel",p).await}
async fn independent_receiver_reset(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-receiver-reset",p).await}
async fn independent_source_status(State(s):State<AppState>,Query(q):Query<ModelStatusQuery>)->Result<Json<Value>,ApiError>{independent_status(s,"source",q).await}
async fn independent_source_configure(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-source-configure",p).await}
async fn independent_source_output(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-source-output",p).await}
async fn independent_source_prepare(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-source-prepare",p).await}
async fn independent_source_load(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-source-load",p).await}
async fn independent_source_commit(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-source-commit",p).await}
async fn independent_source_cancel(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-source-cancel",p).await}
async fn independent_source_reset(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"independent-source-reset",p).await}
async fn retired_science_write(State(s):State<AppState>)->Result<Json<Value>,ApiError>{
    Err(ApiError::new(&s,StatusCode::GONE,"INTERFACE_RETIRED",
        "Use independent source/receiver configuration and model endpoints",None))
}
async fn tracking_status(State(s):State<AppState>)->Result<Json<Value>,ApiError>{science_read(s,"tracking-status").await}
async fn source_status(State(s):State<AppState>)->Result<Json<Value>,ApiError>{
    let monotonic=std::time::Instant::now();
    let before=SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    let Json(mut payload)=science_read(s,"source-status").await?;
    let after=SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    payload["result"]["clock_exchange"]=json!({"schema":"t510.clock-exchange.v1",
        "server_received_unix_ns":before.to_string(),"server_sent_unix_ns":after.to_string(),
        "server_elapsed_monotonic_ns":monotonic.elapsed().as_nanos().to_string()});
    Ok(Json(payload))
}
async fn science_status(State(s):State<AppState>)->Result<Json<Value>,ApiError>{science_read(s,"science-status").await}
async fn worker_status(State(s):State<AppState>)->Json<Value>{success(&s,s.worker.diagnostics().await)}
async fn timing_status(State(s):State<AppState>)->Result<Json<Value>,ApiError>{science_read(s,"timing-status").await}
async fn timing_reuse(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"timing-reuse",p).await}
async fn timing_qualify(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"timing-qualify",p).await}
async fn timing_marker(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"timing-marker",p).await}
async fn timing_capture(State(s):State<AppState>,p:Result<Json<Value>,JsonRejection>)->Result<Json<Value>,ApiError>{science_write(s,"timing-capture",p).await}

async fn correction_status(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware(&state, "correction-status", &state.runtime.default_bitstream().helper,
                 json!({}), state.runtime.config.operation_timeout_seconds).await
}

async fn correction_apply(State(state): State<AppState>, payload: Result<Json<CorrectionRequest>,JsonRejection>) -> Result<Json<Value>,ApiError> {
    let Json(request)=payload.map_err(|e| json_rejection(&state,e))?;
    request.validate().map_err(|message| ApiError::new(&state,StatusCode::BAD_REQUEST,"SCHEMA_VALIDATION_FAILED",message,None))?;
    run_hardware(&state,"correction-apply",&state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("correction request"),state.runtime.config.operation_timeout_seconds).await
}

async fn dsa_apply(State(s): State<AppState>, payload: Result<Json<Value>, JsonRejection>) -> Result<Json<Value>, ApiError> {
    science_write(s, "dsa-apply", payload).await
}

async fn gain_status(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware(&state, "gain-status", &state.runtime.default_bitstream().helper,
                 json!({}), state.runtime.config.operation_timeout_seconds).await
}

async fn gain_apply(
    State(state): State<AppState>,
    payload: Result<Json<GainRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|e| json_rejection(&state, e))?;
    request.validate().map_err(|message| ApiError::new(&state, StatusCode::BAD_REQUEST,
        "SCHEMA_VALIDATION_FAILED", message, None))?;
    run_hardware(&state, "gain-apply", &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable gain request"),
        state.runtime.config.operation_timeout_seconds).await
}

async fn output_load_status(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware(
        &state,
        "output-load-status",
        &state.runtime.default_bitstream().helper,
        json!({}),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn output_load_apply(
    State(state): State<AppState>,
    payload: Result<Json<OutputLoadRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    request.validate().map_err(|message| {
        ApiError::new(
            &state,
            StatusCode::BAD_REQUEST,
            "SCHEMA_VALIDATION_FAILED",
            message,
            None,
        )
    })?;
    run_hardware(
        &state,
        "output-load-apply",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable output-load request"),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn output_load_restore(
    State(state): State<AppState>,
    payload: Result<Json<DiagnosticMutationRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "output-load-restore",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable diagnostic request"),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn rfdc_power_status(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware(
        &state,
        "rfdc-power-status",
        &state.runtime.default_bitstream().helper,
        json!({}),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn rfdc_power_dac_shutdown(
    State(state): State<AppState>,
    payload: Result<Json<DiagnosticMutationRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "rfdc-power-dac-shutdown",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable diagnostic request"),
        state
            .runtime
            .config
            .configure_timeout_seconds
            .saturating_add(30),
    )
    .await
}

async fn rfdc_power_restore(
    State(state): State<AppState>,
    payload: Result<Json<DiagnosticMutationRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "rfdc-power-restore",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable diagnostic request"),
        state
            .runtime
            .config
            .configure_timeout_seconds
            .saturating_add(30),
    )
    .await
}

async fn ocb1_status(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware(
        &state,
        "ocb1-status",
        &state.runtime.default_bitstream().helper,
        json!({}),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn ocb1_snapshot_override(
    State(state): State<AppState>,
    payload: Result<Json<Ocb1Request>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "ocb1-snapshot-override",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable OCB1 request"),
        state
            .runtime
            .config
            .configure_timeout_seconds
            .saturating_add(30),
    )
    .await
}

async fn ocb1_release(
    State(state): State<AppState>,
    payload: Result<Json<Ocb1Request>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "ocb1-release",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable OCB1 request"),
        state
            .runtime
            .config
            .configure_timeout_seconds
            .saturating_add(30),
    )
    .await
}

async fn clock_diagnostic_status(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware(
        &state,
        "clock-diagnostic-status",
        &state.runtime.default_bitstream().helper,
        json!({}),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn clock_diagnostic_prepare(
    State(state): State<AppState>,
    payload: Result<Json<ClockDiagnosticPrepareRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    request.validate().map_err(|message| {
        ApiError::new(
            &state,
            StatusCode::BAD_REQUEST,
            "SCHEMA_VALIDATION_FAILED",
            message,
            None,
        )
    })?;
    run_hardware(
        &state,
        "clock-diagnostic-prepare",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable clock diagnostic request"),
        state
            .runtime
            .config
            .configure_timeout_seconds
            .saturating_add(30),
    )
    .await
}

async fn clock_diagnostic_restore(
    State(state): State<AppState>,
    payload: Result<Json<ClockDiagnosticRestoreRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "clock-diagnostic-restore",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable clock restore request"),
        state
            .runtime
            .config
            .configure_timeout_seconds
            .saturating_add(30),
    )
    .await
}

async fn calibration_freeze(
    State(state): State<AppState>,
    payload: Result<Json<CalibrationRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "calibration-freeze",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable calibration request"),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn calibration_unfreeze(
    State(state): State<AppState>,
    payload: Result<Json<CalibrationRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "calibration-unfreeze",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable calibration request"),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn calibration_preview(
    State(state): State<AppState>,
    payload: Result<Json<CalibrationRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "calibration-preview",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable calibration request"),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn calibration_train_freeze(
    State(state): State<AppState>,
    payload: Result<Json<CalibrationRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    if !request.training_dac_active {
        return Err(ApiError::new(
            &state,
            StatusCode::BAD_REQUEST,
            "CALIBRATION_TRAINING_DAC_REQUIRED",
            "train-freeze requires training_dac_active=true",
            None,
        ));
    }
    let amplitude = request.training_amplitude_percent.ok_or_else(|| {
        ApiError::new(
            &state,
            StatusCode::BAD_REQUEST,
            "CALIBRATION_TRAINING_AMPLITUDE_REQUIRED",
            "train-freeze requires training_amplitude_percent",
            None,
        )
    })?;
    if !amplitude.is_finite() || amplitude <= 0.0 || amplitude > 100.0 {
        return Err(ApiError::new(
            &state,
            StatusCode::BAD_REQUEST,
            "CALIBRATION_TRAINING_AMPLITUDE_INVALID",
            "training_amplitude_percent must be within (0, 100]",
            Some(json!({"training_amplitude_percent": amplitude})),
        ));
    }
    run_hardware(
        &state,
        "calibration-train-freeze",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable calibration request"),
        45,
    )
    .await
}

async fn configure(
    State(state): State<AppState>,
    payload: Result<Json<ConfigureRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    request.validate().map_err(|message| {
        ApiError::new(
            &state,
            StatusCode::BAD_REQUEST,
            "SCHEMA_VALIDATION_FAILED",
            message,
            None,
        )
    })?;
    let resolved = state
        .runtime
        .bitstream(&request.bitstream_id)
        .ok_or_else(|| {
            ApiError::new(
                &state,
                StatusCode::NOT_FOUND,
                "UNKNOWN_BITSTREAM",
                format!("unknown bitstream_id {}", request.bitstream_id),
                None,
            )
        })?;
    let profile_supported = resolved.public.profiles.iter().any(|profile| {
        profile.sample_rate_msps == request.profile.sample_rate_msps
            && profile.modes.contains(&request.profile.mode)
    });
    if !profile_supported {
        return Err(ApiError::new(
            &state,
            StatusCode::CONFLICT,
            "PROFILE_UNAVAILABLE",
            "the selected bitstream does not advertise the requested profile",
            Some(json!({
                "bitstream_id": request.bitstream_id,
                "sample_rate_msps": request.profile.sample_rate_msps,
                "mode": request.profile.mode
            })),
        ));
    }
    let reference = match request.clock_reference {
        ClockReference::OnboardTcxo => "onboard_tcxo",
        ClockReference::External10Mhz => "external_10mhz",
    };
    let qualification = resolved
        .public
        .mts_qualifications
        .get(reference)
        .expect("catalog references were validated");
    if qualification.status != "qualified"
        && !(qualification.status == "commissioning" && request.allow_mts_commissioning)
    {
        return Err(ApiError::new(
            &state,
            StatusCode::CONFLICT,
            "REFERENCE_UNQUALIFIED",
            format!("clock reference {reference} has not completed qualification"),
            Some(json!({"clock_reference": reference, "status": qualification.status})),
        ));
    }
    let mut bitstream = resolved.helper.clone();
    bitstream.mts_adc_target_latency = qualification.mts_adc_target_latency;
    bitstream.mts_dac_target_latency = qualification.mts_dac_target_latency;
    run_hardware(
        &state,
        "configure",
        &bitstream,
        serde_json::to_value(request).expect("serializable configure request"),
        state.runtime.config.configure_timeout_seconds,
    )
    .await
}

async fn start(
    State(state): State<AppState>,
    payload: Result<Json<ExpectedBoardRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "start",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable start request"),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn sync_progress(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware(
        &state,
        "sync-progress",
        &state.runtime.default_bitstream().helper,
        json!({}),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn sync_status(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware(
        &state,
        "sync-status",
        &state.runtime.default_bitstream().helper,
        json!({}),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

#[derive(serde::Deserialize)]
struct SyncReplyQuery {
    #[serde(default)]
    compact: bool,
}

fn sync_body(request: impl serde::Serialize, reply: SyncReplyQuery) -> Value {
    let mut body = serde_json::to_value(request).expect("serializable scheduled sync request");
    if reply.compact {
        body["compact_reply"] = json!(true);
    }
    body
}

async fn sync_prepare(
    State(state): State<AppState>,
    Query(reply): Query<SyncReplyQuery>,
    payload: Result<Json<ScheduledSyncPrepareRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    request.validate().map_err(|message| {
        ApiError::new(
            &state,
            StatusCode::BAD_REQUEST,
            "SCHEMA_VALIDATION_FAILED",
            message,
            None,
        )
    })?;
    run_hardware(
        &state,
        "sync-prepare",
        &state.runtime.default_bitstream().helper,
        sync_body(request, reply),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn sync_arm(
    State(state): State<AppState>,
    Query(reply): Query<SyncReplyQuery>,
    payload: Result<Json<ExpectedBoardRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "sync-arm",
        &state.runtime.default_bitstream().helper,
        sync_body(request, reply),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn sync_abort(
    State(state): State<AppState>,
    payload: Result<Json<ExpectedBoardRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "sync-abort",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable scheduled abort request"),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn stop(State(state): State<AppState>) -> Result<Json<Value>, ApiError> {
    run_hardware(
        &state,
        "stop",
        &state.runtime.default_bitstream().helper,
        json!({}),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn reset(
    State(state): State<AppState>,
    payload: Result<Json<ExpectedBoardRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    run_hardware(
        &state,
        "reset",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable reset request"),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn dac(
    State(state): State<AppState>,
    payload: Result<Json<DacRequest>, JsonRejection>,
) -> Result<Json<Value>, ApiError> {
    let Json(request) = payload.map_err(|error| json_rejection(&state, error))?;
    request.validate().map_err(|message| {
        ApiError::new(
            &state,
            StatusCode::BAD_REQUEST,
            "SCHEMA_VALIDATION_FAILED",
            message,
            None,
        )
    })?;
    run_hardware(
        &state,
        "set-dac",
        &state.runtime.default_bitstream().helper,
        serde_json::to_value(request).expect("serializable DAC request"),
        state.runtime.config.operation_timeout_seconds,
    )
    .await
}

async fn fallback(State(state): State<AppState>) -> ApiError {
    ApiError::new(
        &state,
        StatusCode::NOT_FOUND,
        "NOT_FOUND",
        "API route not found; open /api/help",
        None,
    )
}

pub fn app(state: AppState) -> Router {
    Router::new()
        .route("/", get(root))
        .route("/api/help", get(help))
        .route("/api/openapi.json", get(openapi))
        .route("/health/live", get(live))
        .route("/health/ready", get(ready))
        .route("/api/v2/info", get(info))
        .route("/api/v2/capabilities", get(capabilities))
        .route("/api/v2/bitstreams", get(bitstreams))
        .route("/api/v2/status", get(status))
        .route("/api/v2/operations/:operation", get(operation_status))
        .route(
            "/api/v2/model-maintenance/:kind/status",
            get(maintenance_status),
        )
        .route(
            "/api/v2/model-maintenance/:kind/append",
            post(maintenance_append),
        )
        .route(
            "/api/v2/model-maintenance/operations/:operation",
            get(maintenance_operation_status),
        )
        .route(
            "/api/v2/model-maintenance/receiver/stop",
            post(control_stop),
        )
        .route(
            "/api/v2/correction",
            get(correction_status).post(correction_apply),
        )
        .route(
            "/api/v2/interferometer/capabilities",
            get(independent_capabilities),
        )
        .route(
            "/api/v2/receiver/configuration",
            get(independent_receiver_configuration).post(independent_receiver_configure),
        )
        .route("/api/v2/receiver/workpoint", post(receiver_workpoint))
        .route("/api/v2/source/workpoint", post(source_workpoint))
        .route(
            "/api/v2/source/configuration",
            get(source_status).post(independent_source_configure),
        )
        .route("/api/v2/source/output", get(source_status).post(independent_source_output))
        .route("/api/v2/source/prepare", post(independent_source_prepare))
        .route("/api/v2/time/pps", get(independent_pps_status))
        .route("/api/v2/time/evidence", get(time_evidence))
        .route("/api/v2/diagnostics/adc-idle", post(adc_idle))
        .route("/api/v2/diagnostics/adc", post(adc_capture))
        .route("/api/v2/diagnostics/integrity", get(integrity_snapshot))
        .route(
            "/api/v2/routing",
            get(routing_status).post(routing_configure),
        )
        .route(
            "/api/v2/routing/flows",
            get(flow_routing_status).post(flow_routing_configure),
        )
        .route("/api/v2/receiver/models/status",get(independent_receiver_status))
        .route("/api/v2/receiver/models/load",post(independent_receiver_load))
        .route("/api/v2/receiver/models/commit",post(independent_receiver_commit))
        .route("/api/v2/receiver/models/cancel",post(independent_receiver_cancel))
        .route("/api/v2/receiver/models/reset",post(independent_receiver_reset))
        .route("/api/v2/source/models/status",get(independent_source_status))
        .route("/api/v2/source/models/load",post(independent_source_load))
        .route("/api/v2/source/models/commit",post(independent_source_commit))
        .route("/api/v2/source/models/cancel",post(independent_source_cancel))
        .route("/api/v2/source/models/reset",post(independent_source_reset))
        .route("/api/v2/tracking/status",get(tracking_status))
        .route("/api/v2/tracking/worker",get(worker_status))
        .route("/api/v2/tracking/load",post(retired_science_write))
        .route("/api/v2/tracking/commit",post(retired_science_write))
        .route("/api/v2/tracking/cancel",post(retired_science_write))
        .route("/api/v2/science/status",get(science_status))
        .route("/api/v2/source",get(source_status).post(retired_science_write))
        .route("/api/v2/diagnostics/timing",get(timing_status).post(timing_capture))
        .route("/api/v2/diagnostics/timing/marker",post(timing_marker))
        .route("/api/v2/diagnostics/timing/qualify",post(timing_qualify))
        .route("/api/v2/diagnostics/timing/reuse",post(timing_reuse))
        .route("/api/v2/gain/dsa", post(dsa_apply))
        .route("/api/v2/gain", get(gain_status).post(gain_apply))
        .route("/api/v2/rfdc/calibration", get(calibration_status))
        .route("/api/v2/rfdc/calibration/monitor", get(calibration_monitor))
        .route(
            "/api/v2/telemetry/power-thermal",
            get(power_thermal_telemetry),
        )
        .route(
            "/api/v2/diagnostics/output-load",
            get(output_load_status).post(output_load_apply),
        )
        .route(
            "/api/v2/diagnostics/output-load/restore",
            post(output_load_restore),
        )
        .route("/api/v2/rfdc/power", get(rfdc_power_status))
        .route(
            "/api/v2/rfdc/power/dac-shutdown",
            post(rfdc_power_dac_shutdown),
        )
        .route("/api/v2/rfdc/power/restore", post(rfdc_power_restore))
        .route("/api/v2/rfdc/calibration/ocb1", get(ocb1_status))
        .route(
            "/api/v2/rfdc/calibration/ocb1/snapshot-override",
            post(ocb1_snapshot_override),
        )
        .route("/api/v2/rfdc/calibration/ocb1/release", post(ocb1_release))
        .route("/api/v2/clock/diagnostic", get(clock_diagnostic_status))
        .route(
            "/api/v2/clock/diagnostic/prepare",
            post(clock_diagnostic_prepare),
        )
        .route(
            "/api/v2/clock/diagnostic/restore",
            post(clock_diagnostic_restore),
        )
        .route("/api/v2/rfdc/calibration/freeze", post(calibration_freeze))
        .route(
            "/api/v2/rfdc/calibration/unfreeze",
            post(calibration_unfreeze),
        )
        .route(
            "/api/v2/rfdc/calibration/preview",
            post(calibration_preview),
        )
        .route(
            "/api/v2/rfdc/calibration/train-freeze",
            post(calibration_train_freeze),
        )
        .route("/api/v2/controller",get(controller::current))
        .route("/api/v2/controller/check",post(controller::transfer))
        .route("/api/v2/controller/transfer",post(controller::transfer))
        .route("/api/v2/boot/prepare", post(boot::prepare))
        .route("/api/v2/boot/status", get(boot::snapshot))
        .route("/api/v2/boot/profile", get(boot::profile).put(boot::save))
        .route("/api/v2/readiness", get(status))
        .route("/api/v2/configure", post(configure))
        .route("/api/v2/start", post(start))
        .route("/api/v2/sync/progress", get(sync_progress))
        .route("/api/v2/sync/status", get(sync_status))
        .route("/api/v2/sync/prepare", post(sync_prepare))
        .route("/api/v2/sync/arm", post(sync_arm))
        .route("/api/v2/sync/abort", post(sync_abort))
        .route("/api/v2/stop", post(stop))
        .route("/api/v2/reset", post(reset))
        .route("/api/v2/dac", put(dac))
        .fallback(fallback)
        .layer(DefaultBodyLimit::max(1024 * 1024))
        .layer(middleware::from_fn(science_context))
        .layer(middleware::from_fn_with_state(state.clone(),controller::gate))
        .layer(middleware::from_fn_with_state(state.clone(),boot::gate))
        .layer(middleware::from_fn(request_log::observe))
        .with_state(state)
}

pub fn load_state(config_path: &Path) -> Result<AppState, String> {
    RuntimeConfig::load(config_path).map(AppState::new)
}

/// Open and verify the existing read-only controller before accepting HTTP.
pub async fn prepare_worker(state: &AppState) -> Result<(), String> {
    if state.runtime.config.science_worker {
        let started = std::time::Instant::now();
        let _ = run_hardware_inner(state, "independent-capabilities", &state.runtime.default_bitstream().helper,
            json!({}), 30).await.map_err(|error| error.body.message)?;
        tracing::info!(elapsed_ms=started.elapsed().as_millis() as u64, "science worker ready before HTTP admission");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::{AgentConfig, BitstreamSpec, ProfileSpec, RuntimeConfig};
    use crate::model::{
        ClockDiagnosticPrepareRequest, ClockReference, ConfigureUpdateMode, Endpoint,
        MtsTargetMode, Profile, ProfileMode, SourceIdentity, StreamKind,
    };
    use http_body_util::BodyExt;
    use sha2::{Digest, Sha256};
    use std::os::unix::fs::PermissionsExt;
    use tempfile::TempDir;
    use tower::ServiceExt;

    #[test]
    fn science_owner_headers_are_complete_and_exact() {
        let mut h=axum::http::HeaderMap::new();assert!(science_headers(&h).unwrap().is_none());
        h.insert("X-Science-Owner",HeaderValue::from_static("hub:a"));assert!(science_headers(&h).is_err());
        for (k,v) in [("X-Science-Generation","1"),("X-Science-Observation","a"),("X-Science-Operation","op")] {h.insert(k,HeaderValue::from_static(v));}
        assert_eq!(science_headers(&h).unwrap().unwrap()["owner_generation"],"1");
        h.insert("X-Science-Generation",HeaderValue::from_static("01"));assert!(science_headers(&h).is_err());
    }

    #[tokio::test]
    async fn retired_joint_writes_return_gone_without_starting_hardware() {
        let (dir,state)=fixture("#!/bin/sh\ntouch \"$0.entered\"\nexit 1\n",2);
        for path in ["/api/v2/tracking/load", "/api/v2/tracking/commit",
                     "/api/v2/tracking/cancel", "/api/v2/source"] {
            let response=app(state.clone()).oneshot(axum::http::Request::builder()
                .method("POST").uri(path).header("content-type","application/json")
                .body(Body::from("{}")).unwrap()).await.unwrap();
            assert_eq!(response.status(),StatusCode::GONE);
            let bytes=response.into_body().collect().await.unwrap().to_bytes();
            assert!(String::from_utf8_lossy(&bytes).contains("INTERFACE_RETIRED"));
            assert!(!dir.path().join("helper.sh.entered").exists());
        }
    }

    #[tokio::test]
    async fn disconnected_http_keeps_exclusive_hardware_work_and_owner_context() {
        let (dir,state)=fixture("#!/bin/sh\ncat > \"$0.request\"\ntouch \"$0.entered\"\nsleep 0.3\nprintf '{\"ok\":true,\"result\":{\"done\":true}}'\ntouch \"$0.done\"\n",3);
        let owned=state.clone();
        let context=json!({"owner_id":"hub:test","operation_id":"original"});
        let caller=tokio::spawn(SCIENCE_CONTEXT.scope(Some(context.clone()),async move {
            run_hardware(&owned,"start",&owned.runtime.default_bitstream().helper,json!({}),3).await
        }));
        tokio::time::timeout(Duration::from_secs(2),async {
            while !dir.path().join("helper.sh.entered").exists(){tokio::time::sleep(Duration::from_millis(5)).await;}
        }).await.unwrap();
        caller.abort();let _=caller.await;
        let busy=run_hardware(&state,"stop",&state.runtime.default_bitstream().helper,json!({}),3).await.unwrap_err();
        assert_eq!(busy.body.code,"HARDWARE_BUSY");
        tokio::time::timeout(Duration::from_secs(2),async {
            while !dir.path().join("helper.sh.done").exists(){tokio::time::sleep(Duration::from_millis(5)).await;}
            let _guard=state.hardware.lock().await;
        }).await.unwrap();
        let request:Value=serde_json::from_slice(&std::fs::read(dir.path().join("helper.sh.request")).unwrap()).unwrap();
        assert_eq!(request["science_context"],context);
    }

    fn endpoints(mode: ProfileMode) -> Vec<Endpoint> {
        (0u8..24)
            .map(|id| {
                let stream = if id < 8 {
                    StreamKind::Time
                } else {
                    StreamKind::Spec
                };
                let enabled = match mode {
                    ProfileMode::TimeOnly => stream == StreamKind::Time,
                    ProfileMode::SpecOnly => stream == StreamKind::Spec,
                    ProfileMode::TimeSpec => true,
                };
                Endpoint {
                    endpoint_id: id,
                    stream,
                    enabled,
                    destination_ip: "10.0.1.16".into(),
                    destination_mac: "08:c0:eb:d5:95:b2".into(),
                    source_port: 4000 + id as u16,
                    destination_port: 4300 + id as u16,
                }
            })
            .collect()
    }

    fn configure_request(mode: ProfileMode) -> ConfigureRequest {
        ConfigureRequest {
            allow_mts_commissioning: false,
            bitstream_id: "fengine-current".into(),
            board_id: 1,
            clock_reference: ClockReference::External10Mhz,
            update_mode: ConfigureUpdateMode::Full,
            receiver_stream_accepting: None,
            profile: Profile {
                sample_rate_msps: 160,
                mode,
                center_mhz: 200.0,
            },
            source: SourceIdentity {
                ip: "10.0.1.1".into(),
                mac: "02:00:00:00:00:01".into(),
            },
            endpoints: endpoints(mode),
        }
    }

    fn qualified_mts() -> crate::config::MtsQualification {
        crate::config::MtsQualification {
            status: "qualified".into(),
            mts_adc_target_latency: Some(492),
            mts_dac_target_latency: Some(-1),
            campaign: Some(crate::config::MtsCampaignProof {
                discovery: crate::config::MtsCampaignCycles {
                    rfdc_reset: 20, overlay_reload: 10, lmk_reload: 10, passed: 40,
                },
                fixed: crate::config::MtsCampaignCycles {
                    rfdc_reset: 20, overlay_reload: 10, lmk_reload: 10, passed: 40,
                },
                observed_adc_max: 456,
                observed_dac_max: 768,
                adc_margin: 20,
                dac_margin: 16,
                latency_quantum: 12,
                strict_headroom_quanta: 1,
                dac_sysref_t1_period: 720,
                frozen_evidence_bounds: crate::config::MtsLatencyBounds {
                    adc: crate::config::MtsMinMax { min: 360, max: 456 },
                    dac: crate::config::MtsMinMax { min: 32, max: 416 },
                },
                frozen_fixed_targets: crate::config::MtsLatencyTargets { adc: 492, dac: -1 },
                dac_nominal_target: 400,
                dac_period_branch_ceiling: 392,
                dac_alignment_mode: "single_device_relative".into(),
                dac_deterministic_target_feasible: false,
                dac_deterministic_infeasible_witness: vec![32, 384, 416],
                lmk_settle_seconds: crate::config::MtsSettleSeconds {
                    discovery: 3.0, fixed: 3.0,
                },
                evidence_sha256: "1".repeat(64),
            }),
        }
    }

    fn fixture(script: &str, operation_timeout_seconds: u64) -> (TempDir, AppState) {
        let temp = TempDir::new().unwrap();
        let bitstream = temp.path().join("test.bit");
        std::fs::write(&bitstream, b"bitstream").unwrap();
        let sha = hex::encode(Sha256::digest(b"bitstream"));
        let helper = temp.path().join("helper.sh");
        std::fs::write(&helper, script).unwrap();
        let mut permissions = std::fs::metadata(&helper).unwrap().permissions();
        permissions.set_mode(0o755);
        std::fs::set_permissions(&helper, permissions).unwrap();
        let config_path = temp.path().join("config.json");
        std::fs::write(&config_path, "{}").unwrap();
        let runtime = RuntimeConfig::validate(
            config_path,
            AgentConfig {
                listen: "127.0.0.1:8010".into(),
                management_interface: "lo".into(),
                python_executable: Path::new("/bin/sh").to_path_buf(),
                helper_path: helper,
                helper_pythonpath: temp.path().to_path_buf(),
                default_bitstream_id: "fengine-current".into(),
                diagnostic_only: false,
                science_worker: false,
                configure_timeout_seconds: operation_timeout_seconds,
                operation_timeout_seconds,
                bitstreams: vec![BitstreamSpec {
                    id: "fengine-current".into(),
                    path: bitstream,
                    sha256: sha,
                    core_version: "0x00010036".into(),
                    scaling_profile: "qmc16383of8192-pfb16-fft0556".into(),
                    pfb_output_shift: 16,
                    coefficient_fraction_bits: 17,
                    fft_shift: "0x0556".into(),
                    required_qmc_gain: 1.9998779296875,
                    mts_qualifications: std::collections::HashMap::from([
                        ("onboard_tcxo".into(), qualified_mts()),
                        ("external_10mhz".into(), qualified_mts()),
                    ]),
                    profiles: vec![ProfileSpec {
                        sample_rate_msps: 160,
                        modes: vec![
                            ProfileMode::TimeOnly,
                            ProfileMode::SpecOnly,
                            ProfileMode::TimeSpec,
                        ],
                    }],
                }],
            },
            true,
        )
        .unwrap();
        (temp, AppState::new(runtime))
    }

    #[test]
    fn validates_all_five_profiles_and_endpoint_shape() {
        for (bandwidth, mode) in [
            (160, ProfileMode::TimeOnly),
            (160, ProfileMode::SpecOnly),
            (160, ProfileMode::TimeSpec),
            (320, ProfileMode::TimeOnly),
            (320, ProfileMode::SpecOnly),
        ] {
            let mut request = configure_request(mode);
            request.profile.sample_rate_msps = bandwidth;
            assert!(request.validate().is_ok());
        }
        let mut invalid_320_center = configure_request(ProfileMode::TimeOnly);
        invalid_320_center.profile.sample_rate_msps = 320;
        invalid_320_center.profile.center_mhz = 100.0;
        assert!(invalid_320_center
            .validate()
            .unwrap_err()
            .contains("160..1760"));
        let mut duplicate = configure_request(ProfileMode::TimeSpec);
        duplicate.endpoints[23].endpoint_id = 22;
        assert!(duplicate.validate().unwrap_err().contains("0..23"));
        let mut wrong_stream = configure_request(ProfileMode::TimeSpec);
        wrong_stream.endpoints[0].stream = StreamKind::Spec;
        assert!(wrong_stream
            .validate()
            .unwrap_err()
            .contains("must use stream"));
        let mut bad_mask = configure_request(ProfileMode::TimeOnly);
        bad_mask.endpoints[8].enabled = true;
        assert!(bad_mask.validate().unwrap_err().contains("enable mask"));

        let mut hot = configure_request(ProfileMode::SpecOnly);
        hot.update_mode = ConfigureUpdateMode::ClockPreserving;
        assert!(hot
            .validate()
            .unwrap_err()
            .contains("receiver_stream_accepting=false"));
        hot.receiver_stream_accepting = Some(false);
        assert!(hot.validate().is_ok());
    }

    #[test]
    fn validates_current_dac_first_nyquist_and_offset_bounds() {
        let request = |center_mhz: f64, rf_frequency_mhz: f64| DacRequest {
            expected_board_id: 1,
            center_mhz,
            channels: (0..8)
                .map(|channel| crate::model::DacChannel {
                    channel,
                    enabled: true,
                    rf_frequency_mhz,
                    amplitude_percent: 25.0,
                    phase_deg: 0.0,
                })
                .collect(),
        };
        assert!(request(160.0, 1.0).validate().is_ok());
        assert!(request(1760.0, 1919.999).validate().is_ok());
        assert!(request(1760.0, 1920.0)
            .validate()
            .unwrap_err()
            .contains("upper bound exclusive"));
        assert!(request(200.0, 360.001)
            .validate()
            .unwrap_err()
            .contains("+/-160"));
    }

    #[test]
    fn negative_control_accepts_frozen_external_request_profiles_only() {
        let request = |profile_id: &str| ClockDiagnosticPrepareRequest {
            expected_board_id: 1,
            profile_id: profile_id.into(),
            sample_rate_msps: 320,
            center_mhz: 1020.0,
            receiver_stream_accepting: false,
            mts_target_mode: MtsTargetMode::Fixed,
            mts_adc_target_latency: Some(756),
            mts_dac_target_latency: Some(252),
            verify_sysref_negative_control: true,
            attempt_kind: "overlay_reload".into(),
        };
        for profile_id in [
            "160m_10m_request_manual_clkin2",
            "160m_5m_request_manual_clkin2",
            "160m_10m_request_clkin2_sdclkout3_phase_15",
            "160m_5m_request_clkin2_sdclkout3_phase_15",
        ] {
            assert!(request(profile_id).validate().is_ok(), "{profile_id}");
        }
        for profile_id in [
            "160m_10m_cont_manual_clkin2",
            "160m_10m_request_manual_clkin0",
        ] {
            assert!(request(profile_id)
                .validate()
                .unwrap_err()
                .contains("external request profile"));
        }
        assert!(request("160m_10m_request_clkin2_sdclkout3_phase_32")
            .validate()
            .unwrap_err()
            .contains("not a frozen"));
    }

    #[test]
    fn diagnostic_catalog_requires_fresh_external_commissioning_without_inheriting_onboard() {
        let (_temp, state) = fixture("#!/bin/sh\nread input\nprintf '{\"ok\":true,\"result\":{}}\\n'\n", 2);
        let mut cfg = state.runtime.config.clone();
        cfg.diagnostic_only = true;
        let onboard = cfg.bitstreams[0].mts_qualifications.get_mut("onboard_tcxo").unwrap();
        onboard.status = "pending".into();
        onboard.mts_adc_target_latency = None;
        onboard.mts_dac_target_latency = None;
        onboard.campaign = None;
        let external = cfg.bitstreams[0].mts_qualifications.get_mut("external_10mhz").unwrap();
        external.status = "commissioning".into();
        let proof = external.campaign.as_mut().unwrap();
        for counts in [&mut proof.discovery, &mut proof.fixed] {
            counts.rfdc_reset=2; counts.overlay_reload=2; counts.lmk_reload=2; counts.passed=6;
        }
        assert!(RuntimeConfig::validate(Path::new("/x").into(), cfg.clone(), false).is_ok());
        let mut production = cfg.clone(); production.diagnostic_only=false;
        assert!(RuntimeConfig::validate(Path::new("/x").into(), production, false).is_err());
        cfg.bitstreams[0].mts_qualifications.get_mut("external_10mhz").unwrap().status="pending".into();
        assert!(RuntimeConfig::validate(Path::new("/x").into(), cfg, false).is_err());
    }

    #[test]
    fn short_mts_proof_requires_explicit_commissioning_scope() {
        let (_temp, state) = fixture("#!/bin/sh\nread input\nprintf '{\"ok\":true,\"result\":{}}\\n'\n", 2);
        let mut cfg = state.runtime.config.clone();
        let q = cfg.bitstreams[0].mts_qualifications.get_mut("external_10mhz").unwrap();
        *q = qualified_mts();
        let proof = q.campaign.as_mut().unwrap();
        for cycles in [&mut proof.discovery, &mut proof.fixed] {
            cycles.rfdc_reset=2; cycles.overlay_reload=2; cycles.lmk_reload=2; cycles.passed=6;
        }
        assert!(RuntimeConfig::validate(Path::new("/x").into(), cfg.clone(), false).is_err());
        cfg.bitstreams[0].mts_qualifications.get_mut("external_10mhz").unwrap().status="commissioning".into();
        assert!(RuntimeConfig::validate(Path::new("/x").into(), cfg, false).is_ok());
        let mut body=serde_json::to_value(configure_request(ProfileMode::SpecOnly)).unwrap();
        body.as_object_mut().unwrap().remove("allow_mts_commissioning");
        assert!(!serde_json::from_value::<ConfigureRequest>(body).unwrap().allow_mts_commissioning);
    }

    #[test]
    fn catalog_paths_are_fixed_and_absolute() {
        let (_temp, state) = fixture(
            "#!/bin/sh\nread input\nprintf '{\"ok\":true,\"result\":{}}\\n'\n",
            2,
        );
        let resolved = state.runtime.bitstream("fengine-current").unwrap();
        assert_eq!(resolved.helper.mts_adc_target_latency, Some(492));
        assert_eq!(resolved.helper.mts_dac_target_latency, Some(-1));
        assert!(state.runtime.bitstream("../../tmp/other.bit").is_none());
        let mut missing_target = state.runtime.config.clone();
        missing_target.bitstreams[0].mts_qualifications
            .get_mut("onboard_tcxo").unwrap().mts_adc_target_latency = None;
        assert!(
            RuntimeConfig::validate(Path::new("/x").into(), missing_target, false)
                .unwrap_err()
                .contains("has no ADC MTS target")
        );
        let mut missing_campaign = state.runtime.config.clone();
        missing_campaign.bitstreams[0].mts_qualifications
            .get_mut("onboard_tcxo").unwrap().campaign = None;
        assert!(
            RuntimeConfig::validate(Path::new("/x").into(), missing_campaign, false)
                .unwrap_err()
                .contains("campaign proof")
        );
        let mut wrong_target = state.runtime.config.clone();
        wrong_target.bitstreams[0].mts_qualifications
            .get_mut("onboard_tcxo").unwrap().mts_adc_target_latency = Some(-1);
        assert!(
            RuntimeConfig::validate(Path::new("/x").into(), wrong_target, false)
                .unwrap_err()
                .contains("invalid MTS targets")
        );
        let mut wrong_envelope = state.runtime.config.clone();
        wrong_envelope.bitstreams[0].mts_qualifications
            .get_mut("onboard_tcxo").unwrap()
            .campaign
            .as_mut()
            .unwrap()
            .frozen_evidence_bounds
            .dac
            .min = 500;
        assert!(
            RuntimeConfig::validate(Path::new("/x").into(), wrong_envelope, false)
                .unwrap_err()
                .contains("invalid MTS campaign contract")
        );
        let mut short_settle = state.runtime.config.clone();
        short_settle.bitstreams[0].mts_qualifications
            .get_mut("onboard_tcxo").unwrap()
            .campaign
            .as_mut()
            .unwrap()
            .lmk_settle_seconds
            .fixed = 1.0;
        assert!(
            RuntimeConfig::validate(Path::new("/x").into(), short_settle, false)
                .unwrap_err()
                .contains("invalid MTS campaign contract")
        );
        let mut stale_target = state.runtime.config.clone();
        stale_target.bitstreams[0].mts_qualifications
            .get_mut("onboard_tcxo").unwrap().status = "pending".into();
        assert!(
            RuntimeConfig::validate(Path::new("/x").into(), stale_target, false)
                .unwrap_err()
                .contains("pending but contains qualification results")
        );
        let mut config = state.runtime.config.clone();
        config.bitstreams[0].path = Path::new("relative.bit").to_path_buf();
        assert!(
            RuntimeConfig::validate(Path::new("/x").into(), config, false)
                .unwrap_err()
                .contains("absolute")
        );
    }

    #[tokio::test]
    async fn fake_helper_runs_full_http_operation_and_maps_errors() {
        let (_temp, state) = fixture(
            "#!/bin/sh\ncommand=$1\ninput=$(cat)\nif [ \"$command\" = reset ]; then printf '{\"ok\":false,\"error\":{\"code\":\"BOARD_ID_MISMATCH\",\"message\":\"wrong board\"}}\\n'; exit 3; fi\nprintf '{\"ok\":true,\"result\":{\"command\":\"%s\"}}\\n' \"$command\"\n",
            2,
        );
        let app = app(state);
        let configure = configure_request(ProfileMode::TimeSpec);
        let dac = DacRequest {
            expected_board_id: 1,
            center_mhz: 200.0,
            channels: (0..8)
                .map(|channel| crate::model::DacChannel {
                    channel,
                    enabled: true,
                    rf_frequency_mhz: 200.01,
                    amplitude_percent: 25.0,
                    phase_deg: channel as f64,
                })
                .collect(),
        };
        for (method, path, payload, expected_command) in [
            (
                "POST",
                "/api/v2/configure",
                Some(serde_json::to_value(configure).unwrap()),
                "configure",
            ),
            (
                "POST",
                "/api/v2/start",
                Some(json!({"expected_board_id": 1})),
                "start",
            ),
            ("GET", "/api/v2/status", None, "status"),
            (
                "GET",
                "/api/v2/rfdc/calibration",
                None,
                "calibration-status",
            ),
            (
                "POST",
                "/api/v2/rfdc/calibration/freeze",
                Some(json!({"expected_board_id": 1})),
                "calibration-freeze",
            ),
            (
                "POST",
                "/api/v2/rfdc/calibration/unfreeze",
                Some(json!({"expected_board_id": 1})),
                "calibration-unfreeze",
            ),
            (
                "POST",
                "/api/v2/rfdc/calibration/preview",
                Some(json!({
                    "expected_board_id": 1,
                    "training_dac_active": true,
                    "training_amplitude_percent": 100.0
                })),
                "calibration-preview",
            ),
            (
                "POST",
                "/api/v2/rfdc/calibration/train-freeze",
                Some(json!({
                    "expected_board_id": 1,
                    "training_dac_active": true,
                    "training_amplitude_percent": 100.0
                })),
                "calibration-train-freeze",
            ),
            (
                "PUT",
                "/api/v2/dac",
                Some(serde_json::to_value(dac).unwrap()),
                "set-dac",
            ),
            ("POST", "/api/v2/stop", None, "stop"),
        ] {
            let mut request = axum::http::Request::builder().method(method).uri(path);
            let body = if let Some(payload) = payload {
                request = request.header("content-type", "application/json");
                Body::from(serde_json::to_vec(&payload).unwrap())
            } else {
                Body::empty()
            };
            let response = app
                .clone()
                .oneshot(request.body(body).unwrap())
                .await
                .unwrap();
            assert_eq!(response.status(), StatusCode::OK, "{method} {path}");
            let body: Value =
                serde_json::from_slice(&response.into_body().collect().await.unwrap().to_bytes())
                    .unwrap();
            assert_eq!(body["result"]["command"], expected_command);
        }

        let request = axum::http::Request::builder()
            .method("POST")
            .uri("/api/v2/reset")
            .header("content-type", "application/json")
            .body(Body::from(r#"{"expected_board_id":1}"#))
            .unwrap();
        let response = app.oneshot(request).await.unwrap();
        assert_eq!(response.status(), StatusCode::CONFLICT);
        let body: Value =
            serde_json::from_slice(&response.into_body().collect().await.unwrap().to_bytes())
                .unwrap();
        assert_eq!(body["code"], "BOARD_ID_MISMATCH");
    }

    #[tokio::test]
    async fn v1_routes_are_not_registered() {
        let (_temp, state) = fixture(
            "#!/bin/sh\nread input\nprintf '{\"ok\":true,\"result\":{}}\\n'\n",
            2,
        );
        let retired_route = ["/api/", "v1", "/status"].concat();
        let response = app(state)
            .oneshot(
                axum::http::Request::builder()
                    .uri(retired_route)
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();
        assert_eq!(response.status(), StatusCode::NOT_FOUND);
    }

    #[tokio::test]
    async fn hardware_busy_and_timeout_are_explicit() {
        let (_temp, state) = fixture(
            "#!/bin/sh\ncat >/dev/null\nsleep 2\nprintf '{\"ok\":true,\"result\":{}}\\n'\n",
            1,
        );
        let locked = state.hardware.lock().await;
        let response = run_hardware(
            &state,
            "status",
            &state.runtime.default_bitstream().helper,
            json!({}),
            1,
        )
        .await
        .unwrap_err();
        assert_eq!(response.status, StatusCode::CONFLICT);
        assert_eq!(response.body.code, "HARDWARE_BUSY");
        drop(locked);
        let response = run_hardware(
            &state,
            "status",
            &state.runtime.default_bitstream().helper,
            json!({}),
            1,
        )
        .await
        .unwrap_err();
        assert_eq!(response.status, StatusCode::GATEWAY_TIMEOUT);
        assert_eq!(response.body.code, "PYTHON_TIMEOUT");
    }

    #[test]
    fn gain_request_contract() {
        let good = json!({"expected_board_id":0,"receiver_stream_accepting":false,
            "channels":[{"adc":0,"time_gain":1.2},{"adc":7,"spec_gain":16,"dsa_db":27}]});
        let request: GainRequest = serde_json::from_value(good.clone()).unwrap();
        request.validate().unwrap();
        for channels in [json!([]), json!([{"adc":0}]), json!([{"adc":8,"time_gain":1}]),
            json!([{"adc":0,"time_gain":0}]), json!([{"adc":0,"dsa_db":0.5}]),
            json!([{"adc":0,"time_gain":1},{"adc":0,"spec_gain":1}])] {
            let mut body=good.clone();body["channels"]=channels;
            let invalid:GainRequest=serde_json::from_value(body).unwrap();
            assert!(invalid.validate().is_err());
        }
        let mut bad=good;bad["channels"][0]["extra"]=json!(1);
        assert!(serde_json::from_value::<GainRequest>(bad).is_err());
    }

    #[tokio::test]
    async fn gain_routes_dispatch_and_reject_invalid_requests() {
        let (_temp, state)=fixture("#!/bin/sh\ncat >/dev/null\nprintf '{\"ok\":true,\"result\":{\"command\":\"%s\"}}' \"$1\"\n", 2);
        for (method,body,command) in [("GET",None,"gain-status"),
            ("POST",Some(json!({"expected_board_id":0,"receiver_stream_accepting":false,
                "channels":[{"adc":0,"time_gain":1.2}]})),"gain-apply")] {
            let response=app(state.clone()).oneshot(axum::http::Request::builder()
                .method(method).uri("/api/v2/gain").header("content-type","application/json")
                .body(Body::from(body.map(|b|b.to_string()).unwrap_or_default())).unwrap()).await.unwrap();
            assert_eq!(response.status(),StatusCode::OK);
            let bytes=response.into_body().collect().await.unwrap().to_bytes();
            assert!(String::from_utf8_lossy(&bytes).contains(command));
        }
        let response=app(state).oneshot(axum::http::Request::builder().method("POST")
            .uri("/api/v2/gain").header("content-type","application/json")
            .body(Body::from(r#"{"expected_board_id":0,"receiver_stream_accepting":false,"channels":[]}"#)).unwrap()).await.unwrap();
        assert_eq!(response.status(),StatusCode::BAD_REQUEST);
    }

    #[tokio::test]
    async fn correction_routes_validate_and_dispatch_full_u64_identity() {
        let (_temp,state)=fixture("#!/bin/sh\ncat >/dev/null\nprintf '{\"ok\":true,\"result\":{\"command\":\"%s\"}}' \"$1\"\n",2);
        for (method,body,status) in [("GET",None,StatusCode::OK),
            ("POST",Some(json!({"expected_board_id":1,"expected_correction_id":"18446744073709551614","model_tag":"18446744073709551615","channels":[{"adc":1,"phase_deg":90}]})),StatusCode::OK),
            ("POST",Some(json!({"expected_board_id":1,"expected_correction_id":"0","channels":[]})),StatusCode::BAD_REQUEST),
            ("POST",Some(json!({"expected_board_id":1,"expected_correction_id":"0","channels":[{"adc":0,"delay_ns":0},{"adc":0,"phase_deg":1}]})),StatusCode::BAD_REQUEST),
            ("POST",Some(json!({"expected_board_id":1,"expected_correction_id":"0","delay_rate":0,"channels":[{"adc":0,"delay_ns":0}]})),StatusCode::BAD_REQUEST)] {
            let response=app(state.clone()).oneshot(axum::http::Request::builder().method(method)
                .uri("/api/v2/correction").header("content-type","application/json")
                .body(Body::from(body.map(|b|b.to_string()).unwrap_or_default())).unwrap()).await.unwrap();
            assert_eq!(response.status(),status);
            if status==StatusCode::OK {
                let bytes=response.into_body().collect().await.unwrap().to_bytes();
                assert!(String::from_utf8_lossy(&bytes).contains(if method=="GET" {"correction-status"} else {"correction-apply"}));
            }
        }
    }

    #[tokio::test]
    async fn rf_workpoint_routes_use_independent_single_bank_commands() {
        let (_temp,state)=fixture("#!/bin/sh\ncat >/dev/null\nprintf '{\"ok\":true,\"result\":{\"command\":\"%s\"}}' \"$1\"\n",2);
        for (path,command) in [("/api/v2/receiver/workpoint","receiver-workpoint"),("/api/v2/source/workpoint","source-workpoint")] {
            assert!(crate::worker::supported(command));
            let response=app(state.clone()).oneshot(axum::http::Request::builder().method("POST").uri(path)
                .header("content-type","application/json").body(Body::from("{}")).unwrap()).await.unwrap();
            assert_eq!(response.status(),StatusCode::OK,"{path}");
            let bytes=response.into_body().collect().await.unwrap().to_bytes();
            assert!(String::from_utf8_lossy(&bytes).contains(command),"{path}");

        }
    }

    #[tokio::test]
    async fn independent_receiver_and_pps_routes_use_the_supervised_helper() {
        let (_temp,state)=fixture("#!/bin/sh\ncat >/dev/null\nprintf '{\"ok\":true,\"result\":{\"command\":\"%s\"}}' \"$1\"\n",2);
        for (method,path,command) in [
            ("GET","/api/v2/receiver/configuration","independent-receiver-configuration"),
            ("POST","/api/v2/receiver/configuration","independent-receiver-configure"),
            ("GET","/api/v2/time/pps","independent-pps-status"),
            ("GET","/api/v2/time/evidence","time-evidence"),
            ("POST","/api/v2/gain/dsa","dsa-apply"),
            ("POST","/api/v2/diagnostics/adc","adc-capture"),
            ("GET","/api/v2/diagnostics/integrity","integrity-status"),
            ("GET","/api/v2/routing","routing-status"),
            ("GET","/api/v2/operations/00000000-0000-0000-0000-000000000001","science-operation-status"),
            ("GET","/api/v2/receiver/models/status?operation_id=00000000-0000-0000-0000-000000000001","independent-receiver-status"),
            ("GET","/api/v2/source/models/status?operation_id=00000000-0000-0000-0000-000000000001","independent-source-status"),
            ("GET","/api/v2/source/configuration","source-status"),
            ("POST","/api/v2/source/configuration","independent-source-configure"),
            ("GET","/api/v2/source/output","source-status"),
            ("POST","/api/v2/source/output","independent-source-output"),
            ("POST","/api/v2/source/prepare","independent-source-prepare"),
            ("POST","/api/v2/diagnostics/timing/marker","timing-marker"),
            ("POST","/api/v2/diagnostics/timing","timing-capture"),
            ("POST","/api/v2/diagnostics/timing/qualify","timing-qualify"),
            ("POST","/api/v2/diagnostics/timing/reuse","timing-reuse"),
        ] {
            let response=app(state.clone()).oneshot(axum::http::Request::builder().method(method).uri(path)
                .header("content-type","application/json")
                .body(Body::from(if method=="POST" {"{}"}else{""})).unwrap()).await.unwrap();
            assert_eq!(response.status(),StatusCode::OK,"{path}");
            let bytes=response.into_body().collect().await.unwrap().to_bytes();
            assert!(String::from_utf8_lossy(&bytes).contains(command),"{path}");
            if command=="source-status" {
                let response:Value=serde_json::from_slice(&bytes).unwrap();
                let clock=&response["result"]["clock_exchange"];
                assert_eq!(clock["schema"],"t510.clock-exchange.v1");
                let before=clock["server_received_unix_ns"].as_str().unwrap().parse::<u128>().unwrap();
                let after=clock["server_sent_unix_ns"].as_str().unwrap().parse::<u128>().unwrap();
                assert!(after>=before);
                assert!(clock["server_elapsed_monotonic_ns"].is_string());
            }
        }
    }

    #[tokio::test]
    async fn routing_write_requires_owner_context_and_forwards_it() {
        let (_temp,state)=fixture("#!/bin/sh\ncat >/dev/null\nprintf '{\"ok\":true,\"result\":{\"command\":\"%s\"}}' \"$1\"\n",2);
        for owned in [false,true] {
            let mut request=axum::http::Request::builder().method("POST").uri("/api/v2/routing").header("content-type","application/json");
            if owned {
                for (name,value) in [("X-Science-Owner","hub:env"),("X-Science-Generation","1"),("X-Science-Observation","env"),("X-Science-Operation","00000000-0000-0000-0000-000000000001")] {
                    request=request.header(name,value);
                }
            }
            let response=app(state.clone()).oneshot(request.body(Body::from("{}")).unwrap()).await.unwrap();
            assert_eq!(response.status(),if owned {StatusCode::OK}else{StatusCode::CONFLICT});
        }
    }

    #[tokio::test]
    async fn flow_routing_uses_the_real_helper_with_and_without_a_worker() {
        async fn send(router: &Router, request: Request, expected: StatusCode) -> Value {
            let response = router.clone().oneshot(request).await.unwrap();
            let status = response.status();
            let body = response.into_body().collect().await.unwrap().to_bytes();
            assert_eq!(status, expected, "{}", String::from_utf8_lossy(&body));
            serde_json::from_slice(&body).unwrap()
        }

        let read = |path: &str| Request::builder().uri(path).body(Body::empty()).unwrap();
        let update = |id: Option<&str>, plan: &Value| {
            let mut request = Request::builder()
                .method("POST")
                .uri("/api/v2/routing/flows")
                .header("content-type", "application/json");
            if let Some(id) = id {
                request = request
                    .header("X-Science-Owner", "centerhub:environment:test")
                    .header("X-Science-Generation", "9007199254740993")
                    .header("X-Science-Observation", "test")
                    .header("X-Science-Operation", id);
            }
            request.body(Body::from(plan.to_string())).unwrap()
        };

        for worker in [false, true] {
            let (_temp, mut state) =
                fixture(include_str!("../../../tests/t510_routing_fixture.py"), 3);
            let config = &mut Arc::get_mut(&mut state.runtime).unwrap().config;
            config.python_executable = "/usr/bin/python3".into();
            config.helper_pythonpath = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
            config.science_worker = worker;
            let router = app(state.clone());

            let capabilities = send(&router, read("/api/v2/capabilities"), StatusCode::OK).await;
            let operations = &capabilities["result"]["operations"];
            assert_eq!(operations["resident_control"]["enabled"], worker);
            assert_eq!(operations["online_dsa"]["requires_receiver_isolation"], true);
            assert_eq!(operations["online_dsa"]["hardware_quality_marker"], false);
            assert_eq!(operations["gain"]["requires_stopped_unarmed"], true);
            let advertised = &operations["flow_routing"];
            assert_eq!(advertised["schema"], "t510.flow-routing.v1");
            assert_eq!(advertised["profiles_msps"]["320"], json!(["time_only", "spec_only"]));
            let path = advertised["path"].as_str().unwrap();
            let before = send(&router, read(path), StatusCode::OK).await;
            let mut rows = before["result"]["endpoints"].clone();
            assert_eq!(before["result"]["profile"]["mode"], "time_spec");
            assert_eq!(rows[0]["stream"], "TIME");
            assert_eq!(rows[16]["stream"], "SPEC");
            rows[0]["destination_port"] = json!(12003);
            rows[16]["destination_port"] = json!(19223);
            let mut plan = json!({
                "expected_board_id": before["result"]["board_id"],
                "expected_route_sha256": before["result"]["route_sha256"],
                "receiver_stream_accepting": false,
                "endpoints": rows
            });
            send(&router, update(None, &plan), StatusCode::CONFLICT).await;

            let id = "00000000-0000-0000-0000-000000000001";
            // Both routes share the same Agent-level admission lock.
            let guard = state.hardware.lock().await;
            let busy = send(&router, update(Some(id), &plan), StatusCode::CONFLICT).await;
            assert_eq!(busy["code"], "HARDWARE_BUSY");
            drop(guard);
            let done = send(&router, update(Some(id), &plan), StatusCode::OK).await;
            assert_eq!(done["result"]["changed_endpoint_ids"], json!([0, 16]));
            assert_eq!(done["result"]["endpoints"][0]["destination_port"], 12003);
            assert_eq!(done["result"]["endpoints"][16]["destination_port"], 19223);
            assert_eq!(done["result"]["preserved_identity"]["unchanged"], true);

            let diagnostics = state.worker.diagnostics().await;
            assert_eq!(diagnostics["requests"], if worker { 2 } else { 0 });
            state.worker.invalidate().await;
            let receipt_path = format!("/api/v2/operations/{id}");
            let receipt = send(&router, read(&receipt_path), StatusCode::OK).await;
            assert_eq!(receipt["result"]["state"], "DONE");
            assert_eq!(receipt["result"]["result"], done["result"]);
            let replay = send(&router, update(Some(id), &plan), StatusCode::OK).await;
            assert_eq!(replay["result"], done["result"]);

            let stale_id = "00000000-0000-0000-0000-000000000002";
            plan["expected_route_sha256"] = json!("0".repeat(64));
            let rejection = send(&router, update(Some(stale_id), &plan), StatusCode::CONFLICT).await;
            assert_eq!(rejection["code"], "FLOW_ROUTING_CONFLICT");
            let stale_path = format!("/api/v2/operations/{stale_id}");
            let receipt = send(&router, read(&stale_path), StatusCode::OK).await;
            assert_eq!(receipt["result"]["state"], "REJECTED");
            assert_eq!(receipt["result"]["request"], plan);
        }
    }

    #[test]
    fn help_and_openapi_cover_every_public_route() {
        let value: Value = serde_json::from_str(OPENAPI_JSON).unwrap();
        for path in value["paths"].as_object().unwrap().keys() {
            assert!(HELP_HTML.contains(path), "help is missing {path}");
        }
        assert!(HELP_HTML.contains("security_mode=none"));
        assert!(HELP_HTML.contains("does not calculate packet rates"));
        assert_eq!(
            value["components"]["schemas"]["Profile"]["oneOf"]
                .as_array()
                .unwrap()
                .len(),
            2
        );
        assert_eq!(
            value["components"]["schemas"]["DacChannel"]["properties"]["rf_frequency_mhz"]
                ["exclusiveMaximum"],
            1920
        );
        assert_eq!(
            value["components"]["schemas"]["CalibrationRequest"]["properties"]
                ["training_dac_active"]["default"],
            false
        );
    }
}
