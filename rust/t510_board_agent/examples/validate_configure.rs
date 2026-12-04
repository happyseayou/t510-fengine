//! Offline admission check. Never opens a device or sends an HTTP request.
use std::{env, fs};
use t510_board_agent::model::ConfigureRequest;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let path = env::args().nth(1).ok_or("configuration JSON path required")?;
    let raw = fs::read(path)?;
    let result = serde_json::from_slice::<ConfigureRequest>(&raw)
        .map_err(|e| e.to_string())
        .and_then(|r| r.validate());
    println!("{}", serde_json::json!({
        "schema": "t510.configure-admission-check.v1",
        "hardware_access": false,
        "accepted": result.is_ok(),
        "rejection": result.err(),
        "scope": "offline schema validation; not a hardware operation receipt"
    }));
    Ok(())
}
