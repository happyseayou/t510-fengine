#!/usr/bin/env python3
"""Compare complete PFB real-XFFT output against the installed AMD bit-accurate model."""
import argparse
import ctypes as C
import hashlib
import json
from pathlib import Path
import re

GENERICS=dict(C_NFFT_MAX=12,C_ARCH=3,C_HAS_NFFT=0,C_USE_FLT_PT=0,C_INPUT_WIDTH=16,
              C_TWIDDLE_WIDTH=16,C_HAS_SCALING=1,C_HAS_BFP=0,C_HAS_ROUNDING=1)
class Generics(C.Structure):
    _fields_=[(name,C.c_int) for name in GENERICS]
class Inputs(C.Structure):
    _fields_=[('nfft',C.c_int),('xn_re',C.POINTER(C.c_double)),('xn_re_size',C.c_int),
              ('xn_im',C.POINTER(C.c_double)),('xn_im_size',C.c_int),('scaling_sch',C.POINTER(C.c_int)),
              ('scaling_sch_size',C.c_int),('direction',C.c_int)]
class Outputs(C.Structure):
    _fields_=[('xk_re',C.POINTER(C.c_double)),('xk_re_size',C.c_int),('xk_im',C.POINTER(C.c_double)),
              ('xk_im_size',C.c_int),('blk_exp',C.c_int),('overflow',C.c_int)]

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def verify(prefix,vendor,ip,correction_case=0):
    report=Path(str(prefix)+'-verified.json');report.unlink(missing_ok=True)
    text=ip.read_text()
    for key,value in GENERICS.items():
        if re.findall(r'\b'+key+r'\s*=>\s*(\d+)\b',text,re.I)!=[str(value)]:
            raise ValueError('production XFFT parameter mismatch: '+key)
    input_path=Path(str(prefix)+'-input.txt');output_path=Path(str(prefix)+'-output.txt')
    def words(path):
        lines=path.read_text().splitlines()
        if len(lines)!=8192 or any(not re.fullmatch('[0-9a-fA-F]{64}',line) for line in lines):
            raise ValueError('need exactly two complete eight-lane frames: '+str(path))
        return [int(line,16) for line in lines]
    ins,outs=words(input_path),words(output_path)
    C.CDLL(str(vendor/'libgmp.so.11'),mode=C.RTLD_GLOBAL)
    lib=C.CDLL(str(vendor/'libIp_xfft_v9_1_bitacc_cmodel.so'))
    create=lib.xilinx_ip_xfft_v9_1_create_state;create.argtypes=[Generics];create.restype=C.c_void_p
    simulate=lib.xilinx_ip_xfft_v9_1_bitacc_simulate;simulate.argtypes=[C.c_void_p,Inputs,C.POINTER(Outputs)];simulate.restype=C.c_int
    destroy=lib.xilinx_ip_xfft_v9_1_destroy_state;destroy.argtypes=[C.c_void_p]
    arrays=C.c_double*4096
    reals,imags,ore,oim=arrays(),arrays(),arrays(),arrays()
    schedule=(C.c_int*6)(2,1,1,1,1,1)
    for lane in range(8):
        state=create(Generics(*GENERICS.values()))
        if not state:raise RuntimeError('AMD model initialization failed')
        try:
            for frame in range(2):
                for k in range(4096):
                    v=ins[frame*4096+k]>>(lane*32)
                    i,q=v&65535,(v>>16)&65535
                    reals[k]=(i if i<32768 else i-65536)/32768
                    imags[k]=(q if q<32768 else q-65536)/32768
                inp=Inputs(12,reals,4096,imags,4096,schedule,6,1)
                out=Outputs(ore,4096,oim,4096,0,0)
                if simulate(state,inp,C.byref(out)) or out.overflow:
                    raise RuntimeError('AMD model error or overflow')
                for k in range(4096):
                    i,q=ore[k]*32768,oim[k]*32768
                    if i!=int(i) or q!=int(q):raise RuntimeError('non-IQ16 model output')
                    if correction_case and frame == 1:
                        # Exact +90 degree multiplication still saturates the
                        # unrepresentable negation of IQ16 -32768.
                        i,q=max(-32768,min(32767,-q)),i
                    expected=(int(i)&65535)|((int(q)&65535)<<16)
                    actual=(outs[frame*4096+k]>>(lane*32))&0xffffffff
                    if actual!=expected:raise RuntimeError(f'XFFT mismatch frame={frame} lane={lane} bin={k}: {actual:x}!={expected:x}')
        finally:destroy(state)
    result=dict(status='PASS',frames=2,lanes=8,complex_cells=65536,mismatches=0,
                generics=GENERICS,schedule=list(schedule),correction_case=correction_case,sha256={str(p):sha(p) for p in
                [input_path,output_path,ip,vendor/'libgmp.so.11',vendor/'libIp_xfft_v9_1_bitacc_cmodel.so']})
    report.write_text(json.dumps(result,indent=2)+'\n');return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--prefix',type=Path,required=True)
    p.add_argument('--vendor',type=Path,required=True);p.add_argument('--ip',type=Path,required=True)
    p.add_argument('--correction-case',type=int,choices=(0,1),default=0)
    a=p.parse_args();print(json.dumps(verify(a.prefix.resolve(),a.vendor.resolve(),a.ip.resolve(),a.correction_case)))
