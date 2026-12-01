import contextlib
import io
import json
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import t510_host_validate as gate


def snapshot(dropped=1231):
    return {'net':{**dict.fromkeys(gate.NET_ERROR_COUNTERS,0),'rx_dropped':dropped},
            'ethtool':{'rx_discards_phy':dropped,'rx_crc_errors_phy':0,'rx_out_of_buffer':0}}


class NicSnapshotTests(unittest.TestCase):
    def test_cached_netdev_baseline_is_refreshed_without_clearing_counters(self):
        cached=285;hardware=1231;calls=[]
        def net(_):
            calls.append('net');return {**dict.fromkeys(gate.NET_ERROR_COUNTERS,0),'rx_dropped':cached}
        def eth(_):
            nonlocal cached
            calls.append('ethtool');cached=hardware
            return {'rx_discards_phy':hardware,'rx_crc_errors_phy':0,'rx_out_of_buffer':0}
        with patch.object(gate,'_net',side_effect=net),patch.object(gate,'_ethtool',side_effect=eth):
            before=gate._nic_snapshot('fixture');after=gate._nic_snapshot('fixture')
        self.assertEqual(calls,['net','ethtool','net']*2)
        self.assertEqual(before['net_before_refresh']['rx_dropped'],285)
        self.assertEqual(before['net']['rx_dropped'],1231)
        self.assertEqual(after['net']['rx_dropped']-before['net_before_refresh']['rx_dropped'],946)
        self.assertEqual(gate._nic_errors(before,after)[0],[])

    def test_one_real_drop_is_still_a_hard_failure(self):
        errors,_,net,eth=gate._nic_errors(snapshot(),snapshot(1232))
        self.assertIn('NIC_RX_DROPPED',errors)
        self.assertIn('NIC_PHYSICAL_DISCARD',errors)
        self.assertEqual(net['rx_dropped'],1);self.assertEqual(eth['rx_discards_phy'],1)

    def test_software_drop_without_physical_increment_also_fails(self):
        after=snapshot();after['net']['rx_dropped']+=1
        self.assertIn('NIC_RX_DROPPED',gate._nic_errors(snapshot(),after)[0])

    def test_resets_and_missing_evidence_cannot_pass(self):
        self.assertIn('NIC_COUNTER_RESET',gate._nic_errors(snapshot(),snapshot(0))[0])
        after=snapshot();del after['ethtool']['rx_crc_errors_phy']
        self.assertIn('NIC_COUNTER_SET_CHANGED',gate._nic_errors(snapshot(),after)[0])
        with patch.object(gate,'_net',return_value=snapshot()['net']),patch.object(gate,'_ethtool',return_value={}):
            with self.assertRaisesRegex(RuntimeError,'incomplete'):
                gate._nic_snapshot('fixture')

    def test_nic_interval_encloses_application_measurement(self):
        calls=[];count=0
        def nic(_):calls.append('nic');return snapshot()
        def fetch(_):
            nonlocal count
            calls.append('application');count+=1
            packets=0 if count==1 else 37_500_000
            return {'stats':{'active_time_flow_count':8,'active_spec_flow_count':0,
                'active_flow_count':8,'flow_count':24,'worker_count':16,'active_worker_count':8,
                'time_packets':packets,'time_bytes':packets*8320,'display_update_hz':10,
                'per_flow':[{'flow_id':flow,'time_packets':packets//8} for flow in range(24)]}}
        # Inactive fixture flows carry no traffic.
        original=fetch
        def fetch_active(url):
            value=original(url)
            for row in value['stats']['per_flow'][8:]:row['time_packets']=0
            return value
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/'gate.json'
            with patch.object(sys,'argv',
                    ['gate','--sample-rate-msps','160','--mode','time_only','--skip-config','--output',str(output)]), \
                 patch.object(gate,'_nic_snapshot',side_effect=nic), \
                 patch.object(gate,'_fetch',side_effect=fetch_active), \
                 patch.object(gate.time,'sleep'),contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(gate.main(),0)
            self.assertEqual(calls,['nic','application','application','nic'])
            self.assertIn('nic_before',json.loads(output.read_text()))


if __name__=='__main__':unittest.main()
