# Science DAC source register and timing contract

Implementation contract for `science_source_controller.sv` and `science_dac_source.sv`.
This document does not claim synthesis, timing closure or hardware qualification.

## E700 control page

All offsets below are byte offsets from `0xE700`; writes require all four byte strobes.
The source has a held-bank request/ack handshake across control and DAC clocks. Writes
while busy are rejected and counted. Wait for command ACK, then issue command 4 and
wait again to read the resulting state. The first ACK contains a coherent **pre-command**
snapshot; command 4 obtains post-command state. No read of a multiword live counter
is treated as an atomic snapshot.

| Offset | Access | Meaning |
|---|---|---|
| 00 | RO | Format `0x53524331` (`SRC1`) |
| 04 | RW | Command on write; bit0 busy / bit1 acknowledgement toggle on read |
| 08 | RO snapshot | bits: 0 selected/enabled, 1 armed, 2 active, 3 expired, 4 time invalid, 5 qualified mapping, 6 valid output, 7 history short, 8 producer fault |
| 0c | RO snapshot | Control errors plus source-domain errors |
| 10 | RW shadow | bit0 enable, bit1 broadband, bits3:2 IQ mode, bit4 software-qualified mapping; other bits rejected |
| 14 | RW shadow | Complex RMS in DAC ADU, 1..8192; default 512 |
| 18/1c | RW shadow | Source epoch uint64, nonzero |
| 20/24 | RW shadow | Future ADC origin uint64 |
| 28/2c | RW shadow | Signed source-to-ADC tick offset int64 |
| 30/34 | RW shadow | Qualified mapping ID uint64, nonzero for a scientific run |
| 38 | RW shadow | Declared mapping uncertainty in raw ticks |
| 3c | RO | Fixed source baseband centre 20,000,000 Hz |
| 40/44 | RO | PRBS I seed `0x4a639d2e19b75c31` |
| 48/4c | RO | PRBS Q seed `0x719e05bda2463c57` |
| 50/54 | RO snapshot | Source clock raw counter, increment 4 per 80-MHz clock |
| 58/5c | RO snapshot | Active segment ID |
| 60/64 | RO snapshot | Active plan tag |
| 68/6c | RO snapshot | Invalid source sample count; includes source startup/history/expiry, not packets |
| 70/74 | RO snapshot | Sink-refused valid sample count; source clock never stalls |
| 78 | RO | Output pipeline latency 40 raw ticks (10 clock periods) |
| 7c | RO | Coefficient-format identifier `0x53524301`; complete file hashes in coefficient manifest |
| 80..9c | RO snapshot | Eight uint32 saturated-component counters (I and Q each count) |
| a0 | RO snapshot | bit0 data valid, bit1 history short, bit2 producer fault |
| a4/a8 | RO snapshot | Output scheduling sample0 tag |
| ac/b0 | RO snapshot | Actual scheduled DAC origin |
| b4/b8 | RO snapshot | Actual source epoch |
| bc/c0 | RO snapshot | Actual target ADC origin |
| c4/c8 | RO snapshot | Actual signed source-to-ADC offset |
| cc/d0 | RO snapshot | Actual mapping ID |
| d4 | RO snapshot | Actual mapping uncertainty |
| d8 | RO snapshot | Actual config: bit0 enabled, bit1 wide, bits3:2 IQ mode, bits19:4 RMS |
| dc/e0 | RO snapshot | Actual source model ID |
| e4/e8 | RO snapshot | Invalid ADC interval start (inclusive) |
| ec/f0 | RO snapshot | Invalid ADC interval end (exclusive) |
| f4 | RO snapshot | bit0 sticky saturation detected |

Commands are individual values, not bitmasks:

1. **Configure/warm**: apply source mode, IQ mode, RMS and epoch. Allowed only when
   not armed/active; every subsequent configure requires a new epoch, including after disable. Starts
   zero-geometry warmup with no scientific qualification. Mapping becomes invalid.
2. **Disable**: explicit operator deselection, not automatic fault recovery. The legacy
   DAC path then becomes selected; caller must manage its existing enable mask.
4. **Snapshot**: atomically copy source-domain state into the host read bank.
8. **Set future start**: keep source, epoch, RMS, PRBS and carrier running. Requires a
   previously qualified mapping. Sets `DAC_origin = target_ADC_origin - offset`;
   requires an exact four-sample DAC boundary and at least 320,000,000 ticks lead.
16. **Qualify mapping**: keep source running, apply offset, nonzero mapping ID and
   uncertainty. Requires shadow bit4, uncertainty ≤4 raw ticks and offset divisible
   by four; an armed, active, expired or faulted source rejects this command.
   Clears previous target/origin, so command 8
   is required afterwards. Hardware stores the asserted qualification; the Agent
   must verify and archive its actual capture evidence and error budget.

The shared model queue ARM subsequently arms the future start. An invalid mapping,
late start, missing model, bad epoch or missed segment boundary faults/expires the
scientific run. Expiry keeps the science source selected and mutes it; it does not
fall back to legacy DDS output. Queue reset does not reset the PRBS/carrier epoch.
Recovery after producer timing fault requires an explicit new source epoch.

## Waveform, model and IQ conventions

At 320 MS/s the source produces four samples per clock and eight independent
output lanes. Output packing is channel-major: `channel*128 + sample*32`, with
I in low16 and Q in high16. ADC adapter packing is different (sample-major).

The queue reader uses `SOURCE_BANK=1`. Delay is source **advance**, signed Q16.48
in 320-MHz samples; its rate has the same units per raw tick. Centre phase is Q0.64
turns, with a signed phase increment per raw tick. On load, `reference_sample0`
must equal the source scheduling tick; late loads are not silently extrapolated.
The source advances delay/phase each clock by four rate increments and evaluates
carrier/slow phase separately for all four subsamples. Model changes do not reset
source epoch, PRBS or carrier.

