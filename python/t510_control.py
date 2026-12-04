from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from ipaddress import IPv4Address
import json
import math
from pathlib import Path
import re
import time
import zlib
from typing import Any, Iterable

from .t510_fengine import T510FEngine
from .t510_core_contract import CURRENT_CORE_VERSION as EXPECTED_CORE_VERSION

TIME_DST_PORT_BASE = 4300
SPEC_DST_PORT_BASE = 4308
TIME_FLOW_COUNT = 8
SPEC_FLOW_COUNT = 16
PFB_NCHAN = 4096
PFB_TAPS = 8
PFB_BLOCK_COUNT = 16
PFB_CHAN_COUNT = 256
PFB_TIME_COUNT = 1
PAYLOAD_BYTES = 8192
INPUT_MASK = 0x00FF
# Calibrated product full scale.  Code 8192 drives the physical DAC-to-ADC
# loopback about 0.2 dB beyond the fixed 0x556 XFFT headroom.  Code 6144 was
# verified at all eight inputs with about 2 dB carrier headroom and zero FIR,
# XFFT, transport, or receiver errors.  Percentages remain linear against this
# supported range, so 25% and 100% retain the exact 1:4 amplitude ratio.
DAC_AMPLITUDE_FULL_SCALE = 6144
DAC_COMPLEX_INPUT_RATE_HZ = 320_000_000.0
DAC_SAMPLE_RATE_HZ = DAC_COMPLEX_INPUT_RATE_HZ
RF_FIRST_NYQUIST_MIN_MHZ = 1.0
RF_FIRST_NYQUIST_MAX_MHZ = 1920.0
DEFAULT_RECEIVER_IP = "10.0.1.16"
DEFAULT_RECEIVER_MAC = "08:c0:eb:d5:95:b2"
DEFAULT_SOURCE_IP = "10.0.1.1"
DEFAULT_SOURCE_MAC = "02:00:00:00:00:01"
TIME_SRC_PORT_BASE = 4000
SPEC_SRC_PORT_BASE = 4008
_MAC_RE = re.compile(r"^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")


class RfdcCenterConflict(RuntimeError):
    """The DAC request uses a center other than the live RFDC mixer center."""

    def __init__(self, requested_mhz: float, actual_mhz: float) -> None:
        self.requested_mhz = float(requested_mhz)
        self.actual_mhz = float(actual_mhz)
        super().__init__(
            "RFDC_CENTER_CONFLICT: requested center_mhz "
            f"{self.requested_mhz:.9f} does not match the live RFDC mixer center "
            f"{self.actual_mhz:.9f} MHz"
        )


def _normalize_source_ip(value: str) -> str:
    address = IPv4Address(str(value).strip())
    if address.is_unspecified or address.is_multicast or int(address) == 0xFFFF_FFFF:
        raise ValueError("source_ip must be a unicast IPv4 address")
    return str(address)


def _normalize_source_mac(value: str) -> str:
    mac = str(value).strip().lower()
    if not _MAC_RE.fullmatch(mac):
        raise ValueError("source_mac must use six colon-separated hexadecimal octets")
    octets = bytes.fromhex(mac.replace(":", ""))
    if not any(octets) or octets[0] & 0x01:
        raise ValueError("source_mac must be a non-zero unicast MAC address")
    return mac


class FEngineMode(str, Enum):
    TIME_ONLY = "time_only"
    SPEC_ONLY = "spec_only"
    TIME_SPEC = "time_spec"

    @classmethod
    def parse(cls, value: str | "FEngineMode") -> "FEngineMode":
        if isinstance(value, cls):
            return value
        key = str(value).strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {"time": cls.TIME_ONLY, "spec": cls.SPEC_ONLY, "dual": cls.TIME_SPEC}
        if key in aliases:
            return aliases[key]
        try:
            return cls(key)
        except ValueError as exc:
            raise ValueError("mode must be time_only, spec_only, or time_spec") from exc


@dataclass(frozen=True)
class FlowDestination:
    """One production TX endpoint destination and its independent source port."""

    enabled: bool = True
    ip: str = DEFAULT_RECEIVER_IP
    mac: str = DEFAULT_RECEIVER_MAC
    destination_port: int = TIME_DST_PORT_BASE
    source_port: int = TIME_SRC_PORT_BASE

    def __post_init__(self) -> None:
        ip = str(IPv4Address(str(self.ip).strip()))
        mac = str(self.mac).strip().lower()
        port = int(self.destination_port)
        source_port = int(self.source_port)
        if not _MAC_RE.fullmatch(mac):
            raise ValueError("destination MAC must use six colon-separated hexadecimal octets")
        if not 1 <= port <= 0xFFFF:
            raise ValueError("destination_port must be within 1..65535")
        if not 1 <= source_port <= 0xFFFF:
            raise ValueError("source_port must be within 1..65535")
        object.__setattr__(self, "enabled", bool(self.enabled))
        object.__setattr__(self, "ip", ip)
        object.__setattr__(self, "mac", mac)
        object.__setattr__(self, "destination_port", port)
        object.__setattr__(self, "source_port", source_port)


