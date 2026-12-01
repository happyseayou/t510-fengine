#!/usr/bin/env python3
"""Read-only historical integrity adapter; consolidation/deletion are retired."""
import argparse,hashlib,json
from pathlib import Path
import h5py
import numpy as np

def digest(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
 return h.hexdigest()

def verify_group(src,dst):
 if set(src.keys())!=set(dst.keys()):raise ValueError('group members differ')
 if set(src.attrs)!=set(dst.attrs):raise ValueError('attributes differ')
 for k in src.attrs:
  if not np.array_equal(src.attrs[k],dst.attrs[k]):raise ValueError('attribute value differs')
 for name in src:
  a,b=src[name],dst[name]
  if isinstance(a,h5py.Group):verify_group(a,b);continue
  if not isinstance(b,h5py.Dataset) or a.shape!=b.shape or a.dtype!=b.dtype:raise ValueError('dataset shape/type differs')
  if a.shape==():
   if not np.array_equal(a[()],b[()]):raise ValueError('scalar differs')
  else:
   for i in range(a.shape[0]):
    if not np.array_equal(a[i],b[i],equal_nan=True):raise ValueError('dataset content differs')
  if set(a.attrs)!=set(b.attrs):raise ValueError('dataset attributes differ')
  for k in a.attrs:
   if not np.array_equal(a.attrs[k],b.attrs[k]):raise ValueError('dataset attribute value differs')

def verify_legacy(root):
 """Read-only verification of historical shard manifests; never rewrites data."""
 root=Path(root).resolve();result=json.loads((root/'result.json').read_text())
 if not result.get('complete') or not result.get('sealed'):raise ValueError('recording must be complete and sealed')
 manifest=[json.loads(x) for x in (root/'manifest.jsonl').read_text().splitlines()]
 if not manifest:raise ValueError('empty manifest')
 names=[x['file'] for x in manifest]
 if len(set(names))!=len(names) or any(Path(n).name!=n or not n.endswith('.h5') for n in names):raise ValueError('invalid shard paths')
 for entry in manifest:
  if digest(root/entry['file'])!=entry['sha256']:raise ValueError('source hash mismatch: '+entry['file'])
 return {'status':'PASS','scope':'legacy_file_hash_integrity','read_only':True,'files':len(manifest),'science_qualification':'not_assessed'}

def consolidate(root,remove_shards=False):
 raise ValueError('INTERFACE_RETIRED: legacy recordings are read-only; current writes xengine.node-observation.v1 directly')

if __name__=='__main__':
 p=argparse.ArgumentParser(description='Read-only legacy recording verification; consolidation is retired')
 p.add_argument('directory',type=Path);p.add_argument('--verify-only',action='store_true');p.add_argument('--remove-shards',action='store_true')
 a=p.parse_args()
 if not a.verify_only or a.remove_shards:p.error('legacy consolidation/deletion retired; use --verify-only')
 print(json.dumps(verify_legacy(a.directory)))
