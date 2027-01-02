"""Supervised, serialized helper transport. Hardware and journal remain authoritative."""
from __future__ import annotations
import contextlib
import io
import json
import sys
from . import t510_hw as hw

PROTOCOL = 'T510_SCIENCE_WORKER_V1'
LIMIT = 8 * 1024 * 1024
# START/STOP only gate the receive stream. They retain driver handles and still
# pass through the legacy owner fence and durable operation journal in main().
COMMANDS = hw._SCIENCE_READS | hw._SCIENCE_WRITES | {
    'controller-idle', 'adc-idle', 'adc-capture', 'gain-apply', 'dsa-apply', 'sync-prepare', 'sync-arm', 'sync-abort',
    'start', 'stop', 'stop-control', 'routing-configure', hw._FLOW_ROUTING_CONFIGURE, *hw._RF_WORKPOINT_WRITES,
}

def serve(source=None, sink=None):
    source = sys.stdin if source is None else source
    sink = sys.stdout if sink is None else sink
    hw._CONTROLLER_CACHE_ENABLED = True
    try:
        while True:
            line = source.readline(LIMIT + 1)
            if not line:
                return 0
            if len(line) > LIMIT or not line.endswith('\n'):
                return 2  # Broken framing is never replayed.
            sequence = None
            try:
                message = json.loads(line)
                sequence = message['sequence']
                if message.get('protocol') != PROTOCOL or not isinstance(sequence, str):
                    raise ValueError('invalid worker envelope')
                command = message['command']
                if command not in COMMANDS:
                    raise ValueError('command requires one-shot exclusive configuration')
                request = message['envelope']
                if not isinstance(request, dict):
                    raise ValueError('helper envelope must be an object')
                stdout, stderr = io.StringIO(), io.StringIO()
                previous = hw._read_request
                try:
                    hw._read_request = lambda: request
                    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                        code = hw.main([command])
                finally:
                    hw._read_request = previous
                payload = json.loads(stdout.getvalue())
                response = dict(protocol=PROTOCOL, sequence=sequence, exit_code=code,
                                payload=payload, stderr=stderr.getvalue()[-65536:])
            except Exception as exc:
                response = dict(protocol=PROTOCOL, sequence=sequence, exit_code=2,
                                payload={'ok': False, 'error': {'code': 'SCIENCE_WORKER_PROTOCOL', 'message': str(exc)}}, stderr='')
            sink.write(json.dumps(response, separators=(',', ':')) + '\n')
            sink.flush()
    finally:
        hw._CONTROLLER_CACHE_ENABLED = False
        hw._CACHED_CONTROLLER = None