@dataclass(frozen=True)
class DacChannelConfig:
    """Per-lane DAC setting. ``amplitude`` is expressed as percent."""

    enabled: bool = True
    rf_frequency_mhz: float = 200.010
    amplitude: float = 25.0
    phase_deg: float = 0.0

    def __post_init__(self) -> None:
        frequency = float(self.rf_frequency_mhz)
        amplitude = float(self.amplitude)
        phase = float(self.phase_deg)
        if (
            not math.isfinite(frequency)
            or not RF_FIRST_NYQUIST_MIN_MHZ <= frequency < RF_FIRST_NYQUIST_MAX_MHZ
        ):
            raise ValueError("DAC rf_frequency_mhz must be finite and within 1..1920 MHz (upper bound exclusive)")
        if not math.isfinite(amplitude) or not 0.0 <= amplitude <= 100.0:
            raise ValueError("DAC amplitude must be finite and within 0..100 percent")
        if not math.isfinite(phase) or not -180.0 <= phase <= 180.0:
            raise ValueError("DAC phase_deg must be finite and within -180..180 degrees")
        object.__setattr__(self, "enabled", bool(self.enabled))
        object.__setattr__(self, "rf_frequency_mhz", frequency)
        object.__setattr__(self, "amplitude", amplitude)
        object.__setattr__(self, "phase_deg", phase)

    @property
    def amplitude_code(self) -> int:
        return int(round(self.amplitude / 100.0 * DAC_AMPLITUDE_FULL_SCALE))


def default_time_destinations() -> tuple[FlowDestination, ...]:
    return tuple(
        FlowDestination(
            destination_port=TIME_DST_PORT_BASE + flow,
            source_port=TIME_SRC_PORT_BASE + flow,
        )
        for flow in range(TIME_FLOW_COUNT)
    )


def default_spec_destinations() -> tuple[FlowDestination, ...]:
    return tuple(
        FlowDestination(
            destination_port=SPEC_DST_PORT_BASE + flow,
            source_port=SPEC_SRC_PORT_BASE + flow,
        )
        for flow in range(SPEC_FLOW_COUNT)
    )


def default_dac_channels() -> tuple[DacChannelConfig, ...]:
    return tuple(DacChannelConfig() for _ in range(8))


