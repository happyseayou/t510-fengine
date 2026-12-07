"""Independent physical AXIS capture regressions for slow-model timing."""
from copy import deepcopy
from pathlib import Path
import json
import unittest
import numpy as np

from python.t510_time_mapping import qualify, estimate, MAPPING_FORMAT, CORRELATION_BASIS

FIXTURE=Path(__file__).parent/'data/time-mapping'

class AxisTimeMappingTests(unittest.TestCase):
    def test_digitally_translated_fixture_supports_distinct_adc_dac_centers(self):
        captures,metadata=self.captures()
        for capture in captures:
            for mixer in capture['chain_identity']['mixer_frequencies']['mixers']:
                if mixer['kind']=='adc':mixer['frequency_mhz']=-300.
            for row in capture['channels']:
                y=np.asarray(row['adc_iq']);z=(y[:,0]+1j*y[:,1])*np.exp(-2j*np.pi*100e6*np.arange(len(y))/320e6)
                row['adc_iq']=np.column_stack((z.real,z.imag)).tolist()
        with self.assertRaisesRegex(ValueError,'weak or ambiguous'):
            estimate(captures[0]['channels'][0])
        result=qualify(captures,captures[0]['chain_identity'])
        self.assertAlmostEqual(result['frequency_shift_hz'],-100e6,places=3)
        self.assertEqual(result['source_to_adc_ticks'],metadata['expected_source_to_adc_ticks'])
        self.assertFalse(result['visibility_baseline_transferred'])

    def captures(self):
        metadata=json.loads((FIXTURE/'axis-captures.json').read_text())
        captures=metadata['captures']
        with np.load(FIXTURE/'axis-captures.npz',allow_pickle=False) as arrays:
            for i,capture in enumerate(captures):
                for j,row in enumerate(capture['channels']):
                    for k in ('dac_iq','adc_iq'):row[k]=arrays[f'{i}_{j}_{k}'].tolist()
        return captures,metadata

    def test_two_real_independent_raw_axis_captures_pass_unchanged_limits(self):
        captures,metadata=self.captures()
        result=qualify(captures,captures[0]['chain_identity'])
        self.assertEqual(result['format'],MAPPING_FORMAT)
        self.assertEqual(result['correlation_basis'],CORRELATION_BASIS)
        self.assertEqual(result['source_to_adc_ticks'],metadata['expected_source_to_adc_ticks'])
        a,b=[e[0] for e in result['estimates']]
        for e in (a,b):
            self.assertGreaterEqual(e['normalized_peak'],.98)
            self.assertGreaterEqual(e['ambiguity_ratio'],2)
            self.assertEqual(e['integer_lag'],143)
        self.assertLessEqual(abs(a['raw_offset_ticks']-b['raw_offset_ticks']),.25)
        self.assertLessEqual(result['uncertainty_ticks'],4)

    def test_one_sided_legacy_iq_transform_reproduces_the_real_failure(self):
        captures,_=self.captures()
        for c in captures:
            row=c['channels'][0];d=np.asarray(row['dac_iq']);modified=deepcopy(row)
            x=d[1:,0]-1j*d[:-1,1]
            modified['dac_iq']=np.column_stack((x.real,x.imag)).tolist()
            modified['adc_iq']=modified['adc_iq'][:len(x)]
            with self.assertRaisesRegex(ValueError,'weak or ambiguous'):estimate(modified,iq_mode=0)

    def test_mode2_metadata_does_not_change_the_already_captured_sample_basis(self):
        captures,_=self.captures();row=captures[0]['channels'][0]
        self.assertEqual(estimate(row,iq_mode=0),estimate(row,iq_mode=2))
        with self.assertRaisesRegex(ValueError,'unqualified'):estimate(row,iq_mode=1)

    def test_captured_pure_tone_and_shuffled_samples_remain_invalid(self):
        captures,_=self.captures();n=np.arange(4096);z=1000*np.exp(2j*np.pi*n/16)
        for c in captures:
            c['channels'][0]['dac_iq']=np.column_stack((z.real,z.imag)).tolist()
            c['channels'][0]['adc_iq']=np.column_stack((z.real,z.imag)).tolist()
        with self.assertRaisesRegex(ValueError,'weak or ambiguous'):qualify(captures,captures[0]['chain_identity'])
        captures,_=self.captures();rng=np.random.default_rng(39)
        for c in captures:
            row=c['channels'][0];row['adc_iq']=np.asarray(row['adc_iq'])[rng.permutation(4096)].tolist()
        with self.assertRaisesRegex(ValueError,'weak or ambiguous'):qualify(captures,captures[0]['chain_identity'])

if __name__=='__main__':unittest.main()