Carrier is fixed at +20 MHz. The supplied phase is RF-centre phase only; the
source adds the +20-MHz advance term. Maximum delay is ±4095 samples. Four samples
share a 12-bit fractional interpolation coefficient index, limiting additional
envelope delay error to `3*abs(delay_rate)` samples. Accepted delay rate magnitude
is at most `2^34` Q48 codes = 1/16384 sample per raw tick; larger rates fault.
This term contributes at most 0.00824° at 40 MHz. The combined deterministic
budget is 0.03899° including interpolation, fractional-index truncation, phase
LUT rounding and coefficient quantisation (limit 0.05°). This checks all
4096 fractional phases and all 160/320 FFT bins across the full shifted
−20..60 MHz band. DAC integer rounding is separately measured as quantisation
noise with a long deterministic eight-tone sequence; near-zero instantaneous
sample angles do not establish a phase-accuracy bound.

Broadband is a common deterministic complex PRBS63-derived process, with separate
nonzero I/Q seeds, a symmetric 256-tap Kaiser FIR and a +20-MHz shift. Its nominal
two-sided width is 80 MHz (−6 dB edges at ±40 MHz before shift); qualified passband
is ±36 MHz and stopband starts at ±44 MHz. PRBS63 uses x^63+x^62+1. These are
deterministic seeded sequences, not a claim of cryptographic independence.
RMS means `sqrt(mean(I^2+Q^2))`; default 512, with I/Q each approximately 362.

The coarse ring is 16384 samples per lane with a common wait of 4100 samples.
Fractional advance uses 16 taps and 4096 coefficient phases. Its fixed reference
delay is seven samples. A coarse-address change or an integer boundary within a
four-sample beat invalidates the affected interpolation history explicitly.
Stable intervals resume after the complete sixteen-sample history is rebuilt.

For FPGA storage, `science_source_fraction_wide.mem` packs each phase's sixteen
unchanged signed 18-bit values into one 288-bit word (tap k at bits 18*k +: 18).
Four dual-read block ROMs serve eight independent channel indices in one clock.
The legacy scalar table remains the numerical oracle; both ports are checked
against every legacy coefficient. This transposition adds no stream latency.

IQ mode0 emits analytic I/Q. Mode2 emits I[n], −Q[n+1]; mode3 emits I[n], −Q[n−1].
These retain the accepted RFDC polarity/skew correction, applied to the **whole
broadband envelope**, not just the carrier. Mode1 is rejected. Full multiply/add,
symmetric rounding and signed saturation are used; saturation is never silent.

## Timing and validity

`m_sample0` is the model scheduling-capture tag, and the corresponding output
appears ten clocks (40 raw ticks) later. It is not by itself the ADC physical
sample time. The fixed shared-noise FIR pipeline contributes another 32 raw ticks,
its symmetric filter group delay is 127.5 samples, the common coarse wait is 4100,
and the fractional filter reference delay is 7. These common terms do not belong
in per-antenna relative geometry. Physical RFDC/loopback delay and phase must be
measured; mapping is `ADC_sample0 = DAC_scheduling_tag + source_to_adc_ticks`.

Zero-geometry warmup remains scientifically unqualified. The source epoch keeps
running while diagnostics measure the mapping and the host sets a future target.
F and source use the same target ADC origin, with the source starting at the
calibrated DAC origin; sharing clock rates is not treated as proof of alignment.

Source-invalid events are exported in the ADC time domain as half-open intervals.
Events separated by at most 131072 raw ticks are conservatively merged, including
the gap. An old interval is replaced only after that hold interval, longer than
the existing 160-MS/s PFB history plus coarse-delay lookback. F must propagate
these intervals through its real sample support before declaring SPEC valid.
The observed invalid duty fraction must be included in continuous qualification.

Coefficient file identities and numeric reference are generated by
`python/t510_science_source.py`; the manifest is
`rtl/science_source_coefficients.json`. Numerical and digital simulation evidence
do not substitute for routed timing or DAC/ADC hardware qualification.

Source descriptor compatibility and the next absolute deadline are prepared
before a segment boundary; the pending descriptor must be immutable for at least
eight DAC clocks. Carrier and slow phase additions occupy separate existing
pipeline stages, keeping the 40-raw-tick output latency. Range checks qualify
validity inside that pipeline before the corresponding sample emerges. FIR and
interpolation history data use validity/warmup masks rather than resetting every
arithmetic register; PRBS, history occupancy, epoch and fault state still reset.
The FIR reduction tree uses one-cycle signed 40-bit DSP adders at every sum
node, preserving the original intermediate truncation and all waveform values.
The pre-build resource witness requires an actual DSP48E2 for this adder, as
well as the production UltraRAM and dual-read coefficient block ROM.

## Reproducible digital gate

`scripts/t510_science_source_check.py --output <new-evidence-directory>` runs
the complete numeric, controller, guard, tone and broadband RTL/oracle checks.
`--extended` adds moving fractional delay, mode3 and coarse-range/ring-wrap
cases. `--iverilog`, `--iverilog-base` and `--vvp` select local simulation tools.
Use a Python environment with numpy/scipy. `--fingerprint` prints source and
coefficient SHA256 without starting any simulation.

The gate writes `sources.json`, progress `status.json`, terminal `results.json`,
per-test logs, sample dumps and numeric comparisons. It stops at the first
failure and refuses changed source fingerprints. Submit extended verification
as one complete queue under the repository long-task rule; do not replace it
with independent ad hoc simulations or treat its startup as PASS.