@dataclass(frozen=True)
class FEngineConfig:
    sample_rate_msps: int = 160
    mode: FEngineMode | str = FEngineMode.TIME_SPEC
    center_mhz: float = 200.0
    board_id: int = 0
    mts_adc_target_latency: int = -1
    mts_dac_target_latency: int = -1
    source_ip: str = DEFAULT_SOURCE_IP
    source_mac: str = DEFAULT_SOURCE_MAC
    time_destinations: tuple[FlowDestination, ...] = default_time_destinations()
    spec_destinations: tuple[FlowDestination, ...] = default_spec_destinations()
    dac_channels: tuple[DacChannelConfig, ...] = default_dac_channels()

    def __post_init__(self) -> None:
        sample_rate_msps = int(self.sample_rate_msps)
        mode = FEngineMode.parse(self.mode)
        allowed = {
            (160, FEngineMode.TIME_ONLY),
            (160, FEngineMode.SPEC_ONLY),
            (160, FEngineMode.TIME_SPEC),
            (320, FEngineMode.TIME_ONLY),
            (320, FEngineMode.SPEC_ONLY),
        }
        if (sample_rate_msps, mode) not in allowed:
            raise ValueError(
                "current supports 160MS/s TIME_ONLY/SPEC_ONLY/TIME_SPEC and "
                "320MS/s TIME_ONLY/SPEC_ONLY"
            )
        center = float(self.center_mhz)
        center_lower_hz, center_upper_hz = T510FEngine.science_center_bounds_hz(sample_rate_msps)
        center_lower = center_lower_hz / 1.0e6
        center_upper = center_upper_hz / 1.0e6
        if not math.isfinite(center) or not center_lower <= center <= center_upper:
            raise ValueError(
                f"center_mhz must be finite and within {center_lower:g}..{center_upper:g} MHz "
                f"for the {sample_rate_msps} MS/s profile"
            )
        board_id = int(self.board_id)
        if not 0 <= board_id <= 0xFFFF:
            raise ValueError("board_id must be within 0..65535")
        mts_adc_target_latency = int(self.mts_adc_target_latency)
        mts_dac_target_latency = int(self.mts_dac_target_latency)
        if mts_adc_target_latency < -1 or mts_dac_target_latency < -1:
            raise ValueError("MTS target latencies must be -1 for discovery or non-negative")
        source_ip = _normalize_source_ip(self.source_ip)
        source_mac = _normalize_source_mac(self.source_mac)
        time_destinations = tuple(
            item if isinstance(item, FlowDestination) else FlowDestination(**dict(item))
            for item in self.time_destinations
        )
        spec_destinations = tuple(
            item if isinstance(item, FlowDestination) else FlowDestination(**dict(item))
            for item in self.spec_destinations
        )
        dac_channels = tuple(
            item if isinstance(item, DacChannelConfig) else DacChannelConfig(**dict(item))
            for item in self.dac_channels
        )
        if len(time_destinations) != TIME_FLOW_COUNT:
            raise ValueError("time_destinations must contain exactly 8 entries")
        if len(spec_destinations) != SPEC_FLOW_COUNT:
            raise ValueError("spec_destinations must contain exactly 16 entries")
        if len(dac_channels) != 8:
            raise ValueError("dac_channels must contain exactly 8 entries")
        half_band_mhz = self.sample_rate_hz_for(sample_rate_msps) / 2.0 / 1.0e6
        lower = center - half_band_mhz
        upper = center + half_band_mhz
        for channel, dac in enumerate(dac_channels):
            if not lower <= dac.rf_frequency_mhz <= upper:
                raise ValueError(
                    f"DAC CH{channel} frequency must stay within the {sample_rate_msps} MS/s science "
                    f"Nyquist band {lower:.6f}..{upper:.6f} MHz"
                )
        object.__setattr__(self, "sample_rate_msps", sample_rate_msps)
        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "center_mhz", center)
        object.__setattr__(self, "board_id", board_id)
        object.__setattr__(self, "mts_adc_target_latency", mts_adc_target_latency)
        object.__setattr__(self, "mts_dac_target_latency", mts_dac_target_latency)
        object.__setattr__(self, "source_ip", source_ip)
        object.__setattr__(self, "source_mac", source_mac)
        object.__setattr__(self, "time_destinations", time_destinations)
        object.__setattr__(self, "spec_destinations", spec_destinations)
        object.__setattr__(self, "dac_channels", dac_channels)

    @staticmethod
    def sample_rate_hz_for(sample_rate_msps: int) -> float:
        return 160_000_000.0 if int(sample_rate_msps) == 160 else 320_000_000.0

    @property
    def needs_time(self) -> bool:
        return self.mode in (FEngineMode.TIME_ONLY, FEngineMode.TIME_SPEC)

    @property
    def needs_spec(self) -> bool:
        return self.mode in (FEngineMode.SPEC_ONLY, FEngineMode.TIME_SPEC)

    @property
    def flow_count(self) -> int:
        return (TIME_FLOW_COUNT if self.needs_time else 0) + (SPEC_FLOW_COUNT if self.needs_spec else 0)

    @property
    def sample_rate_hz(self) -> float:
        return self.sample_rate_hz_for(self.sample_rate_msps)

    @property
    def dac_enable_mask(self) -> int:
        return sum(1 << channel for channel, item in enumerate(self.dac_channels) if item.enabled)

    @property
    def target_mhz_by_channel(self) -> tuple[float, ...]:
        return tuple(item.rf_frequency_mhz for item in self.dac_channels)

    @property
    def phase_deg_by_channel(self) -> tuple[float, ...]:
        return tuple(item.phase_deg for item in self.dac_channels)

    @property
    def expected_packet_rates(self) -> dict[str, float]:
        pps = 625_000.0 if self.sample_rate_msps == 160 else 1_250_000.0
        streams = int(self.needs_time) + int(self.needs_spec)
        return {
            "time_pps": pps if self.needs_time else 0.0,
            "spec_pps": pps if self.needs_spec else 0.0,
            "combined_t510_udp_payload_mbps": pps * streams * 8320.0 * 8.0 / 1_000_000.0,
        }

    def nearest_fft_bin(self, channel: int = 0) -> dict[str, float | int]:
        if not 0 <= int(channel) < 8:
            raise ValueError("channel must be within 0..7")
        bin_hz = self.sample_rate_hz / PFB_NCHAN
        requested_hz = self.dac_channels[int(channel)].rf_frequency_mhz * 1_000_000.0
        center_hz = self.center_mhz * 1_000_000.0
        signed_bin = int(round((requested_hz - center_hz) / bin_hz))
        aligned_hz = center_hz + signed_bin * bin_hz
        return {
            "sample_rate_hz": self.sample_rate_hz,
            "bin_width_hz": bin_hz,
            "signed_bin": signed_bin,
            "requested_hz": requested_hz,
            "aligned_hz": aligned_hz,
            "error_hz": requested_hz - aligned_hz,
        }


