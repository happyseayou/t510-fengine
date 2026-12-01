"""Current Board calibration API contract, independent of sibling source layout."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def test_independent_timing_writes_exist_in_board_openapi_and_router():
    # Public Board routes used by current independent calibration. Keep this
    # contract runnable without a mutable checkout of another component.
    paths = ['diagnostics/timing/marker', 'diagnostics/timing',
             'diagnostics/timing/qualify', 'diagnostics/timing/reuse']
    api = json.loads((ROOT/'rust/t510_board_agent/assets/openapi.json').read_text())
    router = (ROOT/'rust/t510_board_agent/src/lib.rs').read_text()
    for path in paths:
        route = '/api/v2/' + path
        assert 'post' in api['paths'][route]
        line = next(line for line in router.splitlines() if '.route("'+route+'"' in line)
        assert 'post(' in line
