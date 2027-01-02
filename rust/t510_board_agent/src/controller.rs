//! Optional commissioning-time binding for installations with portable controllers.
//! Controller tokens are distinct from science operation identities.
use super::*;
use std::{collections::BTreeMap, fs, io::Write};
const POLICY: &str = "/etc/t510-agent/controllers.json";
const CURRENT: &str = "/var/lib/t510-agent/controller.json";
#[derive(Deserialize)]
struct Policy {
    device_uid: String,
    board_id: u16,
    lab: String,
    controllers: BTreeMap<String, String>,
}
#[derive(Serialize, Deserialize, Debug, PartialEq)]
struct Binding {
    controller: String,
    generation: String,
    operation_id: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Transfer {
    expected_controller: String,
    expected_generation: String,
    device_uid: String,
    operation_id: String,
    controller: String,
}
fn load<T: serde::de::DeserializeOwned>(file: &str) -> Result<T, String> {
    serde_json::from_slice(&fs::read(file).map_err(|e| e.to_string())?).map_err(|e| e.to_string())
}
fn denied(s: &AppState, err: impl Into<String>) -> ApiError {
    ApiError::new(s, StatusCode::CONFLICT, "CONTROLLER_FENCE", err, None)
}
fn authenticate(policy: &Policy, h: &axum::http::HeaderMap) -> Option<String> {
    let v = h.get("x-hub-controller-key")?.to_str().ok()?;
    if v.len() < 32 {
        return None;
    }
    let mut matches = policy.controllers.iter().filter(|(_, k)| k.as_str() == v);
    let id = matches.next()?.0.clone();
    matches.next().is_none().then_some(id)
}
fn next(p: &Policy, b: &Binding, t: &Transfer, actor: &str) -> Result<Binding, String> {
    if p.device_uid != t.device_uid
        || t.operation_id.is_empty()
        || t.operation_id.len() > 128
        || t.controller == t.expected_controller
        || !p.controllers.contains_key(&t.controller)
        || !(t.expected_controller == p.lab && actor == t.controller
            || t.controller == p.lab && actor == t.expected_controller)
    {
        return Err("controller transfer not permitted".into());
    }
    let n = t
        .expected_generation
        .parse::<u64>()
        .ok()
        .and_then(|n| n.checked_add(1))
        .ok_or("invalid generation")?;
    let proposed = Binding {
        controller: t.controller.clone(),
        generation: n.to_string(),
        operation_id: t.operation_id.clone(),
    };
    if b == &proposed {
        return Ok(proposed);
    }
    if b.generation != t.expected_generation
        || b.controller != t.expected_controller
        || b.operation_id == t.operation_id
    {
        return Err("controller changed; reconcile the original operation".into());
    }
    Ok(proposed)
}
pub(super) fn persist(file: &Path, b: &impl Serialize) -> std::io::Result<()> {
    let tmp = file.with_extension("new");
    let mut f = fs::File::create(&tmp)?;
    f.write_all(&serde_json::to_vec(b)?)?;
    f.sync_all()?;
    fs::rename(tmp, file)?;
    fs::File::open(file.parent().unwrap())?.sync_all()
}
pub(super) fn check_device(uid: &str, board: u16) -> Result<(), String> {
    let p: Policy = load(POLICY)?;
    if p.device_uid != uid || board == 0 || p.board_id != board {
        return Err("IDENTITY_CONFLICT".into());
    }
    Ok(())
}
pub(super) async fn current(State(s): State<AppState>) -> Result<Json<Value>, ApiError> {
    let b: Binding = load(CURRENT).map_err(|e| denied(&s, e))?;
    Ok(success(&s, json!(b)))
}
pub(super) async fn transfer(
    State(s): State<AppState>,
    uri: axum::http::Uri,
    h: axum::http::HeaderMap,
    Json(t): Json<Transfer>,
) -> Result<Json<Value>, ApiError> {
    let _guard = s
        .controller
        .try_write()
        .map_err(|_| denied(&s, "another command is active"))?;
    if s.booting.load(Ordering::Acquire) {
        return Err(denied(&s, "initializing"));
    }
    let p: Policy = load(POLICY).map_err(|e| denied(&s, e))?;
    let actor = authenticate(&p, &h).ok_or_else(|| denied(&s, "unknown controller"))?;
    let b: Binding = load(CURRENT).map_err(|e| denied(&s, e))?;
    let proposed = next(&p, &b, &t, &actor).map_err(|e| denied(&s, e))?;
    if proposed == b {
        return Ok(success(&s, json!(b)));
    }
    let mac =
        system::interface_mac(&s.runtime.config.management_interface).map_err(|e| denied(&s, e))?;
    if system::device_uid(&mac) != p.device_uid || p.board_id == 0 {
        return Err(denied(&s, "identity mismatch"));
    }
    let Json(proof) = run_hardware_inner(
        &s,
        "controller-idle",
        &s.runtime.default_bitstream().helper,
        json!({"expected_board_id":p.board_id}),
        s.runtime.config.operation_timeout_seconds,
    )
    .await?;
    if proof["result"]["idle"] != true {
        return Err(denied(&s, "idle evidence missing"));
    }
    if uri.path() == "/api/v2/controller/check" {
        return Ok(success(&s, json!(b)));
    }
    persist(Path::new(CURRENT), &proposed).map_err(|e| denied(&s, e.to_string()))?;
    Ok(success(&s, json!(proposed)))
}
pub(super) async fn gate(State(s): State<AppState>, req: Request, next: Next) -> Response {
    if req.method() == axum::http::Method::GET
        || matches!(
            req.uri().path(),
            "/api/v2/controller/check" | "/api/v2/controller/transfer"
        )
    {
        return next.run(req).await;
    }
    let _exclusive;
    let _read;
    if matches!(
        req.uri().path(),
        "/api/v2/boot/profile" | "/api/v2/boot/prepare"
    ) {
        let Ok(guard) = s.controller.try_write() else {
            return denied(&s, "device busy").into_response();
        };
        _exclusive = guard;
    } else {
        let Ok(guard) = s.controller.try_read() else {
            return denied(&s, "transfer in progress").into_response();
        };
        _read = guard;
    }
    if Path::new(POLICY).try_exists().unwrap_or(true)
        || Path::new(CURRENT).try_exists().unwrap_or(true)
    {
        let policy = load::<Policy>(POLICY);
        let binding = load::<Binding>(CURRENT);
        let admitted = match (policy, binding) {
            (Ok(p), Ok(b)) => {
                system::interface_mac(&s.runtime.config.management_interface)
                    .is_ok_and(|mac| system::device_uid(&mac) == p.device_uid)
                    && authenticate(&p, req.headers()).as_deref() == Some(b.controller.as_str())
                    && req
                        .headers()
                        .get("x-hub-generation")
                        .and_then(|x| x.to_str().ok())
                        == Some(b.generation.as_str())
            }
            _ => false,
        };
        if !admitted {
            return denied(&s, "controller or generation mismatch").into_response();
        }
    }
    if s.booting.load(Ordering::Acquire) {
        return denied(&s, "initializing").into_response();
    }
    next.run(req).await
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn competing_takeovers_and_late_replays_are_rejected() {
        let p = Policy {
            device_uid: "uid".into(),
            board_id: 1,
            lab: "vm".into(),
            controllers: ["vm", "a", "b"]
                .into_iter()
                .map(|x| (x.into(), x.into()))
                .collect(),
        };
        let vm = Binding {
            controller: "vm".into(),
            generation: "9007199254740993".into(),
            operation_id: String::new(),
        };
        let mut t = Transfer {
            expected_controller: "vm".into(),
            expected_generation: vm.generation.clone(),
            device_uid: "uid".into(),
            operation_id: "first".into(),
            controller: "a".into(),
        };
        let a = next(&p, &vm, &t, "a").unwrap();
        assert_eq!(a.generation, "9007199254740994");
        assert_eq!(next(&p, &a, &t, "a").unwrap(), a);
        t.controller = "b".into();
        assert!(next(&p, &a, &t, "b").is_err());
        t.expected_controller = "a".into();
        t.expected_generation = a.generation.clone();
        t.operation_id = "second".into();
        t.controller = "vm".into();
        assert!(next(&p, &a, &t, "vm").is_err());
        assert_eq!(next(&p, &a, &t, "a").unwrap().controller, "vm");
    }
}