class FEngineController:
    """Production controller for the current contract."""

    def __init__(
        self,
        bitfile: str | Path,
        *,
        core: T510FEngine | None = None,
        expected_core_version: int = EXPECTED_CORE_VERSION,
    ) -> None:
        self.bitfile = str(Path(bitfile))
        self.core = core
        self.expected_core_version = int(expected_core_version)
        if self.expected_core_version != EXPECTED_CORE_VERSION:
            raise ValueError("only the current core is supported for hardware control")
        self.config: FEngineConfig | None = None

    def connect(self, *, download: bool = False) -> dict[str, Any]:
        self.core = T510FEngine(self.bitfile, download=bool(download))
        status = self.core.read_status()
        version = int(status.get("core_version", 0))
        if version != self.expected_core_version:
            raise RuntimeError(
                "F-engine CORE_VERSION mismatch: "
                f"expected 0x{self.expected_core_version:08x}; got 0x{version:08x}"
            )
        return status

    def require_core(self) -> T510FEngine:
        if self.core is None:
            raise RuntimeError("connect the current production controller first")
        return self.core

    def read_gain_settings(self) -> dict[str, Any]:
        """Read the committed per-ADC TIME/SPEC gain and input attenuation."""
        return self.require_core().read_gain_settings()

    def read_gain_counters(self) -> dict[str, Any]:
        """Snapshot per-ADC clipped I/Q component counts."""
        return self.require_core().read_gain_counters()

    def apply_gain_settings(self, channels: list[dict[str, Any]]) -> dict[str, Any]:
        """Apply a stopped-only partial update and return actual register values."""
        return self.require_core().apply_gain_settings(channels)

    def _program_destinations(self, config: FEngineConfig) -> list[dict[str, Any]]:
        endpoints: list[dict[str, Any]] = []
        for endpoint_id, destination in enumerate(config.time_destinations):
            endpoints.append({
                "id": endpoint_id,
                "enable": bool(config.needs_time and destination.enabled),
                "ip": destination.ip,
                "mac": destination.mac,
                "dst_port": destination.destination_port,
                "src_port": destination.source_port,
            })
        for flow, destination in enumerate(config.spec_destinations):
            endpoints.append({
                "id": 8 + flow,
                "enable": bool(config.needs_spec and destination.enabled),
                "ip": destination.ip,
                "mac": destination.mac,
                "dst_port": destination.destination_port,
                "src_port": destination.source_port,
            })
        core = self.require_core()
        core.configure_tx_endpoints(endpoints)
        readback = core.read_tx_endpoints(range(TIME_FLOW_COUNT + SPEC_FLOW_COUNT))
        mismatches: list[str] = []
        for requested, actual in zip(endpoints, readback):
            different = [
                key for key in ("id", "enable", "ip", "mac", "dst_port", "src_port")
                if requested[key] != actual.get(key)
            ]
            if different:
                mismatches.append(
                    f"EP{requested['id']} fields={','.join(different)} "
                    f"requested={requested} readback={actual}"
                )
        if len(readback) != len(endpoints):
            mismatches.append(f"endpoint count requested={len(endpoints)} readback={len(readback)}")
        if mismatches:
            raise RuntimeError("current TX endpoint readback mismatch: " + "; ".join(mismatches))
        return endpoints

    @staticmethod
    def _fallback_source_port(config: FEngineConfig) -> int:
        groups = []
        if config.needs_time:
            groups.append(config.time_destinations)
        if config.needs_spec:
            groups.append(config.spec_destinations)
        for group in groups:
            for destination in group:
                if destination.enabled:
                    return destination.source_port
        return groups[0][0].source_port

    @staticmethod
    def _flow_tuple_warnings(config: FEngineConfig, endpoints: list[dict[str, Any]]) -> list[str]:
        seen: dict[tuple[str, int, str, int], int] = {}
        warnings: list[str] = []
        for endpoint in endpoints:
            if not endpoint["enable"]:
                continue
            key = (
                config.source_ip,
                int(endpoint["src_port"]),
                str(endpoint["ip"]),
                int(endpoint["dst_port"]),
            )
            previous = seen.get(key)
            if previous is not None:
                warnings.append(
                    f"EP{previous} and EP{endpoint['id']} share UDP tuple "
                    f"{key[0]}:{key[1]} -> {key[2]}:{key[3]}; RSS separation may be reduced"
                )
            else:
                seen[key] = int(endpoint["id"])
        return warnings

    def _write_dac_channels(
        self,
        channels: tuple[DacChannelConfig, ...],
        *,
        center_mhz: float,
    ) -> dict[str, Any]:
        core = self.require_core()
        requested_mask = sum(1 << channel for channel, item in enumerate(channels) if item.enabled)
        started_ns = time.monotonic_ns()
        core.set_dac_enable_mask(0)
        muted_ns = time.monotonic_ns()
        rows: list[dict[str, Any]] = []
        for channel, item in enumerate(channels):
            offset_hz = (item.rf_frequency_mhz - float(center_mhz)) * 1.0e6
            if abs(offset_hz) > DAC_COMPLEX_INPUT_RATE_HZ / 2.0:
                raise ValueError(
                    f"DAC CH{channel} frequency is outside center +/-160 MHz: "
                    f"center={center_mhz:.6f} MHz rf={item.rf_frequency_mhz:.6f} MHz"
                )
            phase_step = core.dac_phase_step_from_frequency(offset_hz, DAC_SAMPLE_RATE_HZ)
            phase0 = core._wrap_phase0_word(item.phase_deg)
            core.set_dac_tone(
                enable=False,
                amplitude=item.amplitude_code,
                phase_step=phase_step,
                channel=channel,
                phase0=phase0,
                phase_inject=0,
                mode=T510FEngine.DAC_TONE_MODE,
            )
            rows.append({
                "channel": channel,
                "enabled": item.enabled,
                "rf_frequency_mhz": item.rf_frequency_mhz,
                "baseband_offset_hz": offset_hz,
                "phase_step": phase_step,
                "amplitude_percent": item.amplitude,
                "amplitude_code": item.amplitude_code,
                "phase_deg": item.phase_deg,
                "phase0": phase0,
            })
        epoch = core.reset_dac_phase()
        core.set_dac_enable_mask(requested_mask)
        finished_ns = time.monotonic_ns()
        return {
            "channels": rows,
            "enable_mask": requested_mask,
            "dac_phase_epoch": epoch,
            "mute_duration_us": (finished_ns - muted_ns) / 1_000.0,
            "transaction_duration_us": (finished_ns - started_ns) / 1_000.0,
        }

    def read_correction(self):
        return self.require_core().read_correction()

    def apply_correction(self, request, before_mutation=None):
        return self.require_core().apply_correction(request, before_mutation=before_mutation)

    def read_dac_channels(self, *, center_mhz: float | None = None) -> dict[str, Any]:
        """Return register-derived DAC state without relying on ``self.config``."""
        core = self.require_core()
        if not hasattr(core, "read_dac_channels"):
            if self.config is None:
                raise RuntimeError("DAC readback is unavailable before a configuration is applied")
            return {
                "enable_mask": self.config.dac_enable_mask,
                "dac_phase_epoch": None,
                "channels": [
                    {
                        "channel": channel,
                        "enabled": item.enabled,
                        "rf_frequency_mhz": item.rf_frequency_mhz,
                        "amplitude_percent": item.amplitude,
                        "phase_deg": item.phase_deg,
                    }
                    for channel, item in enumerate(self.config.dac_channels)
                ],
                "source": "cached-config",
            }
        result = dict(core.read_dac_channels(dac_sample_rate_hz=DAC_SAMPLE_RATE_HZ))
        center_mhz = self.config.center_mhz if self.config is not None else center_mhz
        channels = []
        for row in result.get("channels", []):
            item = dict(row)
            item["amplitude_percent"] = float(item.get("amplitude_code", 0)) * 100.0 / DAC_AMPLITUDE_FULL_SCALE
            if center_mhz is not None:
                item["rf_frequency_mhz"] = float(center_mhz) + float(item.get("baseband_frequency_hz", 0.0)) / 1.0e6
            channels.append(item)
        result["channels"] = channels
        result["source"] = "register-readback"
        return result

    def _live_rfdc_center_mhz(self) -> float:
        """Return the common center of all eight enabled DAC RFDC mixers."""
        core = self.require_core()
        if not hasattr(core, "read_rfdc_mixer_frequencies"):
            raise RuntimeError("RFDC_CENTER_READBACK_UNAVAILABLE")
        readback = core.read_rfdc_mixer_frequencies()
        dac_centers = [
            float(item["frequency_mhz"])
            for item in readback.get("mixers", [])
            if item.get("kind") == "dac"
        ]
        if len(dac_centers) != 8 or any(not math.isfinite(value) for value in dac_centers):
            raise RuntimeError(
                "RFDC_CENTER_READBACK_INCOMPLETE: expected eight finite DAC mixer frequencies, "
                f"got {dac_centers!r}"
            )
        if max(dac_centers) - min(dac_centers) > 1.0e-6:
            raise RuntimeError(f"RFDC_CENTER_READBACK_DIVERGED: {dac_centers!r}")
        return sum(dac_centers) / len(dac_centers)

    def _live_science_sample_rate_msps(self) -> int | None:
        status = self.require_core().read_status()
        sample_rate_msps = int(status.get("science_sample_rate_msps", 0) or 0)
        if sample_rate_msps in (160, 320):
            return sample_rate_msps
        code = int(status.get("science_sample_rate_mode", 0) or 0)
        return {1: 160, 2: 320}.get(code)

    def prepare(
        self,
        config: FEngineConfig,
        *,
        fresh_download: bool = True,
        program_dac: bool = False,
        clock_ref: str = T510FEngine.PRODUCTION_CLOCK_REF,
        clock_profile: str = T510FEngine.PRODUCTION_CLOCK_PROFILE,
        force_clock_reconfigure: bool = True,
        require_clock_preserved: bool = False,
    ) -> dict[str, Any]:
        """Apply a production configuration while leaving science streaming stopped."""
        config = config if isinstance(config, FEngineConfig) else FEngineConfig(**dict(config))
        clock_ref = str(clock_ref)
        clock_profile = str(clock_profile)
        sync_mode = (
            "free_run"
            if clock_ref == "tcxo_10mhz"
            else T510FEngine.PRODUCTION_SYNC_MODE
        )
        if fresh_download or self.core is None:
            self.connect(download=True)
        core = self.require_core()
        core.stop()
        # A newly downloaded PL can have DAC enables set. Mute before any
        # clock/RFDC operation so an initialization failure also leaves it off.
        core.set_dac_enable_mask(0)
        observation = core.apply_mts_locked_observation_config(
            observe_center_hz=config.center_mhz * 1_000_000.0,
            dac_signal_hz=config.center_mhz * 1_000_000.0,
            expected_signal_hz=config.center_mhz * 1_000_000.0,
            view_bw_hz=config.sample_rate_msps * 1_000_000.0,
            amplitude=0,
            phase_deg=0.0,
            phase_deg_by_channel=(0.0,) * 8,
            enable_mask=0x00,
            adc_active_mask=T510FEngine.complex_input_mask_to_adc_active_mask(0xFF),
            initialize=True,
            start=False,
            require_full_clock_lock=True,
            require_mts=True,
            force_clock_reconfigure=bool(force_clock_reconfigure),
            require_clock_preserved=bool(require_clock_preserved),
            input_source_mode="dac_loopback",
            clock_ref=clock_ref,
            clock_profile=clock_profile,
            sync_mode=sync_mode,
            mts_adc_target_latency=config.mts_adc_target_latency,
            mts_dac_target_latency=config.mts_dac_target_latency,
        )
        mts_payload = observation.get("nco", {}).get("mts", {})
        if (
            not isinstance(mts_payload, Mapping)
            or not mts_payload.get("calls")
            or mts_payload.get("available") is False
            or bool(mts_payload.get("failures"))
        ):
            raise RuntimeError(
                "current requires a successful configure-time MTS result with call evidence"
            )
        mts_result_id = zlib.crc32(
            json.dumps(mts_payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        ) or 1
        if hasattr(core, "persist_mts_result_id"):
            core.persist_mts_result_id(mts_result_id)
        observation["mts_result_id"] = mts_result_id
        science = core.configure_science(
            sample_rate_msps=config.sample_rate_msps,
            output_mode=config.mode.value,
            dst_ip=DEFAULT_RECEIVER_IP,
            dst_mac=DEFAULT_RECEIVER_MAC,
            src_ip=config.source_ip,
            src_mac=config.source_mac,
            clear_counters=True,
            start=False,
        )
        requested_source = {
            "ip": config.source_ip,
            "mac": config.source_mac,
            "src_port": self._fallback_source_port(config),
        }
        source_readback = core.configure_tx_source_identity(**requested_source)
        if requested_source != source_readback:
            raise RuntimeError(
                "current TX source identity readback mismatch: "
                f"requested={requested_source} readback={source_readback}"
            )
        endpoints = self._program_destinations(config)
        endpoint_readback = core.read_tx_endpoints(range(TIME_FLOW_COUNT + SPEC_FLOW_COUNT))
        flow_warnings = self._flow_tuple_warnings(config, endpoints)
        dac = self._write_dac_channels(config.dac_channels, center_mhz=config.center_mhz) if program_dac else None
        if not program_dac:
            core.set_dac_enable_mask(0)
        board_id_readback = core.configure_board_id(config.board_id)
        if board_id_readback != config.board_id:
            raise RuntimeError(
                "current board_id readback mismatch: "
                f"requested={config.board_id} readback={board_id_readback}"
            )
        core.stop()
        self.config = config
        return {
            "observation": observation,
            "science": science,
            "board_identity": {"requested": config.board_id, "readback": board_id_readback},
            "source_identity": {"requested": requested_source, "readback": source_readback},
            "endpoints": endpoints,
            "endpoint_readback": endpoint_readback,
            "flow_warnings": flow_warnings,
            "dac": dac,
            "dac_readback": self.read_dac_channels(),
            "started": False,
            "status": core.read_status(),
        }

    def start_immediate(self, *, timeout: float = 2.0) -> dict[str, Any]:
        """Start immediately and prove streaming plus an accepting data path."""
        core = self.require_core()
        core.start()
        deadline = time.monotonic() + max(float(timeout), 0.0)
        status = core.read_status()
        if "streaming" not in status:
            return status
        while not self._stream_path_accepting(status) and time.monotonic() < deadline:
            time.sleep(0.01)
            status = core.read_status()
        if not self._stream_path_accepting(status):
            raise RuntimeError(
                "current immediate start did not produce an accepting streaming "
                f"data path: {status}"
            )
        return status

    @staticmethod
    def _stream_path_accepting(status: dict[str, Any]) -> bool:
        if not bool(status.get("streaming")):
            return False
        if "rfdc_downstream_ready" in status and not bool(
            status.get("rfdc_downstream_ready")
        ):
            return False
        if bool(status.get("tx_time_live_bridge_fifo_full", 0)):
            return False
        return True

    @staticmethod
    def _pipeline_flush_clean(status: dict[str, Any]) -> bool:
        if "rfdc_downstream_ready" in status and not bool(
            status.get("rfdc_downstream_ready")
        ):
            return False
        if bool(status.get("tx_time_live_bridge_fifo_full", 0)):
            return False
        # A diagnostic heartbeat may legitimately lock source 0 after STOP.
        # A lock that still selects TIME or SPEC is a stale partial science
        # frame and must not be carried into the next run.
        if bool(status.get("tx_cmac_source_mux_locked", 0)) and int(
            status.get("tx_cmac_mux_selected_source", 0)
        ) in (1, 2):
            return False
        return True

    def stop_and_verify(self, *, settle_seconds: float = 0.1, timeout: float = 2.0) -> dict[str, Any]:
        """Stop, fully flush the science/TX path, and prove quiescent recovery."""
        core = self.require_core()
        core.stop()
        deadline = time.monotonic() + max(float(timeout), 0.0)
        previous: dict[str, Any] | None = None
        counter_keys = ("time_packet_count", "spec_packet_count", "tx_frame_sent_count")
        while True:
            status = core.read_status()
            if "streaming" not in status:
                return status
            counters_stable = previous is not None and all(
                int(status.get(key, 0)) == int(previous.get(key, 0)) for key in counter_keys
            )
            if (
                not bool(status.get("streaming"))
                and counters_stable
                and self._pipeline_flush_clean(status)
            ):
                return status
            if time.monotonic() >= deadline:
                raise RuntimeError(f"current stop could not be proven: {status}")
            previous = status
            time.sleep(max(float(settle_seconds), 0.01))

    def discover(self) -> dict[str, Any]:
        """Discover hardware facts after process restart without downloading an overlay."""
        if self.core is None:
            self.connect(download=False)
        core = self.require_core()
        status = core.read_status()
        mixers = (
            core.read_rfdc_mixer_frequencies()
            if hasattr(core, "read_rfdc_mixer_frequencies")
            else {"available": False, "mixers": [], "errors": ["mixer readback unavailable"]}
        )
        dac_centers = [
            float(item["frequency_mhz"])
            for item in mixers.get("mixers", [])
            if item.get("kind") == "dac" and float(item.get("frequency_mhz", 0.0)) > 0.0
        ]
        center_mhz = None
        if dac_centers and max(dac_centers) - min(dac_centers) < 1e-6:
            center_mhz = sum(dac_centers) / len(dac_centers)
        result: dict[str, Any] = {
            "status": status,
            "core_version": int(status.get("core_version", 0)),
            "board_id": int(status.get("board_id", 0)),
            "source_identity": core.read_tx_source_identity() if hasattr(core, "read_tx_source_identity") else None,
            "rfdc_mixers": mixers,
            "center_mhz": center_mhz,
            "dac": self.read_dac_channels(center_mhz=center_mhz),
        }
        if hasattr(core, "read_tx_endpoints"):
            result["endpoints"] = core.read_tx_endpoints(range(TIME_FLOW_COUNT + SPEC_FLOW_COUNT))
        if hasattr(core, "read_science_output_status"):
            result["science"] = core.read_science_output_status()
        if hasattr(core, "read_channelizer_status"):
            result["channelizer"] = core.read_channelizer_status()
        return result

    def prepare_clock_preserving_hot_update(
        self,
        config: FEngineConfig,
        *,
        program_dac: bool = False,
        clock_ref: str = T510FEngine.PRODUCTION_CLOCK_REF,
        clock_profile: str = T510FEngine.PRODUCTION_CLOCK_PROFILE,
    ) -> dict[str, Any]:
        """Reload PL while preserving an already verified live LMK profile.

        The caller must perform a pre-overlay LMK identity/lock check.  This
        method deliberately separates the bitstream reload from ``prepare`` so
        the latter can re-read and enforce the same clock identity after PL is
        live, without ever falling back to an LMK reset or profile rewrite.
        """

        pre_configuration_status = self.connect(download=True)
        result = self.prepare(
            config,
            fresh_download=False,
            program_dac=bool(program_dac),
            clock_ref=str(clock_ref),
            clock_profile=str(clock_profile),
            force_clock_reconfigure=False,
            require_clock_preserved=True,
        )
        result["hot_update"] = {
            "mode": "clock_preserving",
            "pre_configuration_status": pre_configuration_status,
            "clock_reconfigured": False,
        }
        return result

    def apply(self, config: FEngineConfig, *, fresh_download: bool = True) -> dict[str, Any]:
        """Apply a configuration and start science streaming immediately."""
        result = self.prepare(config, fresh_download=fresh_download, program_dac=True)
        result["status"] = self.start_immediate()
        result["started"] = True
        return result

    def apply_dac_live(
        self,
        dac_channels: Iterable[DacChannelConfig | dict[str, Any]],
        *,
        center_mhz: float | None = None,
    ) -> dict[str, Any]:
        """Atomically update the DAC bank.

        ``center_mhz`` is required after reconnecting to an already configured
        overlay when no configuration is cached locally.
        """
        if self.config is None and center_mhz is None:
            raise RuntimeError("center_mhz is required when no current configuration is cached")
        channels = tuple(
            item if isinstance(item, DacChannelConfig) else DacChannelConfig(**dict(item))
            for item in dac_channels
        )
        if len(channels) != 8:
            raise ValueError("dac_channels must contain exactly 8 entries")
        requested_center_mhz = (
            float(center_mhz)
            if center_mhz is not None
            else float(self.config.center_mhz)
        )
        live_sample_rate_msps = (
            self.config.sample_rate_msps
            if self.config is not None
            else self._live_science_sample_rate_msps()
        )
        if live_sample_rate_msps in (160, 320):
            lower_hz, upper_hz = T510FEngine.science_center_bounds_hz(live_sample_rate_msps)
            lower_mhz, upper_mhz = lower_hz / 1.0e6, upper_hz / 1.0e6
        else:
            lower_mhz, upper_mhz = 80.0, 1840.0
        if (
            not math.isfinite(requested_center_mhz)
            or not lower_mhz <= requested_center_mhz <= upper_mhz
        ):
            raise ValueError(
                f"center_mhz must be finite and within {lower_mhz:g}..{upper_mhz:g} MHz"
            )
        active_center_mhz = self._live_rfdc_center_mhz()
        if abs(requested_center_mhz - active_center_mhz) > 1.0e-6:
            raise RfdcCenterConflict(requested_center_mhz, active_center_mhz)
        validation_sample_rate_msps = live_sample_rate_msps or 320
        half_band_mhz = validation_sample_rate_msps / 2.0
        for channel, item in enumerate(channels):
            if abs(item.rf_frequency_mhz - active_center_mhz) > half_band_mhz:
                raise ValueError(
                    f"DAC CH{channel} frequency must stay within center +/-{half_band_mhz:g} MHz"
                )
        if self.config is None:
            result = self._write_dac_channels(channels, center_mhz=active_center_mhz)
            result["readback"] = self.read_dac_channels(center_mhz=active_center_mhz)
            return result
        config = FEngineConfig(
            sample_rate_msps=self.config.sample_rate_msps,
            mode=self.config.mode,
            center_mhz=active_center_mhz,
            board_id=self.config.board_id,
            mts_adc_target_latency=self.config.mts_adc_target_latency,
            mts_dac_target_latency=self.config.mts_dac_target_latency,
            source_ip=self.config.source_ip,
            source_mac=self.config.source_mac,
            time_destinations=self.config.time_destinations,
            spec_destinations=self.config.spec_destinations,
            dac_channels=channels,
        )
        result = self._write_dac_channels(config.dac_channels, center_mhz=config.center_mhz)
        result["readback"] = self.read_dac_channels(center_mhz=config.center_mhz)
        self.config = config
        return result

    def stop(self) -> None:
        self.require_core().stop()

    def validate(self, *, seconds: float = 10.0) -> dict[str, Any]:
        if self.config is None:
            raise RuntimeError("apply a current production configuration first")
        return self.require_core().run_production_validation(
            configure=False,
            sample_rate_msps=self.config.sample_rate_msps,
            output_mode=self.config.mode.value,
            seconds=float(seconds),
            start=False,
        )

    def capture_preview(self, *, time_window_us: float = 0.25) -> dict[str, Any]:
        if self.config is None:
            raise RuntimeError("apply a current production configuration first")
        core = self.require_core()
        preview = core.capture_preview_fast(n=1024, input_mask=0xFF, timeout=1.0)
        channel0 = self.config.dac_channels[0]
        analysis = core.compute_observation_view(
            preview,
            observe_center_hz=self.config.center_mhz * 1_000_000.0,
            view_bw_hz=self.config.sample_rate_msps * 1_000_000.0,
            dac_signal_hz=channel0.rf_frequency_mhz * 1_000_000.0,
            expected_signal_hz=channel0.rf_frequency_mhz * 1_000_000.0,
            time_window_us=float(time_window_us),
            curve_points=1024,
            oversample=2.5,
            phase_ref_input=0,
            stabilize_phase=False,
            phase_deg_by_channel=self.config.phase_deg_by_channel,
            input_source_mode="dac_loopback",
        )
        return {"preview": preview, "analysis": analysis}


__all__ = [
    "DAC_SAMPLE_RATE_HZ",
    "DEFAULT_RECEIVER_IP",
    "DEFAULT_RECEIVER_MAC",
    "DEFAULT_SOURCE_IP",
    "DEFAULT_SOURCE_MAC",
    "DacChannelConfig",
    "EXPECTED_CORE_VERSION",
    "FlowDestination",
    "INPUT_MASK",
    "PAYLOAD_BYTES",
    "PFB_BLOCK_COUNT",
    "PFB_CHAN_COUNT",
    "PFB_NCHAN",
    "PFB_TAPS",
    "PFB_TIME_COUNT",
    "SPEC_DST_PORT_BASE",
    "SPEC_FLOW_COUNT",
    "SPEC_SRC_PORT_BASE",
    "FEngineConfig",
    "FEngineController",
    "FEngineMode",
    "TIME_DST_PORT_BASE",
    "TIME_FLOW_COUNT",
    "TIME_SRC_PORT_BASE",
    "default_dac_channels",
    "default_spec_destinations",
    "default_time_destinations",
]
