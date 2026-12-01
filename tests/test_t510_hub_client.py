import io
import json
import unittest
from unittest.mock import Mock
from scripts import t510_hub_client as queue

class HubTransportTests(unittest.TestCase):

    def test_uncertain_write_result_is_not_retried(self):
        client = object.__new__(queue.HubClient)
        client.cfg = {'hub_url': 'http://unused.invalid'}
        client.csrf = 'test-only'
        client.event = Mock()
        client.opener = Mock()
        client.opener.open.side_effect = TimeoutError('unknown result')
        with self.assertRaises(TimeoutError):
            client.call('/actions/maintenance_begin', {'operation_id': 'one'})
        self.assertEqual(client.opener.open.call_count, 1)
        self.assertEqual(client.event.call_count, 1)
        self.assertEqual(client.event.call_args.args[0]['state'], 'submitted')

    def test_http_rejection_is_recorded_without_repeating_the_write(self):
        client = object.__new__(queue.HubClient)
        client.cfg = {'hub_url': 'http://unused.invalid'}
        client.csrf = 'test-only'
        client.event = Mock()
        client.opener = Mock()
        error = {'code': 'SCHEMA_VALIDATION_FAILED', 'message': 'rejected before execution'}
        client.opener.open.side_effect = queue.urllib.error.HTTPError('http://unused.invalid', 400, 'rejected', None, io.BytesIO(json.dumps(error).encode()))
        with self.assertRaises(queue.urllib.error.HTTPError):
            client.call('/actions/maintenance_begin', {'operation_id': 'one'})
        self.assertEqual(client.opener.open.call_count, 1)
        self.assertEqual(client.event.call_args.args[0]['state'], 'rejected')
        self.assertEqual(client.event.call_args.args[0]['result'], error)

def test_connection_retry_tolerates_ssh_transport_but_not_bad_credentials():
    import io, subprocess, urllib.error, pytest
    from scripts.t510_hub_client import connection_retry
    now = [0.0]
    calls = []

    def read():
        calls.append(1)
        if len(calls) < 3:
            raise subprocess.CalledProcessError(255, ['ssh', 'read-only'])
        return 'connected'
    assert connection_retry(read, clock=lambda: now[0], sleep=lambda n: now.__setitem__(0, now[0] + n)) == 'connected'
    assert len(calls) == 3

    def denied():
        raise urllib.error.HTTPError('auth', 401, 'Unauthorized', {}, io.BytesIO())
    with pytest.raises(urllib.error.HTTPError):
        connection_retry(denied, sleep=lambda _: pytest.fail('must not retry credentials'))
