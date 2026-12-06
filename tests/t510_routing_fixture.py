"""Register and journal fixtures for offline Board Agent routing tests."""

from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from python import t510_hw as hw, t510_routing as routing


class RoutingCore:
    def __init__(self):
        self.live = dict(core_version=routing.independent.CORE, board_id=1, streaming=0,
                         armed=0, rfdc_active_mask=0xffff)
        self.sync = {}
        self.queue = dict(armed=False, active=False, publishing=False, staged=0, cancelled=False,
                          session_id='9', time_mapping_id='8')
        self.context = dict(valid=True, busy=False, errors=0, receive_session_id='9', time_mapping_id='8')
        self.source = dict(supported=True, **{key: '42' for key in routing.SOURCE_KEYS}, raw_sample0='100')
        self.network = dict(ip='192.168.100.117', mac='02:00:00:00:00:01', src_port=4100)
        self.endpoints = [
            dict(id=i, enable=False, ip='192.168.100.162', mac='02:00:00:00:00:02',
                 src_port=4100, dst_port=5000 + i)
            for i in range(24)
        ]
        self.ctrl = SimpleNamespace(read=lambda address: 0)
        self.regs = SimpleNamespace(CONTROL=4)
        self.writes = []
        self.fail = False
        self.change_epoch = False
        self.set_profile(320, 'spec_only')

    def set_profile(self, rate, mode):
        time = mode in ('time_only', 'time_spec')
        spec = mode in ('spec_only', 'time_spec')
        self.live.update(science_sample_rate_mode={160: 1, 320: 2}[rate],
                         science_output_mode={'time_only': 1, 'spec_only': 2, 'time_spec': 3}[mode],
                         science_time_multiflow_control=1 | (8 << 16))
        for row in self.endpoints:
            row['enable'] = time if row['id'] < 8 else spec
        self.routes = [
            dict(id=i, enable=int(spec), endpoint_id=8 + i, chan0=256 * i, chan_count=256, hit_count=0)
            for i in range(16)
        ]
        self.time_routes = [
            dict(id=i, enable=int(time and i == 0), endpoint_id=0,
                 input_mask=0xff if time and i == 0 else 0, hit_count=0)
            for i in range(8)
        ]

    def read_status(self):
        return deepcopy(self.live)

    def read_scheduled_sync_status(self):
        return deepcopy(self.sync)

    def read_tx_source_identity(self):
        return deepcopy(self.network)

    def read_tx_endpoints(self, ids):
        return [deepcopy(self.endpoints[i]) for i in ids]

    def read_spec_route_table(self, count):
        return deepcopy(self.routes[:count])

    def read_time_route_table(self, count):
        return deepcopy(self.time_routes[:count])

    def configure_tx_endpoints(self, rows):
        for row in rows:
            self.writes.append(deepcopy(row))
            self.endpoints[row['id']] = deepcopy(row)
            if self.fail:
                raise OSError('lost MMIO after first endpoint write')
        # Scheduled source time progresses while its stable identity is preserved.
        self.source['raw_sample0'] = '200'
        if self.change_epoch:
            self.source['source_epoch'] = '43'


@contextmanager
def routing_hardware(core, state_directory):
    with (
        patch.object(routing.independent, 'status', lambda c, kind: deepcopy(c.queue)),
        patch.object(routing.independent, 'time_context', lambda c: deepcopy(c.context)),
        patch.object(routing.science, 'source_status', lambda c: deepcopy(c.source)),
        patch.object(hw, '_controller', lambda request: SimpleNamespace(require_core=lambda: core)),
        patch.object(hw, 'CORRECTION_STATE_PATH', state_directory / 'correction.json'),
        patch.object(hw, 'HARDWARE_LOCK_PATH', state_directory / 'hardware.lock'),
    ):
        yield


if __name__ == '__main__':
    # The Rust HTTP tests install this script as their helper in a temp directory.
    board = RoutingCore()
    board.set_profile(160, 'time_spec')
    with routing_hardware(board, Path(__file__).resolve().parent):
        raise SystemExit(hw.main())
