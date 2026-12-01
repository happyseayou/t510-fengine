"""Integer sample/TAI mappings and conservative PPS UTC-second pairing.

A board-local bracket encloses a PL capture event. Network timing supplies only
an integer-second label; it never supplies the fractional sample timestamp.
"""
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING
from fractions import Fraction

RAW_HZ=320_000_000
NS=1_000_000_000

@dataclass(frozen=True)
class TimeMapping:
    mapping_id: str
    boot_id: str
    sample0: int
    tai_ns: int
    kind: str
    uncertainty_ns: int
    def __post_init__(self):
        if self.kind not in ('relative','simulated','tai') or not self.mapping_id or not self.boot_id:
            raise ValueError('time identity')
        if not 0<=self.sample0<1<<64 or self.tai_ns<0 or self.uncertainty_ns<0:
            raise ValueError('time range')
        if self.kind=='tai' and self.uncertainty_ns>1_000_000:raise ValueError('UTC mapping uncertainty exceeds 1 ms')
    def at(self,sample0):
        if type(sample0) is not int or not 0<=sample0<1<<64:raise ValueError('sample0 range')
        return Fraction(self.tai_ns)+Fraction((sample0-self.sample0)*NS,RAW_HZ)

def pair_utc_second(before_ns,after_ns,clock_uncertainty_ns,*,synchronized,leap_normal):
    if not synchronized or not leap_normal:raise ValueError('network time not qualified')
    if after_ns<before_ns or clock_uncertainty_ns<0:raise ValueError('time step or invalid uncertainty')
    lo=before_ns-clock_uncertainty_ns;hi=after_ns+clock_uncertainty_ns
    if hi-lo>=250_000_000:raise ValueError('UTC-second bracket uncertainty must be below 250 ms')
    first=-(-lo//NS);last=hi//NS
    if first!=last:raise ValueError('PPS second ambiguous or missing')
    return first

def qualify_pps(captures):
    """Eight consecutive captures, monotonically numbered, one UTC second apart.

    Each capture also includes bracketing wall and monotonic clocks. The
    bracket must enclose the hardware PPS edge, not the HTTP receipt.
    """
    if len(captures)<8:raise ValueError('eight independent PPS captures required')
    labels=[];previous=None
    for row in captures:
        span=row['after_ns']-row['before_ns']
        mono=row['monotonic_after_ns']-row['monotonic_before_ns']
        if abs(span-mono)>1_000_000:raise ValueError('wall-clock discontinuity')
        second=pair_utc_second(row['before_ns'],row['after_ns'],row['clock_uncertainty_ns'],synchronized=row['synchronized'],leap_normal=row['leap_normal'])
        if previous is not None:
            if row['pps_sequence']!=previous['pps_sequence']+1 or second!=labels[-1]+1:raise ValueError('PPS sequence/UTC mismatch')
            if abs((row['sample0']-previous['sample0'])-RAW_HZ)>4:raise ValueError('PPS sample frequency mismatch')
        labels.append(second);previous=row
    return labels
