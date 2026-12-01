"""Cross-component route contract: Hub calibration must use real Board routes."""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]

def test_independent_timing_writes_exist_in_board_openapi_and_router():
    source = (ROOT.parent/'Center-HUB/crates/center-hub/src/interferometer_runtime.rs').read_text()
    flow = source.split('"timing_auto" => {', 1)[1].split('"service_start" => {', 1)[0]
    paths = re.findall(r'"(diagnostics/timing[^"{}]*)"', flow)
    assert paths == ['diagnostics/timing/marker','diagnostics/timing','diagnostics/timing',
                     'diagnostics/timing/marker','diagnostics/timing/qualify']
    api = json.loads((ROOT/'rust/t510_board_agent/assets/openapi.json').read_text())
    router = (ROOT/'rust/t510_board_agent/src/lib.rs').read_text()
    for path in paths:
        route = '/api/v2/' + path
        assert 'post' in api['paths'][route]
        line = next(line for line in router.splitlines() if '.route("'+route+'"' in line)
        assert 'post(' in line
