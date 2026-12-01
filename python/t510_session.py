"""Core3a independent model wire and absolute-data-time oracle.

No board imports. The same encoding is used by source and receiver controllers;
no consumer can free another controller's slots or change its lifetime.
"""
from collections import deque
import struct
import zlib
from .t510_science_wire import uint, sint, FIELDS, SEGMENT_TICKS

FORMAT = "T510_MODEL_V2"
MAGIC = {"receiver": 0x464d4432, "source": 0x534d4432}
CAPACITY = 32

def encode(segment, kind, session_id, time_mapping_id, rate, configuration_crc32):
    if kind not in MAGIC or rate not in (160,320): raise ValueError("model kind or rate")
    required={"revision_id","segment_id","reference_sample0","valid_until_sample0","channels"}
    if set(segment)!=required: raise ValueError("model fields")
    ids=[uint(x) for x in (segment["revision_id"],segment["segment_id"],session_id,time_mapping_id)]
    if min(ids)==0: raise ValueError("nonzero model/session/time identities required")
    ref=uint(segment["reference_sample0"]); end=uint(segment["valid_until_sample0"])
    if end-ref!=SEGMENT_TICKS or ref%4: raise ValueError("two-second aligned sample interval required")
    if type(configuration_crc32) is not int or not 0<=configuration_crc32<1<<32: raise ValueError("CRC range")
    words=[MAGIC[kind],2]
    for n in (ids[0],ids[1],ref,end,ids[2],ids[3]): words += [n&0xffffffff,n>>32]
    words += [configuration_crc32,rate]
    rows=segment["channels"]
    if len(rows)!=8: raise ValueError("eight ordered channels required")
    for i,row in enumerate(rows):
        if set(row)!={"adc",*FIELDS} or row["adc"]!=i: raise ValueError("channel identity")
        if kind=="source" and (sint(row["delay_q48"]) or sint(row["delay_rate_q48"])): raise ValueError("tone source executes phase only")
        for name in FIELDS:
            n=uint(row[name]) if name=="phase_u64" else sint(row[name])
            if name=="delay_q48":
                last=n+sint(row["delay_rate_q48"])*(SEGMENT_TICKS-1)
                if max(abs(n),abs(last))>4095*(1<<48): raise ValueError("delay range")
            n &= (1<<64)-1;words += [n&0xffffffff,n>>32]
    payload=struct.pack("<80I",*words)
    return {"format":FORMAT,"words":words,"word_count":80,"crc32":zlib.crc32(payload)&0xffffffff}

class Queue:
    """Absolute time queue; each instance has its own capacity and terminal state."""
    def __init__(self,kind,session_id,time_mapping_id,rate,configuration_crc32):
        self.contract=(kind,session_id,time_mapping_id,rate,configuration_crc32)
        self.pending=deque();self.active=None;self.last=None;self.state="EMPTY";self.cursor=None
    def load(self,segments):
        if self.state in ("EXPIRED","TIME_INVALID","CANCELLED"): raise RuntimeError("terminal session")
        if not 1<=len(segments)<=CAPACITY-len(self.pending): raise ValueError("capacity")
        previous=self.last
        for s in segments:
            encode(s,*self.contract)
            if previous and (s["reference_sample0"]!=previous["valid_until_sample0"] or uint(s["segment_id"])<=uint(previous["segment_id"])): raise ValueError("nonconsecutive models")
            if previous and self.contract[0]=="source" and s["revision_id"]!=previous["revision_id"]: raise ValueError("source immutable")
            previous=s
        self.pending.extend(segments);self.last=previous
        if self.state=="EMPTY":self.state="LOADED"
    def commit(self):
        if self.state!="LOADED" or len(self.pending)!=CAPACITY: raise RuntimeError("initial 64 seconds required")
        self.state="ARMED"
    def tick(self,sample0,time_valid=True):
        if self.state in ("CANCELLED","EXPIRED","TIME_INVALID"): return None
        if self.state not in ("ARMED","ACTIVE"): return None
        if not time_valid or self.cursor is not None and sample0<self.cursor:
            self.state="TIME_INVALID";return None
        self.cursor=sample0
        if self.active is None and sample0<uint(self.pending[0]["reference_sample0"]):return None
        while self.pending and uint(self.pending[0]["reference_sample0"])<=sample0:self.active=self.pending.popleft()
        if self.active is None or sample0>=uint(self.active["valid_until_sample0"]):self.state="EXPIRED";return None
        self.state="ACTIVE";return self.active
    def cancel(self):self.state="CANCELLED"
