#!/usr/bin/env python3
"""Initialize the production LMK profile before first PL load on a cold board."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from python.t510_clock import T510ClockController


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    clock = T510ClockController()
    try:
        before = clock.read_status(include_registers=True)
    except Exception as exc:
        before = {'read_error': f'{type(exc).__name__}: {exc}'}
    applied = clock.configure_tcxo_10mhz_160m_request()
    after = clock.read_status(include_registers=True)
    from python.t510_hw import _clock_preserving_preflight, _production_clock_selection
    selection = _production_clock_selection({'clock_reference': 'onboard_tcxo'})
    preserved = _clock_preserving_preflight(selection)
    result = dict(status='PASS' if applied.get('configured') else 'FAIL', before=before, applied=applied, after=after,
                  preserving_preflight=preserved)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True)+'\n')
    if not applied.get('configured'):
        raise RuntimeError('TCXO LMK profile did not lock')

if __name__ == '__main__':
    main()
