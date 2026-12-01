import json
import h5py
import numpy as np
import pytest
from scripts.t510_consolidate_recording import consolidate,digest,verify_legacy

def recording(tmp_path):
 (tmp_path/'result.json').write_text(json.dumps({'complete':True,'sealed':True}))
 entries=[]
 for i in range(2):
  p=tmp_path/f'products-{i:06}.h5'
  with h5py.File(p,'w') as f:
   g=f.create_group('native');g.create_dataset('sum_i64',data=np.array([[-2**50,2**50+i]],dtype=np.int64));g.create_dataset('sample0',data=np.array([2**60+i],dtype=np.uint64))
  entries.append({'file':p.name,'sha256':digest(p)})
 (tmp_path/'manifest.jsonl').write_text('\n'.join(map(json.dumps,entries)))
 return entries

def test_old_consolidation_and_deletion_are_rejected_without_changing_files(tmp_path):
 entries=recording(tmp_path);before={p.name:digest(p) for p in tmp_path.iterdir()}
 for remove in (False,True):
  with pytest.raises(ValueError,match='INTERFACE_RETIRED'):consolidate(tmp_path,remove)
 assert verify_legacy(tmp_path)['read_only'] is True
 assert {p.name:digest(p) for p in tmp_path.iterdir()}==before

def test_read_only_hash_failure_retains_sources(tmp_path):
 entries=recording(tmp_path)
 with (tmp_path/entries[0]['file']).open('ab') as f:f.write(b'corrupt')
 with pytest.raises(ValueError,match='hash mismatch'):verify_legacy(tmp_path)
 assert all((tmp_path/e['file']).exists() for e in entries)
 assert not (tmp_path/'observation.h5').exists()
