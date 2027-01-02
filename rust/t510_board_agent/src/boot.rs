//! Cold start is opt-in via a provisioned identity and an explicit full configure request.
//! Never infer a board number from its address or replay a failed write on service restart.
use super::*;
use std::fs;
const PROFILE: &str = "/etc/t510-agent/boot.json";
const RECEIPT: &str = "/run/t510-boot.json";
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Profile {
    device_uid: String,
    revision: String,
    bitstream_sha256: String,
    configure: ConfigureRequest,
}
fn validate(profile: &Profile, uid: &str, sha: &str) -> Result<(), String> {
    let c = &profile.configure;
    if uid != profile.device_uid || c.board_id == 0 || profile.revision.is_empty() {
        return Err("IDENTITY_CONFLICT".into());
    }
    if profile.bitstream_sha256 != sha
        || c.update_mode != model::ConfigureUpdateMode::Full
        || c.receiver_stream_accepting != Some(false)
    {
        return Err("invalid cold start profile or unverified image".into());
    }
    c.validate()
}
fn verify(s: &Value, board: u16, external: bool, spec_commissioning: bool) -> Result<(), String> {
    if s["board_id"] != board || s["streaming"] != false {
        return Err("board identity or idle readback failed".into());
    }
    if s["clock"]["configured"] != true
        || s["clock"]["errors"] != json!([])
        || (external
            && (s["clock"]["selected_ref"] != "external_10mhz"
                || s["clock"]["pll1_lock"] != 1
                || s["clock"]["pll2_lock"] != 1))
    {
        return Err("clock readback failed".into());
    }
    for side in ["adc", "dac"] {
        let m = &s["mts"][side];
        let target = m["target_latency"].as_u64().ok_or("missing MTS target")?;
        let latency = m["active_measured_latency"]
            .as_array()
            .ok_or("missing MTS measurements")?;
        if s["mts"]["available"] != true
            || m["tiles"] != 15
            || latency.len() != 4
            || !latency[0].is_u64()
            || latency[0] == 0
            || !latency.iter().all(|x| x == &latency[0])
        {
            return Err(format!("MTS {side} incomplete or inconsistent"));
        }
        if latency[0] != target
            && !(side == "dac"
                && spec_commissioning
                && s["profile"]["mode"] == "spec_only"
                && s["dac"]["enable_mask"] == 0
                && s["dac"]["source"] == "register-readback")
        {
            return Err(format!("MTS {side} readback failed"));
        }
    }
    Ok(())
}
fn receipt() -> Value {
    match fs::read(RECEIPT) {
        Ok(b) => serde_json::from_slice(&b).unwrap_or(json!({"state":"RECOVERING"})),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => json!({"state":"UNPROVISIONED"}),
        Err(e) => json!({"state":"FAULT","error":e.to_string()}),
    }
}
pub(super) async fn snapshot(State(s): State<AppState>) -> Json<Value> {
    let mut v = receipt();
    if s.booting.load(Ordering::Acquire) {
        if let Ok(bytes) = fs::read("/run/t510-configure-progress.json") {
            if let Ok(progress) = serde_json::from_slice::<Value>(&bytes) {
                if progress["stage"] == "WAIT_REFERENCE" {
                    v["state"] = json!("WAIT_REFERENCE");
                }
                v["stage"] = progress["stage"].clone();
            }
        }
    } else if v["state"] == "INITIALIZING" {
        v["state"] = json!("RECOVERING");
    }
    success(&s, v)
}
pub(super) async fn profile(State(s): State<AppState>) -> Result<Json<Value>, ApiError> {
    read().map(|p| success(&s, json!(p))).map_err(|e| {
        ApiError::new(
            &s,
            StatusCode::SERVICE_UNAVAILABLE,
            "PROFILE_UNAVAILABLE",
            e,
            None,
        )
    })
}
fn read() -> Result<Profile, String> {
    let raw = fs::read(PROFILE).map_err(|e| e.to_string())?;
    let value: Value = serde_json::from_slice(&raw).map_err(|e| e.to_string())?;
    if !value["configure"]["clock_reference"].is_string() {
        return Err("explicit clock_reference required".into());
    }
    serde_json::from_value(value).map_err(|e| e.to_string())
}
async fn initialize(s: AppState) -> Result<Value, String> {
    let p = read()?;
    let uid = system::device_uid(&system::interface_mac(
        &s.runtime.config.management_interface,
    )?);
    let bit = s
        .runtime
        .bitstream(&p.configure.bitstream_id)
        .ok_or("unknown startup bitstream")?;
    validate(&p, &uid, &bit.helper.sha256)?;
    let board = p.configure.board_id;
    controller::check_device(&uid, board)?;
    let external = p.configure.clock_reference == ClockReference::External10Mhz;
    let reference = if external {
        "external_10mhz"
    } else {
        "onboard_tcxo"
    };
    let qualification = bit
        .public
        .mts_qualifications
        .get(reference)
        .ok_or("missing MTS metadata")?
        .status
        .clone();
    let spec_commissioning = p.configure.allow_mts_commissioning
        && p.configure.profile.mode == model::ProfileMode::SpecOnly;
    let Json(v) = configure(State(s.clone()), Ok(Json(p.configure)))
        .await
        .map_err(|e| format!("{}: {}", e.body.code, e.body.message))?;
    verify(&v["result"]["status"], board, external, spec_commissioning)?;
    prepare_worker(&s).await?;
    Ok(
        json!({"state":"READY","device_uid":uid,"board_id":board,"revision":p.revision,"mts_qualification":qualification,"mts":v["result"]["status"]["mts"]}),
    )
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct SaveProfile {
    device_uid: String,
    board_id: u16,
    revision: String,
    allow_mts_commissioning: bool,
}

fn error(s: &AppState, e: impl Into<String>) -> ApiError {
    ApiError::new(s, StatusCode::CONFLICT, "BOOT_PROFILE_REJECTED", e, None)
}
async fn ensure_idle(s: &AppState, uid: &str, board: u16) -> Result<(), ApiError> {
    controller::check_device(uid, board).map_err(|e| error(s, e))?;
    let mac =
        system::interface_mac(&s.runtime.config.management_interface).map_err(|e| error(s, e))?;
    if uid != system::device_uid(&mac) {
        return Err(error(s, "UID mismatch"));
    }
    let Json(proof) = run_hardware_inner(
        s,
        "controller-idle",
        &s.runtime.default_bitstream().helper,
        json!({"expected_board_id":board}),
        s.runtime.config.operation_timeout_seconds,
    )
    .await?;
    if proof["result"]["idle"] != true {
        return Err(error(s, "board not idle"));
    }
    Ok(())
}
/// Freeze only a previously verified, explicitly selected full configuration.
pub(super) async fn save(
    State(s): State<AppState>,
    Json(t): Json<SaveProfile>,
) -> Result<Json<Value>, ApiError> {
    ensure_idle(&s, &t.device_uid, t.board_id).await?;
    let previous: Value = serde_json::from_slice(
        &fs::read("/run/t510-last-configure.json").map_err(|e| error(&s, e.to_string()))?,
    )
    .map_err(|e| error(&s, e.to_string()))?;
    let mut configure: ConfigureRequest = serde_json::from_value(previous["request"].clone())
        .map_err(|e| error(&s, e.to_string()))?;
    if configure.board_id != t.board_id
        || configure.allow_mts_commissioning != t.allow_mts_commissioning
    {
        return Err(error(
            &s,
            "last configure identity or commissioning policy differs",
        ));
    }
    configure.receiver_stream_accepting = Some(false);
    let bit = s
        .runtime
        .bitstream(&configure.bitstream_id)
        .ok_or_else(|| error(&s, "unknown image"))?;
    let profile = Profile {
        device_uid: t.device_uid,
        revision: t.revision,
        bitstream_sha256: bit.helper.sha256.clone(),
        configure,
    };
    if previous["bitstream"]["sha256"] != profile.bitstream_sha256 {
        return Err(error(&s, "image changed"));
    }
    validate(&profile, &profile.device_uid, &bit.helper.sha256).map_err(|e| error(&s, e))?;
    let Json(status) = status(State(s.clone())).await?;
    verify(
        &status["result"],
        t.board_id,
        profile.configure.clock_reference == ClockReference::External10Mhz,
        profile.configure.allow_mts_commissioning
            && profile.configure.profile.mode == model::ProfileMode::SpecOnly,
    )
    .map_err(|e| error(&s, e))?;
    if !Path::new(RECEIPT).exists() {
        controller::persist(Path::new(RECEIPT), &json!({"state":"PENDING_REBOOT"}))
            .map_err(|e| error(&s, e.to_string()))?;
    }
    controller::persist(Path::new(PROFILE), &profile).map_err(|e| error(&s, e.to_string()))?;
    Ok(success(
        &s,
        json!({"revision":profile.revision,"board_id":t.board_id,"effective":"next_boot"}),
    ))
}

pub fn begin(s: AppState) -> Result<bool, String> {
    if !Path::new(PROFILE).try_exists().map_err(|e| e.to_string())? {
        return Ok(false);
    }
    use std::io::Write;
    let mut marker = match fs::File::create_new(RECEIPT) {
        Ok(f) => f,
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {
            // A warm service restart only needs to open the existing driver.
            return Ok(!matches!(
                receipt()["state"].as_str(),
                Some("READY" | "PENDING_REBOOT")
            ));
        }
        Err(e) => return Err(e.to_string()),
    };
    marker
        .write_all(br#"{"state":"INITIALIZING"}"#)
        .map_err(|e| e.to_string())?;
    launch(s, "cold-start".into());
    Ok(true)
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Prepare {
    device_uid: String,
    board_id: u16,
    operation_id: String,
    revision: String,
}
pub(super) async fn prepare(
    State(s): State<AppState>,
    Json(t): Json<Prepare>,
) -> Result<Json<Value>, ApiError> {
    let p = read().map_err(|e| error(&s, e))?;
    if t.revision != p.revision
        || p.device_uid != t.device_uid
        || p.configure.board_id != t.board_id
        || t.operation_id.len() != 36
        || !t
            .operation_id
            .bytes()
            .all(|b| b.is_ascii_hexdigit() || b == b'-')
    {
        return Err(error(&s, "operation or frozen startup identity differs"));
    }
    let old = receipt();
    if old["operation_id"] == t.operation_id {
        return Ok(success(&s, old));
    }
    if old["state"] == "INITIALIZING" || old["state"] == "RECOVERING" {
        return Err(error(&s, "previous preparation outcome unknown"));
    }
    ensure_idle(&s, &t.device_uid, t.board_id).await?;
    let marker =
        json!({"state":"INITIALIZING","operation_id":t.operation_id,"revision":p.revision});
    fs::File::create_new(format!("/run/t510-prepare-{}", t.operation_id))
        .map_err(|e| error(&s, e.to_string()))?;
    controller::persist(Path::new(RECEIPT), &marker).map_err(|e| error(&s, e.to_string()))?;
    launch(s.clone(), t.operation_id);
    Ok(success(&s, marker))
}
fn launch(s: AppState, op: String) {
    s.booting.store(true, Ordering::Release);
    tokio::spawn(async move {
        let start = std::time::Instant::now();
        let _exclusive_boot = s.controller.read().await;
        let mut result = match initialize(s.clone()).await {
            Ok(r) => r,
            Err(e) => {
                json!({"state":if e=="IDENTITY_CONFLICT"{"IDENTITY_CONFLICT"}else{"FAULT"},"error":e})
            }
        };
        result["operation_id"] = json!(op);
        result["elapsed_ms"] = json!(start.elapsed().as_millis() as u64);
        let tmp = format!("{RECEIPT}.tmp");
        if let Err(e) = fs::write(&tmp, result.to_string()).and_then(|_| fs::rename(&tmp, RECEIPT))
        {
            tracing::error!(%e,"cannot persist boot receipt");
            return;
        }
        s.booting.store(false, Ordering::Release);
    });
}
pub(super) async fn gate(State(s): State<AppState>, req: Request, next: Next) -> Response {
    if s.booting.load(Ordering::Acquire)
        && !matches!(
            req.uri().path(),
            "/api/v2/boot/status" | "/api/v2/boot/profile" | "/api/v2/info" | "/api/v2/health"
        )
    {
        return ApiError::new(
            &s,
            StatusCode::SERVICE_UNAVAILABLE,
            "INITIALIZING",
            "cold start in progress",
            None,
        )
        .into_response();
    }
    next.run(req).await
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn readback_requires_all_tiles_and_idle() {
        let tile = json!({"target_latency":42,"tiles":15,"active_measured_latency":[42,42,42,42]});
        let mut s = json!({"board_id":124,"streaming":false,"clock":{"configured":true,"errors":[],"selected_ref":"external_10mhz","pll1_lock":1,"pll2_lock":1},"mts":{"available":true,"adc":tile,"dac":tile}});
        assert!(verify(&s, 124, true, false).is_ok());
        assert!(verify(&s, 125, true, false).is_err());
        s["mts"]["dac"]["target_latency"] = json!(46);
        s["profile"] = json!({"mode":"spec_only"});
        s["dac"] = json!({"enable_mask":0,"source":"register-readback"});
        assert!(verify(&s, 124, true, false).is_err());
        assert!(verify(&s, 124, true, true).is_ok());
        s["dac"]["enable_mask"] = json!(1);
        assert!(verify(&s, 124, true, true).is_err());
        s["dac"]["enable_mask"] = json!(0);
        s["mts"]["adc"]["active_measured_latency"][1] = json!(41);
        assert!(verify(&s, 124, true, true).is_err());
        assert!(verify(&s, 124, true, false).is_err());
    }
}
