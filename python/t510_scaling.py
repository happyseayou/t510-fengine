"""Version-bound digital amplitude identities, independent of PYNQ.

Gains are relative to the the v34 baseline integer scale at the same FFT
schedule. They describe units, not an improvement in ADC information.
"""
from __future__ import annotations
import json

from .t510_core_contract import CURRENT_CORE_VERSION, HISTORICAL_GAIN_CORE_VERSIONS
FIXED_CORE_VERSION = 0x00010036
CURRENT_QMC_GAIN = 16383 / 8192
FIXED_SCALING_PROFILE = "qmc16383of8192-pfb16-fft0556"
CURRENT_SCALING_PROFILE = "qmc16383of8192-pfb16-fft0556-gainq12"


def qmc_settings() -> dict:
    return dict(EnableGain=1, EnablePhase=0,
                GainCorrectionFactor=CURRENT_QMC_GAIN, PhaseCorrectionFactor=0.0,
                OffsetCorrectionFactor=0, EventSource=2)


def scaling_identity(core_version: int, fft_shift: int, blocks: list[dict], gain: dict | None = None, spec_quantization=None) -> dict:
    """Validate all physical ADC readbacks; never infer gain from a label alone."""
    errors = []
    v37 = core_version in (0x00010037, *HISTORICAL_GAIN_CORE_VERSIONS)
    v36 = core_version in (FIXED_CORE_VERSION, 0x00010037, *HISTORICAL_GAIN_CORE_VERSIONS)
    if core_version not in (0x00010034, FIXED_CORE_VERSION, 0x00010037, *HISTORICAL_GAIN_CORE_VERSIONS):
        errors.append("unsupported core version for amplitude interpretation")
    expected_pairs = [(t, b) for t in range(4) for b in range(2)]
    if [(r.get("tile"), r.get("block")) for r in blocks] != expected_pairs:
        errors.append("expected eight physical ADCs in tile/block order")
    if fft_shift != 0x0556:
        errors.append("FFT schedule differs from the frozen 0x0556 science contract")
    gains = []
    for row in blocks:
        qmc = row.get("qmc", {})
        if v36 and qmc != qmc_settings():
            errors.append(f"ADC {row.get('tile')}/{row.get('block')} QMC mismatch")
        if not v36 and (qmc.get("EnableGain") != 0 or qmc.get("EnablePhase") != 0
                        or qmc.get("OffsetCorrectionFactor") != 0):
            errors.append("v34 is not in its frozen unity QMC profile")
        factor = qmc.get("GainCorrectionFactor") if qmc.get("EnableGain") else 1.0
        gains.append(factor)
    pfb_gain = 2 if v36 else 1
    result = dict(format="T510_DIGITAL_SCALING_V1", ok=not errors, errors=errors,
                core_version=f"0x{core_version:08x}",
                profile=FIXED_SCALING_PROFILE if v36 else "baseline-qmc-off-pfb17-fft0556",
                coefficient_fraction_bits=17, pfb_output_shift=16 if v36 else 17,
                pfb_voltage_gain=pfb_gain, fft_shift=fft_shift,
                qmc_gain_by_adc=gains, blocks=blocks,
                time_voltage_gain_by_adc=gains,
                spec_voltage_gain_by_adc=[g*pfb_gain if g is not None else None for g in gains],
                normalization="voltage/g; power and visibility/(g_i*g_j); power Allan variance/g**4")

    if v37:
        from .t510_gain import configuration_hash
        channels = gain.get('channels', []) if isinstance(gain, dict) else []
        if not isinstance(gain, dict) or gain.get('valid') is not True or len(channels) != 8:
            errors.append('missing or uncommitted gain configuration')
        else:
            for adc, row in enumerate(channels):
                if row.get('adc') != adc or any(type(row.get(k)) is not int or not 256 <= row[k] <= 65536 for k in ('time_code','spec_code')):
                    errors.append('invalid gain register readback')
                dsa = row.get('dsa', {})
                attenuation = dsa.get('Attenuation')
                if not isinstance(attenuation, (int,float)) or not 0 <= attenuation <= 27 or attenuation != int(attenuation) or dsa.get('DisableRTS') != 1:
                    errors.append('invalid DSA readback')
        result.update(format='T510_DIGITAL_SCALING_V2', profile=CURRENT_SCALING_PROFILE,
                      gain=gain, ok=not errors)
        if not errors:
            result['time_voltage_gain_by_adc'] = [gains[a]*channels[a]['time_code']/4096 for a in range(8)]
            result['spec_voltage_gain_by_adc'] = [2*gains[a]*channels[a]['spec_code']/4096 for a in range(8)]
            result['gain_configuration_sha256'] = configuration_hash(gain)
    if spec_quantization is not None:
        from .t510_spec_quant import encode
        fmt, _ = encode(spec_quantization)
        if not fmt or core_version != CURRENT_CORE_VERSION:
            raise ValueError('invalid low-width scale identity')
        result.update(format='T510_DIGITAL_SCALING_V3', spec_quantization=spec_quantization)
        if not errors:
            result['spec_voltage_gain_by_adc'] = [
                g / (1 << s) for g, s in zip(result['spec_voltage_gain_by_adc'], spec_quantization['shift_bits'])]
    return result


def manifest_metadata(identity: dict) -> dict[str, str]:
    """Attach the actual readback to the receiver's existing string metadata map."""
    checked = scaling_identity(int(identity['core_version'], 0), identity['fft_shift'], identity['blocks'], identity.get('gain'), identity.get('spec_quantization'))
    if not checked['ok'] or checked != identity:
        raise ValueError("refusing unverified or inconsistent amplitude identity")
    return dict(core_version=checked['core_version'], scaling_profile=checked['profile'],
                pfb_output_shift=str(checked['pfb_output_shift']),
                fft_shift=f"0x{checked['fft_shift']:04x}",
                digital_scaling=json.dumps(checked, sort_keys=True, separators=(',', ':')))


def historical_unit_divisor(identity: dict, product: str, *, stream: str,
                         adc: int, other_adc: int | None = None) -> float:
    """Divide an unnormalized count product by this factor for historical units.

Normalized Allan variance (variance divided by mean squared) is invariant;
it must not be rescaled a second time. Cross products use both actual gains.
"""
    manifest_metadata(identity)
    if stream not in ('time', 'spec') or not 0 <= adc < 8:
        raise ValueError('invalid stream or ADC')
    gains = identity[f'{stream}_voltage_gain_by_adc']
    gain = gains[adc]
    if product in ('visibility', 'allan_visibility_variance'):
        if other_adc is None or not 0 <= other_adc < 8:
            raise ValueError('visibility requires both ADCs')
        return (gain*gains[other_adc])**(2 if product == 'allan_visibility_variance' else 1)
    powers = dict(voltage=1, power=2, allan_voltage_variance=2,
                  allan_power_variance=4, normalized_allan_variance=0)
    if product not in powers:
        raise ValueError('unsupported count product')
    return gain**powers[product]
