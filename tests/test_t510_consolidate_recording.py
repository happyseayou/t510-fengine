import json
import h5py
import numpy as np
import pytest
from scripts.t510_consolidate_recording import consolidate,digest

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

def test_consolidation_preserves_exact_data_and_removes_only_verified_shards(tmp_path):
 entries=recording(tmp_path);r=consolidate(tmp_path,True)
 assert r['status']=='PASS' and r['shards_removed']
 assert all(not (tmp_path/e['file']).exists() for e in entries)
 with h5py.File(tmp_path/'observation.h5') as f:
  assert f['blocks/000001/native/sample0'][0]==2**60+1
  assert f['blocks/000001/native/sum_i64'][0,1]==2**50+1
  assert bytes(f['recording/manifest.jsonl'][:]).decode()==(tmp_path/'manifest.jsonl').read_text()

def test_hash_failure_retains_sources(tmp_path):
 entries=recording(tmp_path)
 with (tmp_path/entries[0]['file']).open('ab') as f:f.write(b'corrupt')
 with pytest.raises(ValueError,match='hash mismatch'):consolidate(tmp_path,True)
 assert all((tmp_path/e['file']).exists() for e in entries)
 assert not (tmp_path/'observation.h5').exists()
