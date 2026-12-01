#!/usr/bin/env python3
"""Consolidate a sealed recording into one HDF5, verify, then remove its shards.
Never touches another recording; failure retains source files and partial output.
"""
import argparse,hashlib,json,os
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

def consolidate(root,remove_shards=False):
 root=Path(root).resolve();result=json.loads((root/'result.json').read_text())
 if not result.get('complete') or not result.get('sealed'):raise ValueError('recording must be complete and sealed')
 manifest=[json.loads(x) for x in (root/'manifest.jsonl').read_text().splitlines()]
 if not manifest:raise ValueError('empty manifest')
 names=[x['file'] for x in manifest]
 if len(set(names))!=len(names) or any(Path(n).name!=n or not n.endswith('.h5') for n in names):raise ValueError('invalid shard paths')
 final=root/'observation.h5';tmp=root/'observation.h5.partial'
 if final.exists() or tmp.exists():raise ValueError('output exists; inspect retained evidence before retry')
 with h5py.File(tmp,'x') as out:
  out.attrs['schema']='xengine.single-file.v1';out.attrs['complete']=False
  blocks=out.create_group('blocks');meta=out.create_group('recording')
  for p in sorted(root.iterdir()):
   if p.is_file() and p.suffix in ('.json','.jsonl','.csv'):
    # Metadata can be large: copy in bounded chunks, as bytes without truncation.
    d=meta.create_dataset(p.name,shape=(p.stat().st_size,),dtype='u1',chunks=True)
    with p.open('rb') as f:
     offset=0
     while b:=f.read(8*1024*1024):d[offset:offset+len(b)]=np.frombuffer(b,dtype='u1');offset+=len(b)
  for index,m in enumerate(manifest):
   p=root/m['file']
   if digest(p)!=m['sha256']:raise ValueError('source hash mismatch: '+p.name)
   with h5py.File(p,'r') as src:
    g=blocks.create_group(f'{index:06}')
    for k,v in src.attrs.items():g.attrs[k]=v
    for k in src:src.copy(k,g)
    verify_group(src,g)
   out.flush()
   if index%100==0:print(json.dumps({'copied':index+1,'total':len(manifest)}),flush=True)
  out.attrs['complete']=True;out.attrs['blocks']=len(manifest);out.flush()
 with tmp.open('rb') as f:os.fsync(f.fileno())
 # Re-open before publication and verify durable contents against all source arrays.
 with h5py.File(tmp,'r') as out:
  for index,m in enumerate(manifest):
   with h5py.File(root/m['file'],'r') as src:verify_group(src,out['blocks'][f'{index:06}'])
  for name in out['recording']:
   h=hashlib.sha256();d=out['recording'][name]
   for i in range(0,len(d),8*1024*1024):h.update(d[i:i+8*1024*1024].tobytes())
   if h.hexdigest()!=digest(root/name):raise ValueError('metadata mismatch')
 sha=digest(tmp);os.rename(tmp,final)
 fd=os.open(root,os.O_RDONLY);os.fsync(fd);os.close(fd)
 receipt={'status':'PASS','file':final.name,'sha256':sha,'bytes':final.stat().st_size,'blocks':len(manifest),'all_datasets_verified':True,'source_manifest_embedded':True,'shards_removed':False}
 receipt_path=root/'single-file-result.json';receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')
 with receipt_path.open('rb') as f:os.fsync(f.fileno())
 if remove_shards:
  for n in names:(root/n).unlink()
  receipt['shards_removed']=True;receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')
 return receipt
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('directory',type=Path);p.add_argument('--remove-shards',action='store_true');a=p.parse_args();print(json.dumps(consolidate(a.directory,a.remove_shards)))
