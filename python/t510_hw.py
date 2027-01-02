#!/usr/bin/env python3
"""One-shot PYNQ bridge for the stateless current Rust Board Agent.

The request is one JSON object on stdin. Exactly one JSON object is emitted on
stdout; incidental PYNQ output is redirected to stderr.
"""

from __future__ import annotations

import contextlib
import ctypes
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import signal
import sys
import tempfile
import time
import traceback
from typing import Any, Callable, TYPE_CHECKING

from python.t510_ams import read_ams_snapshot

if TYPE_CHECKING:
    from python.t510_control import (
        DacChannelConfig,
        FlowDestination,
        RfdcCenterConflict,
        FEngineConfig,
        FEngineController,
    )
else:
    # Importing t510_control imports PYNQ. Keep that import behind the PL-state guard:
    # on a cold boot even importing PYNQ can wait on platform initialization.
    DacChannelConfig = None
    FlowDestination = None
    RfdcCenterConflict = None
    FEngineConfig = None
    FEngineController = None


EXIT_INVALID = 2
EXIT_STATE_CONFLICT = 3
EXIT_HARDWARE_UNAVAILABLE = 4
EXIT_BITSTREAM_PROOF = 5
EXIT_INTERNAL = 6

FPGA_MANAGER_STATE_PATH = Path("/sys/class/fpga_manager/fpga0/state")
HARDWARE_LOCK_PATH = Path("/run/t510-hardware.lock")
CORRECTION_STATE_PATH = Path("/run/t510-correction.json")
GAIN_STATE_PATH = Path("/run/t510-gain.json")
MTS_STATE_PATH = Path("/run/t510-mts.json")
REFERENCE_WATCHDOG_STATE_PATH = Path("/run/t510-ref-watchdog.json")
CONFIGURE_LOCK_PATH = Path("/run/t510-configure.lock")
OCB1_STATE_PATH = Path("/run/t510-ocb1.json")
CLOCK_DIAGNOSTIC_STATE_PATH = Path("/run/t510-clock-diagnostic.json")
OUTPUT_LOAD_STATE_PATH = Path("/run/t510-output-load.json")
RFDC_POWER_STATE_PATH = Path("/run/t510-rfdc-power.json")
LAST_CONFIGURE_REQUEST_PATH = Path("/run/t510-last-configure.json")
HOT_UPDATE_STATE_PATH = Path("/var/lib/t510/hot-update-state.json")
REFERENCE_WATCHDOG_MAX_AGE_MS = 1_500
CALIBRATION_OFFICIAL_MIN_DBFS = -40.0
CALIBRATION_ENGINEERING_MIN_DBFS = -36.0
CALIBRATION_ENGINEERING_MAX_DBFS = -8.0
CALIBRATION_PEAK_MAX_DBFS = -1.0

OCB1_DYNAMIC = "DYNAMIC"
OCB1_OVERRIDE_ACTIVE = "OVERRIDE_ACTIVE"
OCB1_RECONFIGURE_REQUIRED = "RECONFIGURE_REQUIRED"
OCB1_FAULT_LATCHED = "FAULT_LATCHED"
CLOCK_PRODUCTION_PROFILE = "160m_10m_cont_manual_clkin2"
CLOCK_PRODUCTION_REFERENCES = {
    "external_10mhz": {
        "driver_ref": "external_10mhz",
        "profile_id": "160m_10m_cont_manual_clkin2",
        "clock_reference": "external_gpsdo",
        "sysref_policy": "continuous",
        "sync_mode": "external_pps",
    },
    "onboard_tcxo": {
        "driver_ref": "tcxo_10mhz",
        "profile_id": "160m_10m_request_manual_clkin0",
        "clock_reference": "onboard_tcxo",
        "sysref_policy": "mts_only",
        "sync_mode": "free_run",
    },
}
CLOCK_DIAGNOSTIC_PROFILES = {
    "160m_10m_cont_manual_clkin2": ("external_10mhz", "continuous"),
    "160m_10m_request_manual_clkin2": ("external_10mhz", "mts_only"),
    "160m_10m_request_manual_clkin0": ("tcxo_10mhz", "mts_only"),
}
CLOCK_PROFILE_SYSREF_FREQUENCY_HZ = {
    "160m_10m_cont_manual_clkin2": 10_000_000,
    "160m_10m_request_manual_clkin2": 10_000_000,
    "160m_10m_request_manual_clkin0": 10_000_000,
}
CONFIGURE_UPDATE_FULL = "full"
CONFIGURE_UPDATE_CLOCK_PRESERVING = "clock_preserving"

OUTPUT_LOAD_PRODUCTION = "PRODUCTION"
OUTPUT_LOAD_ACTIVE = "ACTIVE"
OUTPUT_LOAD_RESTORE_REQUIRED = "RESTORE_REQUIRED"
OUTPUT_LOAD_FAULT_LATCHED = "FAULT_LATCHED"
RFDC_POWER_NORMAL = "NORMAL"
RFDC_POWER_DAC_SHUTDOWN = "DAC_SHUTDOWN"
RFDC_POWER_RESTORE_REQUIRED = "RESTORE_REQUIRED"
RFDC_POWER_FAULT_LATCHED = "FAULT_LATCHED"


def _extend_diagnostic_clock_profiles() -> None:
    manifest_path = os.environ.get("T510_CLOCK_DIAGNOSTIC_PROFILE_MANIFEST", "").strip()
    if not manifest_path:
        return
    try:
        manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"cannot load clock diagnostic clock profile manifest: {exc}") from exc
    for row in manifest.get("profiles", []):
        profile_id = str(row.get("profile_id", ""))
        if profile_id == "160m_5m_request_manual_clkin2" or (
            profile_id.startswith("160m_10m_request_clkin2_sdclkout3_phase_")
            or profile_id.startswith("160m_5m_request_clkin2_sdclkout3_phase_")
        ):
            CLOCK_DIAGNOSTIC_PROFILES[profile_id] = ("external_10mhz", "mts_only")
            CLOCK_PROFILE_SYSREF_FREQUENCY_HZ[profile_id] = int(row["sysref_frequency_hz"])


_extend_diagnostic_clock_profiles()
PL_SYSREF_CAPTURE_MIN_CORE_VERSION = 0x0001_0035
PL_SYSREF_CAPTURE_OBSERVATION_SECONDS = 0.050
# Final phase-eye-frozen route: the PL SYSREF input IOB has +3.809 ns
# setup and +0.830 ns hold slack.  Publish the smaller routed pin margin.
PL_SYSREF_INPUT_MARGIN_NS: float | None = 0.830


def _is_external_request_clock_profile(profile_id: str) -> bool:
    if profile_id in (
        "160m_10m_request_manual_clkin2",
        "160m_5m_request_manual_clkin2",
    ):
        return True
    for prefix in (
        "160m_10m_request_clkin2_sdclkout3_phase_",
        "160m_5m_request_clkin2_sdclkout3_phase_",
    ):
        suffix = profile_id.removeprefix(prefix)
        if suffix != profile_id and len(suffix) == 2 and suffix.isdigit():
            return int(suffix) < 32
    return False


class HelperError(RuntimeError):
    def __init__(self, code: str, message: str, *, exit_code: int, details: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = int(exit_code)
        self.details = details


def _write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    os.chmod(temporary, 0o644)
    temporary.replace(path)


def _default_ocb1_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "ocb1_override_state": OCB1_DYNAMIC,
        "ocb1_override_adc_mask": 0,
        "ocb1_transaction_id": None,
        "ocb1_transaction_valid": False,
        "ocb1_snapshot_sha256": None,
        "ocb1_current_sha256": None,
        "ocb1_restore_required": False,
        "fault": None,
        "updated_at_unix_ms": time.time_ns() // 1_000_000,
    }


def _load_ocb1_state() -> dict[str, Any]:
    try:
        value = json.loads(OCB1_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _default_ocb1_state()
    if not isinstance(value, dict) or int(value.get("schema_version", 0)) != 1:
        return {
            **_default_ocb1_state(),
            "ocb1_override_state": OCB1_RECONFIGURE_REQUIRED,
            "ocb1_restore_required": True,
            "fault": "INVALID_PERSISTED_OCB1_STATE",
        }
    return {**_default_ocb1_state(), **value}


def _persist_ocb1_state(value: dict[str, Any]) -> dict[str, Any]:
    state = {**_default_ocb1_state(), **value}
    state["updated_at_unix_ms"] = time.time_ns() // 1_000_000
    _write_json_atomic(OCB1_STATE_PATH, state)
    return state


def _invalidate_ocb1_state(reason: str) -> dict[str, Any]:
    previous = _load_ocb1_state()
    return _persist_ocb1_state(
        {
            **previous,
            "ocb1_override_state": OCB1_RECONFIGURE_REQUIRED,
            "ocb1_transaction_id": None,
            "ocb1_transaction_valid": False,
            "ocb1_restore_required": True,
            "invalid_reason": str(reason),
        }
    )


def _mark_ocb1_dynamic() -> dict[str, Any]:
    return _persist_ocb1_state(_default_ocb1_state())


def _default_clock_diagnostic_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "state": "PRODUCTION",
        "clock_transaction_id": None,
        "clock_transaction_valid": False,
        "profile_id": CLOCK_PRODUCTION_PROFILE,
        "profile_sha256": None,
        "clock_reference": "external_gpsdo",
        "sysref_policy": "continuous",
        "sample_rate_msps": None,
        "center_mhz": None,
        "restore_required": False,
        "invalid_reason": None,
        "fault": None,
        "updated_at_unix_ms": time.time_ns() // 1_000_000,
    }


def _load_clock_diagnostic_state() -> dict[str, Any]:
    try:
        value = json.loads(CLOCK_DIAGNOSTIC_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _default_clock_diagnostic_state()
    if not isinstance(value, dict) or int(value.get("schema_version", 0)) != 1:
        return {
            **_default_clock_diagnostic_state(),
            "state": "FAULT_LATCHED",
            "restore_required": True,
            "fault": "INVALID_PERSISTED_CLOCK_DIAGNOSTIC_STATE",
        }
    return {**_default_clock_diagnostic_state(), **value}


def _persist_clock_diagnostic_state(value: dict[str, Any]) -> dict[str, Any]:
    state = {**_default_clock_diagnostic_state(), **value}
    state["updated_at_unix_ms"] = time.time_ns() // 1_000_000
    _write_json_atomic(CLOCK_DIAGNOSTIC_STATE_PATH, state)
    return state


def _invalidate_clock_diagnostic_state(reason: str) -> dict[str, Any]:
    previous = _load_clock_diagnostic_state()
    if previous.get("state") == "PRODUCTION":
        return previous
    return _persist_clock_diagnostic_state(
        {
            **previous,
            "state": "RESTORE_REQUIRED",
            "clock_transaction_id": None,
            "clock_transaction_valid": False,
            "restore_required": True,
            "invalid_reason": str(reason),
        }
    )


def _production_clock_selection(body: dict[str, Any]) -> dict[str, str]:
    requested = str(body.get("clock_reference", "external_10mhz")).strip().lower()
    try:
        selection = CLOCK_PRODUCTION_REFERENCES[requested]
    except KeyError as exc:
        raise HelperError(
            "CLOCK_REFERENCE_INVALID",
            "clock_reference must be external_10mhz or onboard_tcxo",
            exit_code=EXIT_INVALID,
        ) from exc
    return {"api_reference": requested, **selection}


def _production_clock_readback_errors(
    selection: dict[str, str], live: dict[str, Any]
) -> list[str]:
    errors: list[str] = []
    if str(live.get("profile_id")) != selection["profile_id"]:
        errors.append("PROFILE_READBACK_MISMATCH")
    if str(live.get("clock_reference")) != selection["clock_reference"]:
        errors.append("REFERENCE_READBACK_MISMATCH")
    if str(live.get("sysref_policy")) != selection["sysref_policy"]:
        errors.append("SYSREF_POLICY_READBACK_MISMATCH")
    if int(live.get("pll1_lock", 0)) != 1:
        errors.append("PLL1_NOT_LOCKED")
    if int(live.get("pll2_lock", 0)) != 1:
        errors.append("PLL2_NOT_LOCKED")
    return errors


def _persist_hot_update_state(state: dict[str, Any]) -> dict[str, Any]:
    payload = {
        **state,
        "schema_version": 1,
        "updated_at_unix_ms": time.time_ns() // 1_000_000,
    }
    _write_json_atomic(HOT_UPDATE_STATE_PATH, payload)
    return payload


def _clock_preserving_preflight(selection: dict[str, str]) -> dict[str, Any]:
    """Prove the requested production clock is live without rewriting LMK.

    A request-mode SYSREF left asserted by an interrupted prior CONFIGURE is
    deasserted only after profile identity, selector GPIO and both PLL locks
    are verified.  LMK RESET and the profile register table are never written.
    """

    from python.t510_clock import (  # Imported only inside the hardware guard.
        LMK04828_PROFILE_SHA256,
        T510ClockController,
    )

    expected_profile = selection["profile_id"]
    expected_sha = str(LMK04828_PROFILE_SHA256.get(expected_profile, ""))
    if not expected_sha:
        raise HelperError(
            "HOT_UPDATE_CLOCK_PROFILE_UNSUPPORTED",
            f"clock-preserving update has no frozen SHA for {expected_profile}",
            exit_code=EXIT_STATE_CONFLICT,
        )

    clock = T510ClockController()
    before = dict(clock.read_status(include_registers=True))

    def errors(live: dict[str, Any]) -> list[str]:
        result = _production_clock_readback_errors(selection, live)
        if str(live.get("selected_ref", "")) != selection["driver_ref"]:
            result.append("DRIVER_REFERENCE_READBACK_MISMATCH")
        if str(live.get("profile_sha256", "")).lower() != expected_sha.lower():
            result.append("PROFILE_SHA_READBACK_MISMATCH")
        gpio = live.get("gpio", {})
        if not isinstance(gpio, dict):
            result.append("GPIO_READBACK_UNAVAILABLE")
        else:
            if int(gpio.get("reset", {}).get("value", -1)) != 0:
                result.append("LMK_RESET_NOT_DEASSERTED")
            expected_selector = (0, 0) if selection["driver_ref"] == "tcxo_10mhz" else (0, 1)
            actual_selector = (
                int(gpio.get("ref_select0", {}).get("value", -1)),
                int(gpio.get("ref_select1", {}).get("value", -1)),
            )
            if actual_selector != expected_selector:
                result.append(
                    "REFERENCE_SELECTOR_MISMATCH:"
                    f"expected={expected_selector}:actual={actual_selector}"
                )
        if live.get("errors"):
            result.append(f"CLOCK_READ_ERRORS:{live.get('errors')}")
        return result

    before_errors = errors(before)
    if before_errors:
        raise HelperError(
            "HOT_UPDATE_CLOCK_PREFLIGHT_FAILED",
            "live LMK identity/lock gate rejected clock-preserving update",
            exit_code=EXIT_STATE_CONFLICT,
            details={
                "errors": before_errors,
                "expected_profile_sha256": expected_sha,
                "live": before,
            },
        )

    sysref_deassert = None
    if (
        selection["sysref_policy"] == "mts_only"
        and int(before.get("sysref_request_gpio", 0)) != 0
    ):
        sysref_deassert = clock.set_sysref(
            False, mode=T510ClockController.SYSREF_REQUEST
        )
    after = dict(clock.read_status(include_registers=True))
    after_errors = errors(after)
    if int(after.get("sysref_request_gpio", -1)) != 0:
        after_errors.append("SYSREF_REQUEST_NOT_DEASSERTED")
    if after_errors:
        raise HelperError(
            "HOT_UPDATE_CLOCK_PREFLIGHT_FAILED",
            "LMK changed or lost lock while normalizing SYSREF before hot update",
            exit_code=EXIT_STATE_CONFLICT,
            details={
                "errors": after_errors,
                "expected_profile_sha256": expected_sha,
                "before": before,
                "after": after,
                "sysref_deassert": sysref_deassert,
            },
        )
    return {
        "expected_profile_sha256": expected_sha,
        "before": before,
        "sysref_deassert": sysref_deassert,
        "after": after,
        "lmk_reset_written": False,
        "profile_registers_written": False,
    }


def _mark_clock_production(
    selection: dict[str, str] | None = None,
    *,
    live: dict[str, Any] | None = None,
    sample_rate_msps: int | None = None,
    center_mhz: float | None = None,
) -> dict[str, Any]:
    state = _default_clock_diagnostic_state()
    if selection is not None:
        state.update(
            {
                "profile_id": selection["profile_id"],
                "clock_reference": selection["clock_reference"],
                "sysref_policy": selection["sysref_policy"],
                "sample_rate_msps": sample_rate_msps,
                "center_mhz": center_mhz,
            }
        )
    if live is not None:
        state["profile_sha256"] = live.get("profile_sha256")
    return _persist_clock_diagnostic_state(state)


def _default_output_load_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "state": OUTPUT_LOAD_PRODUCTION,
        "output_load_transaction_id": None,
        "transaction_valid": False,
        "consumed": False,
        "mode": None,
        "previous_mode": None,
        "sample_rate_msps": None,
        "mts_fingerprint": None,
        "restore_required": False,
        "invalid_reason": None,
        "fault": None,
        "updated_at_unix_ms": time.time_ns() // 1_000_000,
    }


def _load_output_load_state() -> dict[str, Any]:
    try:
        value = json.loads(OUTPUT_LOAD_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _default_output_load_state()
    if not isinstance(value, dict) or int(value.get("schema_version", 0)) != 1:
        return {
            **_default_output_load_state(),
            "state": OUTPUT_LOAD_FAULT_LATCHED,
            "restore_required": True,
            "fault": "INVALID_PERSISTED_OUTPUT_LOAD_STATE",
        }
    return {**_default_output_load_state(), **value}


def _persist_output_load_state(value: dict[str, Any]) -> dict[str, Any]:
    state = {**_default_output_load_state(), **value}
    state["updated_at_unix_ms"] = time.time_ns() // 1_000_000
    _write_json_atomic(OUTPUT_LOAD_STATE_PATH, state)
    return state


def _mark_output_load_production() -> dict[str, Any]:
    return _persist_output_load_state(_default_output_load_state())


def _invalidate_output_load_state(reason: str) -> dict[str, Any]:
    previous = _load_output_load_state()
    if previous.get("state") == OUTPUT_LOAD_PRODUCTION:
        return previous
    return _persist_output_load_state(
        {
            **previous,
            "state": OUTPUT_LOAD_RESTORE_REQUIRED,
            "output_load_transaction_id": None,
            "transaction_valid": False,
            "restore_required": True,
            "invalid_reason": str(reason),
        }
    )


def _default_rfdc_power_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "state": RFDC_POWER_NORMAL,
        "rfdc_power_transaction_id": None,
        "transaction_valid": False,
        "consumed": False,
        "restore_required": False,
        "invalid_reason": None,
        "fault": None,
        "updated_at_unix_ms": time.time_ns() // 1_000_000,
    }


def _load_rfdc_power_state() -> dict[str, Any]:
    try:
        value = json.loads(RFDC_POWER_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _default_rfdc_power_state()
    if not isinstance(value, dict) or int(value.get("schema_version", 0)) != 1:
        return {
            **_default_rfdc_power_state(),
            "state": RFDC_POWER_FAULT_LATCHED,
            "restore_required": True,
            "fault": "INVALID_PERSISTED_RFDC_POWER_STATE",
        }
    return {**_default_rfdc_power_state(), **value}


def _persist_rfdc_power_state(value: dict[str, Any]) -> dict[str, Any]:
    state = {**_default_rfdc_power_state(), **value}
    state["updated_at_unix_ms"] = time.time_ns() // 1_000_000
    _write_json_atomic(RFDC_POWER_STATE_PATH, state)
    return state


def _mark_rfdc_power_normal() -> dict[str, Any]:
    return _persist_rfdc_power_state(_default_rfdc_power_state())


def _invalidate_rfdc_power_state(reason: str) -> dict[str, Any]:
    previous = _load_rfdc_power_state()
    if previous.get("state") == RFDC_POWER_NORMAL:
        return previous
    return _persist_rfdc_power_state(
        {
            **previous,
            "state": RFDC_POWER_RESTORE_REQUIRED,
            "rfdc_power_transaction_id": None,
            "transaction_valid": False,
            "restore_required": True,
            "invalid_reason": str(reason),
        }
    )


@contextlib.contextmanager
def _agent_hardware_guard():
    # Separate from the watchdog's configure lock: ordinary reads/START must not
    # prevent it refreshing the reference health while Python attaches to PYNQ.
    descriptor = os.open(HARDWARE_LOCK_PATH, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o644)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise HelperError('HARDWARE_BUSY', 'another helper owns the hardware', exit_code=EXIT_STATE_CONFLICT)
        yield
    finally:
        os.close(descriptor)


@contextlib.contextmanager
def _configure_hardware_guard(enabled: bool):
    """Keep the resident watchdog away from PL/SPI while CONFIGURE owns them."""

    if not enabled:
        yield
        return
    descriptor = os.open(
        CONFIGURE_LOCK_PATH,
        os.O_CREAT | os.O_RDWR | os.O_CLOEXEC,
        0o644,
    )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _load_control() -> None:
    global DacChannelConfig, FlowDestination, RfdcCenterConflict, FEngineConfig, FEngineController

    if all(
        value is not None
        for value in (
            DacChannelConfig,
            FlowDestination,
            RfdcCenterConflict,
            FEngineConfig,
            FEngineController,
        )
    ):
        return

    from python import t510_control

    if DacChannelConfig is None:
        DacChannelConfig = t510_control.DacChannelConfig
    if FlowDestination is None:
        FlowDestination = t510_control.FlowDestination
    if RfdcCenterConflict is None:
        RfdcCenterConflict = t510_control.RfdcCenterConflict
    if FEngineConfig is None:
        FEngineConfig = t510_control.FEngineConfig
    if FEngineController is None:
        FEngineController = t510_control.FEngineController


def _read_request() -> dict[str, Any]:
    try:
        value = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        raise HelperError(
            "INVALID_HELPER_REQUEST",
            f"stdin is not valid JSON: {exc}",
            exit_code=EXIT_INVALID,
        ) from exc
    if not isinstance(value, dict):
        raise HelperError(
            "INVALID_HELPER_REQUEST",
            "stdin JSON must be an object",
            exit_code=EXIT_INVALID,
        )
    return value


def _bitstream(request: dict[str, Any]) -> dict[str, Any]:
    value = request.get("bitstream")
    if not isinstance(value, dict):
        raise HelperError(
            "INVALID_HELPER_REQUEST",
            "bitstream proof is required",
            exit_code=EXIT_INVALID,
        )
    required = ("id", "path", "sha256", "core_version")
    missing = [key for key in required if key not in value]
    if missing:
        raise HelperError(
            "INVALID_HELPER_REQUEST",
            f"bitstream proof is missing: {', '.join(missing)}",
            exit_code=EXIT_INVALID,
        )
    return value


def _body(request: dict[str, Any]) -> dict[str, Any]:
    value = request.get("request", {})
    if not isinstance(value, dict):
        raise HelperError(
            "INVALID_HELPER_REQUEST",
            "request field must be an object",
            exit_code=EXIT_INVALID,
        )
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha1(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_fpga_manager_state() -> str:
    try:
        return FPGA_MANAGER_STATE_PATH.read_text(encoding="ascii").strip().lower()
    except OSError as exc:
        raise HelperError(
            "FPGA_STATE_UNAVAILABLE",
            "cannot read the FPGA manager state without accessing PL MMIO",
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={
                "path": str(FPGA_MANAGER_STATE_PATH),
                "reason": str(exc),
            },
        ) from exc


def _read_pynq_global_pl_state() -> dict[str, Any] | None:
    try:
        from pynq.pl_server import global_state as pynq_global_state
    except ImportError as exc:
        raise HelperError(
            "PYNQ_STATE_UNAVAILABLE",
            "cannot import the PYNQ global PL state reader",
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"reason": str(exc)},
        ) from exc

    state_path = Path(pynq_global_state.STATE_DIR) / "global_pl_state.json"
    if not state_path.is_file():
        return None
    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HelperError(
            "PYNQ_STATE_UNAVAILABLE",
            "cannot read the PYNQ global PL state safely",
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"path": str(state_path), "reason": str(exc)},
        ) from exc
    if not isinstance(value, dict):
        raise HelperError(
            "PYNQ_STATE_UNAVAILABLE",
            "the PYNQ global PL state is not a JSON object",
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"path": str(state_path)},
        )
    return value


def _pynq_global_state_path() -> Path:
    try:
        from pynq.pl_server import global_state as pynq_global_state
    except ImportError as exc:
        raise HelperError(
            "PYNQ_STATE_UNAVAILABLE",
            "cannot import the PYNQ global PL state writer",
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"reason": str(exc)},
        ) from exc
    return Path(pynq_global_state.STATE_DIR) / "global_pl_state.json"


def _record_active_bitstream_state(path: Path) -> None:
    """Record a bitstream only after the hardware configure transaction passes.

    The T510 image uses PYNQ's XRT device backend.  That backend downloads the
    bitstream but, unlike the embedded-device backend, does not update
    ``global_pl_state.json``.  Preserve PYNQ's other state fields while
    recording an immutable resolved path and the bytes that were just
    downloaded.  Later one-shot helpers still independently hash the catalog
    file before allowing MMIO.
    """
    state_path = _pynq_global_state_path()
    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        value = {}
    except (OSError, json.JSONDecodeError) as exc:
        raise HelperError(
            "PYNQ_STATE_UNAVAILABLE",
            "cannot update the PYNQ global PL state after configure",
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"path": str(state_path), "reason": str(exc)},
        ) from exc
    if not isinstance(value, dict):
        raise HelperError(
            "PYNQ_STATE_UNAVAILABLE",
            "the PYNQ global PL state is not a JSON object",
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"path": str(state_path)},
        )

    try:
        resolved = path.resolve(strict=True)
        active_sha1 = _sha1(resolved)
    except OSError as exc:
        raise HelperError(
            "BITSTREAM_PROOF_FAILED",
            "cannot hash the downloaded bitstream while recording PYNQ state",
            exit_code=EXIT_BITSTREAM_PROOF,
            details={"path": str(path), "reason": str(exc)},
        ) from exc

    value["bitfile_name"] = str(resolved)
    value["bitfile_hash"] = active_sha1
    value["timestamp"] = time.strftime("%Y/%m/%d %H:%M:%S %z")
    value.setdefault("active_name", "T510")
    value.setdefault("shutdown_ips", {})
    value.setdefault("psddr", {})

    temporary = state_path.with_name(f".{state_path.name}.tmp")
    try:
        temporary.write_text(
            json.dumps(value, sort_keys=True, separators=(",", ":")),
            encoding="utf-8",
        )
        temporary.replace(state_path)
    except OSError as exc:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise HelperError(
            "PYNQ_STATE_UNAVAILABLE",
            "cannot commit the PYNQ global PL state after configure",
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"path": str(state_path), "reason": str(exc)},
        ) from exc


def _require_active_bitstream(bitstream: dict[str, Any], path: Path) -> None:
    state = _read_fpga_manager_state()
    if state != "operating":
        raise HelperError(
            "PL_NOT_CONFIGURED",
            "the PL is not configured; call POST /api/v2/configure before any hardware API",
            exit_code=EXIT_STATE_CONFLICT,
            details={
                "fpga_manager_state": state,
                "required_action": "configure",
            },
        )

    active = _read_pynq_global_pl_state()
    if active is None:
        raise HelperError(
            "PL_NOT_CONFIGURED",
            "PYNQ has no active bitstream for this boot; call POST /api/v2/configure",
            exit_code=EXIT_STATE_CONFLICT,
            details={
                "fpga_manager_state": state,
                "required_action": "configure",
            },
        )

    expected_path = path.resolve()
    active_name = str(active.get("bitfile_name", "")).strip()
    try:
        active_path = Path(active_name).resolve() if active_name else None
    except OSError:
        active_path = None
    stored_hash = str(active.get("bitfile_hash", "")).strip().lower()
    actual_hash = _sha1(expected_path)
    # PYNQ may retain the path used by an earlier download when the same
    # immutable bitstream is downloaded through a release-directory alias.
    # The active content hash is the hardware identity; the path is diagnostic
    # provenance and must not force a redundant configure when the bytes match.
    if stored_hash != actual_hash:
        raise HelperError(
            "ACTIVE_BITSTREAM_MISMATCH",
            "the active PYNQ bitstream does not match the Agent catalog; configure is required",
            exit_code=EXIT_STATE_CONFLICT,
            details={
                "bitstream_id": bitstream["id"],
                "expected_path": str(expected_path),
                "active_path": str(active_path) if active_path is not None else active_name,
                "expected_sha1": actual_hash,
                "active_sha1": stored_hash,
                "required_action": "configure",
            },
        )


def _verify_bitstream(value: dict[str, Any], *, hash_file: bool) -> Path:
    path = Path(str(value["path"]))
    if not path.is_absolute():
        raise HelperError(
            "BITSTREAM_PROOF_FAILED",
            "catalog bitstream path must be absolute",
            exit_code=EXIT_BITSTREAM_PROOF,
        )
    if not path.is_file():
        raise HelperError(
            "HARDWARE_UNAVAILABLE",
            f"bitstream file is unavailable: {path}",
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
        )
    if hash_file:
        actual = _sha256(path)
        expected = str(value["sha256"]).lower()
        if actual != expected:
            raise HelperError(
                "BITSTREAM_PROOF_FAILED",
                "bitstream SHA256 does not match the catalog proof",
                exit_code=EXIT_BITSTREAM_PROOF,
                details={"expected": expected, "actual": actual},
            )
    return path


# Enabled only in the supervised science worker. No model values are cached.
_CONTROLLER_CACHE_ENABLED = False
_CACHED_CONTROLLER = None

def _controller(request: dict[str, Any], *, download: bool = False) -> FEngineController:
    bitstream = _bitstream(request)
    path = _verify_bitstream(bitstream, hash_file=download)
    if not download:
        _require_active_bitstream(bitstream, path)
    _load_control()
    assert FEngineController is not None
    expected = int(str(bitstream["core_version"]), 0)
    global _CACHED_CONTROLLER
    hwh = path.with_suffix('.hwh')
    hwh_identity = (hwh.stat().st_ino, hwh.stat().st_size, hwh.stat().st_mtime_ns) if hwh.exists() else None
    identity = (str(path.resolve()), bitstream['sha256'], expected, hwh_identity)
    if _CONTROLLER_CACHE_ENABLED and not download and _CACHED_CONTROLLER is not None and _CACHED_CONTROLLER[0] == identity:
        controller = _CACHED_CONTROLLER[1]
    else:
        _CACHED_CONTROLLER = None
        controller = FEngineController(path, expected_core_version=expected)
        controller.connect(download=download)
        if _CONTROLLER_CACHE_ENABLED and not download:
            _CACHED_CONTROLLER = (identity, controller)
    status = controller.require_core().read_status()
    actual = int(status.get("core_version", 0))
    if actual != expected:
        _CACHED_CONTROLLER = None
        raise HelperError(
            "CORE_VERSION_MISMATCH",
            f"expected core 0x{expected:08x}, read 0x{actual:08x}",
            exit_code=EXIT_STATE_CONFLICT,
        )
    return controller


def _expected_board(controller: FEngineController, body: dict[str, Any]) -> int:
    expected = int(body["expected_board_id"])
    actual = int(controller.require_core().read_status().get("board_id", -1))
    if actual != expected:
        raise HelperError(
            "BOARD_ID_MISMATCH",
            f"expected board_id {expected}, hardware reports {actual}",
            exit_code=EXIT_STATE_CONFLICT,
            details={"expected_board_id": expected, "actual_board_id": actual},
        )
    return actual


def _profile_name(status: dict[str, Any]) -> dict[str, Any]:
    sample_rate_code = int(status.get("science_sample_rate_mode", 0))
    output_code = int(status.get("science_output_mode", 0))
    output_name = str(status.get("science_output_mode_name", "")).strip().lower()
    return {
        "sample_rate_msps": int(
            status.get("science_sample_rate_msps", {1: 160, 2: 320}.get(sample_rate_code, 0))
        )
        or None,
        "mode": {
            "time_only": "time_only",
            "spec_only": "spec_only",
            "time_spec": "time_spec",
        }.get(output_name, {1: "time_only", 2: "spec_only", 3: "time_spec"}.get(output_code, "unknown")),
        "sample_rate_code": sample_rate_code,
        "output_mode_code": output_code,
    }


def _mts_summary(core: Any, *, core_version: str) -> dict[str, Any]:
    sync = getattr(core, "rfdc_sync_status", {})
    mts = sync.get("mts", {}) if isinstance(sync, dict) else {}

    def one(kind: str) -> dict[str, Any]:
        config = mts.get(f"{kind}_config", {}) if isinstance(mts, dict) else {}
        if not isinstance(config, dict):
            config = {}
        tiles = int(config.get("tiles", 0))
        latency = [int(value) for value in config.get("latency", [])]
        offset = [int(value) for value in config.get("offset", [])]
        active_latency = [
            latency[tile]
            for tile in range(min(4, len(latency)))
            if tiles & (1 << tile)
        ]
        return {
            "target_latency": (
                int(config["target_latency"]) if "target_latency" in config else None
            ),
            "measured_latency": latency or None,
            "active_measured_latency": active_latency or None,
            "offset": offset or None,
            "tiles": tiles or None,
            "ref_tile": int(config["ref_tile"]) if "ref_tile" in config else None,
        }

    result = {
        "captured_at_unix_ms": time.time_ns() // 1_000_000,
        "core_version": core_version,
        "available": bool(mts),
        "adc": one("adc"),
        "dac": one("dac"),
    }
    return result


def _persist_mts_summary(summary: dict[str, Any]) -> None:
    temporary = MTS_STATE_PATH.with_suffix(".tmp")
    try:
        temporary.write_text(
            json.dumps(summary, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        temporary.replace(MTS_STATE_PATH)
    except OSError:
        # The configure response still carries the live result.  A read-only
        # /run only makes later one-shot status calls report unavailable.
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _load_mts_summary(*, core_version: str) -> dict[str, Any] | None:
    try:
        value = json.loads(MTS_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict) or value.get("core_version") != core_version:
        return None
    return value


def _reference_watchdog_status() -> dict[str, Any]:
    captured_at = time.time_ns() // 1_000_000
    try:
        value = json.loads(
            REFERENCE_WATCHDOG_STATE_PATH.read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "available": False,
            "healthy": False,
            "stale": True,
            "error": f"{type(exc).__name__}: {exc}",
            "path": str(REFERENCE_WATCHDOG_STATE_PATH),
        }
    if not isinstance(value, dict):
        return {
            "available": False,
            "healthy": False,
            "stale": True,
            "error": "watchdog state is not a JSON object",
            "path": str(REFERENCE_WATCHDOG_STATE_PATH),
        }
    updated_at = int(value.get("updated_at_unix_ms", 0))
    age_ms = max(captured_at - updated_at, 0) if updated_at > 0 else None
    stale = age_ms is None or age_ms > REFERENCE_WATCHDOG_MAX_AGE_MS
    return {
        **value,
        "available": True,
        "age_ms": age_ms,
        "stale": stale,
        "healthy": bool(value.get("healthy", False)) and not stale,
        "path": str(REFERENCE_WATCHDOG_STATE_PATH),
    }


def _board_temperature_c() -> float | None:
    telemetry = read_ams_snapshot()
    values = [float(value) for value in telemetry.get("temperatures_c", {}).values()]
    return max(values) if values else None


def _calibration_snapshot(controller: FEngineController) -> dict[str, Any]:
    core = controller.require_core()
    if not hasattr(core, "read_adc_calibration_status"):
        return {
            "supported": False,
            "frozen_adc_mask": 0,
            "requested_freeze_mask": 0,
            "software_owned_mask": 0,
            "channels": [],
            "coefficient_sha256": {},
            "error": "RFDC calibration API is unavailable in this helper build",
            "temperature_c": _board_temperature_c(),
        }
    result = dict(core.read_adc_calibration_status(require=False))
    result["temperature_c"] = _board_temperature_c()
    result["captured_at_unix_ms"] = time.time_ns() // 1_000_000
    return result


def _ocb1_status_snapshot(controller: FEngineController) -> dict[str, Any]:
    state = _load_ocb1_state()
    calibration = controller.require_core().read_adc_calibration_status(require=False)
    current_hash = calibration.get("coefficient_sha256", {}).get("ocb1")
    expected_hash = state.get("ocb1_snapshot_sha256")
    active = state.get("ocb1_override_state") == OCB1_OVERRIDE_ACTIVE
    integrity_ok = bool(
        not active
        or (
            state.get("ocb1_transaction_valid")
            and int(state.get("ocb1_override_adc_mask", 0)) == 0xFF
            and current_hash is not None
            and current_hash == expected_hash
            and int(calibration.get("frozen_adc_mask", -1)) == 0
        )
    )
    channels = []
    for row in calibration.get("channels", []):
        diagnostics = dict(row.get("ocb1_diagnostics", {}))
        channels.append(
            {
                "adc": row.get("adc"),
                "tile": row.get("tile"),
                "block": row.get("block"),
                **diagnostics,
            }
        )
    return {
        **state,
        "ocb1_current_sha256": current_hash,
        "ocb1_integrity_ok": integrity_ok,
        "frozen_adc_mask": int(calibration.get("frozen_adc_mask", 0)),
        "channels": channels,
        "calibration_supported": bool(calibration.get("supported", False)),
        "calibration_error": calibration.get("error"),
    }


def _require_ocb1_start_authorization(
    controller: FEngineController, body: dict[str, Any]
) -> dict[str, Any]:
    status = _ocb1_status_snapshot(controller)
    state = str(status.get("ocb1_override_state", OCB1_RECONFIGURE_REQUIRED))
    requested = body.get("ocb1_transaction_id")
    if state == OCB1_DYNAMIC:
        if requested not in (None, ""):
            raise HelperError(
                "OCB1_TRANSACTION_UNEXPECTED",
                "ocb1_transaction_id is only valid while an OCB1 override is active",
                exit_code=EXIT_STATE_CONFLICT,
                details={"ocb1": status},
            )
        return status
    if state != OCB1_OVERRIDE_ACTIVE:
        raise HelperError(
            "OCB1_RECONFIGURE_REQUIRED",
            "a complete CONFIGURE/MTS is required before START",
            exit_code=EXIT_STATE_CONFLICT,
            details={"ocb1": status},
        )
    if not bool(status.get("ocb1_integrity_ok")):
        raise HelperError(
            "OCB1_OVERRIDE_INTEGRITY_FAILED",
            "OCB1 snapshot state or coefficient readback changed",
            exit_code=EXIT_STATE_CONFLICT,
            details={"ocb1": status},
        )
    if not requested or str(requested) != str(status.get("ocb1_transaction_id")):
        raise HelperError(
            "OCB1_TRANSACTION_REQUIRED",
            "START requires the matching active ocb1_transaction_id",
            exit_code=EXIT_STATE_CONFLICT,
            details={"ocb1": status},
        )
    return status


def _clock_diagnostic_status_snapshot(
    controller: FEngineController, *, include_registers: bool = True
) -> dict[str, Any]:
    state = _load_clock_diagnostic_state()
    core = controller.require_core()
    try:
        live = dict(
            core.read_lmk_status(
                include_registers=bool(include_registers)
            )
        )
    except Exception as exc:  # noqa: BLE001 - status must retain the failure
        live = {
            "configured": False,
            "errors": [f"{type(exc).__name__}: {exc}"],
        }
    active = state.get("state") == "ACTIVE"
    integrity_errors: list[str] = []
    capture = _read_sysref_capture_evidence(core)
    if active:
        for name in ("profile_id", "profile_sha256", "sysref_policy"):
            if str(live.get(name, "")) != str(state.get(name, "")):
                integrity_errors.append(
                    f"{name}:expected={state.get(name)!r}:actual={live.get(name)!r}"
                )
        expected_reference = str(state.get("clock_reference", ""))
        if str(live.get("clock_reference", "")) != expected_reference:
            integrity_errors.append(
                "clock_reference:"
                f"expected={expected_reference!r}:actual={live.get('clock_reference')!r}"
            )
        if int(live.get("pll1_lock", 0)) != 1:
            integrity_errors.append("PLL1_NOT_LOCKED")
        if int(live.get("pll2_lock", 0)) != 1:
            integrity_errors.append("PLL2_NOT_LOCKED")
        if str(state.get("sysref_policy")) == "mts_only":
            if int(live.get("sysref_request_gpio", -1)) != 0:
                integrity_errors.append("SYSREF_REQUEST_GPIO_NOT_LOW")
            if bool(live.get("sysref_output_expected_on", True)):
                integrity_errors.append("SYSREF_OUTPUT_STILL_EXPECTED_ON")
            if capture.get("supported") and bool(capture.get("running")):
                integrity_errors.append("PHYSICAL_SYSREF_CAPTURE_STILL_RUNNING")
        elif str(state.get("sysref_policy")) == "continuous":
            if capture.get("supported") and not bool(capture.get("running")):
                integrity_errors.append("PHYSICAL_SYSREF_CAPTURE_NOT_RUNNING")
    return {
        **state,
        "live": {**live, "sysref_capture": capture},
        "integrity_ok": not integrity_errors,
        "integrity_errors": integrity_errors,
    }


def _require_clock_start_authorization(
    controller: FEngineController, body: dict[str, Any]
) -> dict[str, Any]:
    status = _clock_diagnostic_status_snapshot(controller, include_registers=False)
    state = str(status.get("state", "FAULT_LATCHED"))
    requested = body.get("clock_transaction_id")
    if state == "PRODUCTION":
        if requested not in (None, ""):
            raise HelperError(
                "CLOCK_TRANSACTION_UNEXPECTED",
                "clock_transaction_id is only valid while a diagnostic profile is active",
                exit_code=EXIT_STATE_CONFLICT,
                details={"clock_diagnostic": status},
            )
        return status
    if state != "ACTIVE" or not bool(status.get("clock_transaction_valid")):
        raise HelperError(
            "CLOCK_RESTORE_REQUIRED",
            "the production clock profile must be restored before START",
            exit_code=EXIT_STATE_CONFLICT,
            details={"clock_diagnostic": status},
        )
    if not bool(status.get("integrity_ok")):
        raise HelperError(
            "CLOCK_DIAGNOSTIC_INTEGRITY_FAILED",
            "the active diagnostic clock profile, SYSREF state, or PLL lock changed",
            exit_code=EXIT_STATE_CONFLICT,
            details={"clock_diagnostic": status},
        )
    if not requested or str(requested) != str(status.get("clock_transaction_id")):
        raise HelperError(
            "CLOCK_TRANSACTION_REQUIRED",
            "START requires the matching active clock_transaction_id",
            exit_code=EXIT_STATE_CONFLICT,
            details={"clock_diagnostic": status},
        )
    return status


def _require_reference_watchdog_ready(bitstream: dict[str, Any]) -> dict[str, Any]:
    watchdog = _reference_watchdog_status()
    expected_sha1 = _sha1(Path(str(bitstream["path"])).resolve())
    errors: list[str] = []
    if not bool(watchdog.get("available", False)):
        errors.append("STATE_UNAVAILABLE")
    if bool(watchdog.get("stale", True)):
        errors.append("STATE_STALE")
    if not bool(watchdog.get("healthy", False)):
        errors.append("NOT_HEALTHY")
    if bool(watchdog.get("fault_latched", False)):
        errors.append("FAULT_LATCHED")
    lock_status = (
        dict(watchdog["lock_status"])
        if isinstance(watchdog.get("lock_status"), dict)
        else {}
    )
    if int(lock_status.get("pll1_lock", 0)) != 1:
        errors.append("PLL1_NOT_LOCKED")
    if int(lock_status.get("pll2_lock", 0)) != 1:
        errors.append("PLL2_NOT_LOCKED")
    if str(watchdog.get("active_bitstream_sha1", "")).lower() != expected_sha1:
        errors.append("BITSTREAM_IDENTITY_MISMATCH")
    if errors:
        raise HelperError(
            "REFERENCE_WATCHDOG_NOT_READY",
            "the resident LMK reference watchdog is not ready; START/ARM is blocked",
            exit_code=EXIT_STATE_CONFLICT,
            details={
                "errors": errors,
                "watchdog": watchdog,
                "required_action": (
                    "restore external 10 MHz and run a fresh CONFIGURE/MTS"
                ),
            },
        )
    return watchdog


def _read_sysref_capture_evidence(
    core: Any,
    first_status: dict[str, Any] | None = None,
    *,
    interval_seconds: float = PL_SYSREF_CAPTURE_OBSERVATION_SECONDS,
) -> dict[str, Any]:
    """Prove physical SYSREF activity from all three v35 capture domains."""
    status = dict(first_status if first_status is not None else core.read_status())
    supported = int(status.get("core_version", 0)) >= PL_SYSREF_CAPTURE_MIN_CORE_VERSION

    def counts(value: dict[str, Any]) -> dict[str, int]:
        return {
            "pl_160mhz": int(value.get("sysref_pl_edge_count", 0)),
            "adc_80mhz": int(value.get("sysref_adc_edge_count", 0)),
            "dac_80mhz": int(value.get("sysref_dac_edge_count", 0)),
        }

    before = counts(status)
    after = dict(before)
    deltas = {name: 0 for name in before}
    error = None
    observed_seconds = float(interval_seconds)
    if supported:
        try:
            observation_started = time.monotonic()
            time.sleep(max(float(interval_seconds), 0.0))
            second = core.read_status()
            observed_seconds = time.monotonic() - observation_started
            after = counts(second)
            deltas = {
                name: (int(after[name]) - int(before[name])) & 0xFFFF_FFFF
                for name in before
            }
        except Exception as exc:  # noqa: BLE001 - retain the diagnostic failure
            error = f"{type(exc).__name__}: {exc}"
    return {
        "supported": supported,
        "counts": after,
        "count_deltas": deltas,
        "running": bool(supported and error is None and all(value > 0 for value in deltas.values())),
        "observation_seconds": observed_seconds,
        "observation_error": error,
        "capture_levels": {
            "pl_160mhz": int(status.get("sysref_pl_capture_level", 0)),
            "adc_80mhz": int(status.get("sysref_adc_capture_level", 0)),
            "dac_80mhz": int(status.get("sysref_dac_capture_level", 0)),
        },
    }


def _status_snapshot(controller: FEngineController) -> dict[str, Any]:
    core = controller.require_core()
    status = core.read_status()
    core_version = f"0x{int(status.get('core_version', 0)):08x}"
    digital_scaling = None
    if int(status.get("core_version", 0)) in (0x00010036, 0x00010038, 0x00010039, 0x0001003b):
        try:
            digital_scaling = core.read_digital_scaling(require=False)
        except Exception as exc:
            digital_scaling = {"ok": False, "errors": [f"{type(exc).__name__}: {exc}"]}
    from python import t510_spec_quant
    quant = t510_spec_quant.read(core.ctrl) if int(status.get('core_version',0))==0x1003b else {}
    live_mts = _mts_summary(core, core_version=core_version)
    mts = (
        live_mts
        if live_mts.get("available")
        else (_load_mts_summary(core_version=core_version) or live_mts)
    )
    try:
        clock = core.read_lmk_status(include_registers=False)
    except Exception as exc:
        clock = {
            "profile_id": "unavailable",
            "sysref_mode": "unavailable",
            "configured": False,
            "error": f"{type(exc).__name__}: {exc}",
        }
    # ``status`` was captured before the comparatively slow RFDC/LMK
    # readbacks above.  Using it as the first counter sample makes the nominal
    # 50 ms observation include that unrelated latency and over-reports the
    # physical SYSREF frequency.  Take a fresh pair here so the published
    # interval and counter delta describe the same observation window.
    capture = _read_sysref_capture_evidence(core)
    scheduled_sync = (
        core.read_scheduled_sync_status()
        if hasattr(core, "read_scheduled_sync_status")
        else None
    )
    mixers = core.read_rfdc_mixer_frequencies()
    try:
        rfdc_contract = (
            core.read_rfdc_contract(require=False)
            if hasattr(core, "read_rfdc_contract")
            else {"ok": False, "errors": ["current RFDC contract readback unavailable"]}
        )
    except Exception as exc:
        rfdc_contract = {
            "ok": False,
            "errors": [f"{type(exc).__name__}: {exc}"],
        }
    calibration = _calibration_snapshot(controller)
    ocb1 = _ocb1_status_snapshot(controller)
    clock_transaction = _load_clock_diagnostic_state()
    try:
        tile_power = core.read_rfdc_tile_power_status()
    except Exception as exc:
        tile_power = {
            "supported": False,
            "error": f"{type(exc).__name__}:{exc}",
            "adc_enabled_mask": None,
            "dac_enabled_mask": None,
            "adc_tiles": [],
            "dac_tiles": [],
        }
    adc_centers = [
        -float(item["frequency_mhz"])
        for item in mixers.get("mixers", [])
        if item.get("kind") == "adc" and float(item.get("frequency_mhz", 0.0)) < 0.0
    ]
    dac_centers = [
        float(item["frequency_mhz"])
        for item in mixers.get("mixers", [])
        if item.get("kind") == "dac" and float(item.get("frequency_mhz", 0.0)) > 0.0
    ]
    center_mhz = None
    if len(adc_centers) == 8 and max(adc_centers) - min(adc_centers) < 1e-6:
        center_mhz = sum(adc_centers) / len(adc_centers)
    tx_flags = int(status.get("tx_link_status_flags", 0))
    mux_locked = bool(status.get("tx_cmac_source_mux_locked", 0))
    mux_source = int(status.get("tx_cmac_mux_selected_source", 0))
    time_fifo_full = bool(status.get("tx_time_live_bridge_fifo_full", 0))
    downstream_ready = bool(status.get("rfdc_downstream_ready", 0))
    streaming = bool(status.get("streaming", 0))
    stale_science_frame = (
        not streaming and mux_locked and mux_source in (1, 2)
    )
    return {
        "captured_at_unix_ms": time.time_ns() // 1_000_000,
        "core_version": core_version,
        "digital_scaling": digital_scaling,
        "spec_output_configuration": {
            "evidence": "hardware_register_readback",
            "scale_id": status.get("scale_id"),
            "scale_mode": status.get("scale_mode"),
            **quant,
            "fft_shift": status.get("pfb_fft_shift"),
            "actual_packet_identity_observed": False,
        },
        "gain": _gain_snapshot(controller, scaling=digital_scaling) if int(status.get('core_version', 0)) in (0x00010038, 0x00010039, 0x0001003b) else None,
        "correction": _correction_snapshot(controller) if int(status.get('core_version', 0)) in (0x00010038, 0x00010039, 0x0001003b) else None,
        "board_id": int(status.get("board_id", 0)),
        "streaming": streaming,
        "error_flags": int(status.get("error_flags", 0)),
        "rf_workpoints": __import__('python.t510_rf_workpoints', fromlist=['centers']).centers(mixers),
        "profile": {
            **_profile_name(status),
            "center_mhz": center_mhz,
            "aa100_active": bool(status.get("science_antialias_100m_active", 0)),
            "display_name": (
                "160 MS/s（约128 MHz可用科学带宽）"
                if int(status.get("science_sample_rate_msps", 160)) == 160
                else "320 MS/s（约256 MHz可用科学带宽）"
            ),
        },
        "clock": {
            "profile_id": clock.get("profile_id"),
            "profile_sha256": clock.get("profile_sha256"),
            "sysref_mode": clock.get("sysref_mode"),
            "sysref_policy": clock.get("sysref_policy"),
            "selected_ref": clock.get("selected_ref"),
            "clock_reference": clock.get("clock_reference"),
            "lmk_clkin": clock.get("lmk_clkin"),
            "sysref_request_gpio": clock.get("sysref_request_gpio"),
            "sysref_output_expected_on": clock.get(
                "sysref_output_expected_on"
            ),
            "sysref_frequency_hz": clock.get(
                "sysref_frequency_hz",
                CLOCK_PROFILE_SYSREF_FREQUENCY_HZ.get(str(clock.get("profile_id", ""))),
            ),
            "sysref_capture_counts": capture["counts"],
            "sysref_capture_count_deltas": capture["count_deltas"],
            "sysref_capture_running": capture["running"],
            "sysref_capture_supported": capture["supported"],
            "sysref_capture_observation_seconds": capture["observation_seconds"],
            "sysref_capture_observation_error": capture["observation_error"],
            "sysref_capture_levels": capture["capture_levels"],
            "pl_sysref_delay_ps": clock.get("pl_sysref_delay_ps"),
            "pl_sysref_input_margin_ns": PL_SYSREF_INPUT_MARGIN_NS,
            "pll1_lock": int(clock.get("pll1_lock", 0)),
            "pll2_lock": int(clock.get("pll2_lock", 0)),
            "configured": bool(clock.get("configured", False)),
            "errors": clock.get("errors", []),
            "transaction": clock_transaction,
        },
        "rfdc": {
            "adc_analog_sample_rate_hz": int(
                status.get("rfdc_adc_analog_sample_rate_hz", 3_840_000_000)
            ),
            "dac_analog_sample_rate_hz": int(
                status.get("rfdc_dac_analog_sample_rate_hz", 3_840_000_000)
            ),
            "complex_sample_rate_hz": int(
                status.get("rfdc_complex_sample_rate_hz", 320_000_000)
            ),
            "adc_decimation": int(status.get("rfdc_adc_decimation", 12)),
            "dac_interpolation": int(status.get("rfdc_dac_interpolation", 12)),
            "adc_axis_rate_hz": int(status.get("rfdc_adc_axis_rate_hz", 80_000_000)),
            "dac_axis_rate_hz": int(status.get("rfdc_dac_axis_rate_hz", 80_000_000)),
            "active_mask": int(status.get("rfdc_active_mask", 0)),
            "current_valid_mask": int(status.get("rfdc_current_valid_mask", 0)),
            "seen_valid_mask": int(status.get("rfdc_seen_valid_mask", 0)),
            "status_flags": int(status.get("rfdc_status_flags", 0)),
            "readback": rfdc_contract,
            "calibration": calibration,
            "ocb1": ocb1,
            "power": {
                **_load_rfdc_power_state(),
                "live": tile_power,
            },
        },
        "mts": mts,
        "halfband": {
            "active": bool(status.get("science_antialias_100m_active", 0)),
            "primed": bool(status.get("science_antialias_100m_primed", 0)),
            "taps": int(status.get("science_antialias_taps", 0)),
            "coefficient_id": f"0x{int(status.get('science_antialias_coeff_version', 0)):08x}",
        },
        "timing": {
            "pps_count": int(status.get("pps_count", 0)),
            "pps_input_high": bool(status.get("pps_status_input_high", 0)),
            "pps_recent": bool(
                status.get("pps_recent", 0) or status.get("pps_status_count_nonzero", 0)
            ),
            "reference_locked": bool(status.get("ref_status_locked", 0)),
            "configured_sync_mode": int(status.get("configured_sync_mode", 0)),
            "configured_clock_ref": int(status.get("configured_clock_ref", 0)),
        },
        "qsfp": {
            "link_up": bool(status.get("tx_qsfp_link_up", 0) or tx_flags & 0x1),
            "module_present": bool(
                status.get("tx_qsfp_module_present", 0) or (tx_flags >> 12) & 0x1
            ),
            "raw_flags": tx_flags,
        },
        "counters": {
            "time_packets": int(status.get("time_packet_count", 0)),
            "time_dropped": int(status.get("time_dropped_count", 0)),
            "spec_packets": int(status.get("spec_packet_count", 0)),
            "spec_dropped": int(status.get("spec_dropped_count", 0)),
            "tx_frames_built": int(status.get("tx_frame_built_count", 0)),
            "tx_frames_sent": int(status.get("tx_frame_sent_count", 0)),
            "tx_frames_dropped": int(status.get("tx_frame_dropped_count", 0)),
            "tx_route_miss": int(status.get("tx_route_miss_count", 0)),
            "tx_route_error": int(status.get("tx_route_error_count", 0)),
            "rfdc_dropped": int(status.get("rfdc_dropped_count", 0)),
            "science_dropped_beats": int(status.get("science_dropped_beat_count", 0)),
        },
        "pipeline": {
            "rfdc_downstream_ready": downstream_ready,
            "cmac_mux_locked": mux_locked,
            "cmac_mux_selected_source": mux_source,
            "cmac_mux_stale_science_frame": stale_science_frame,
            "time_fifo_full": time_fifo_full,
            "time_fifo_empty": bool(status.get("tx_time_live_bridge_fifo_empty", 0)),
            "pfb_input_fifo_level": int(status.get("pfb_input_fifo_level", 0)),
            "flush_clean": bool(
                downstream_ready and not time_fifo_full and not stale_science_frame
            ),
            "stream_accepting": bool(
                streaming and downstream_ready and not time_fifo_full
            ),
            "first_time_seen": bool(
                scheduled_sync and scheduled_sync.get("first_time_seen", False)
            ),
            "first_spec_seen": bool(
                scheduled_sync and scheduled_sync.get("first_spec_seen", False)
            ),
        },
        "channelizer": {
            "nchan": int(status.get("pfb_nchan", 0)),
            "taps": int(status.get("pfb_taps", 0)),
            "packet_chan_count": int(status.get("pfb_chan_count", 0)),
            "packet_time_count": int(status.get("pfb_time_count", 0)),
            "frame_count": int(status.get("pfb_frame_count", 0)),
            "overflow_count": int(status.get("pfb_overflow_count", 0)),
            "data_halt_count": int(status.get("pfb_data_halt_count", 0)),
            "xfft_event_count": int(status.get("pfb_xfft_event_count", 0)),
            "fir_saturation_count": int(status.get("pfb_tile_overflow_count", 0)),
            "xfft_tlast_unexpected_count": int(
                status.get("pfb_xfft_tlast_unexpected_count", 0)
            ),
            "xfft_tlast_missing_count": int(
                status.get("pfb_xfft_tlast_missing_count", 0)
            ),
            "xfft_fft_overflow_count": int(
                status.get("pfb_xfft_fft_overflow_count", 0)
            ),
            "xfft_data_out_halt_count": int(
                status.get("pfb_xfft_data_out_halt_count", 0)
            ),
            "xfft_status_halt_count": int(
                status.get("pfb_xfft_status_halt_count", 0)
            ),
            "capture_backpressure_count": int(
                status.get("pfb_capture_backpressure_count", 0)
            ),
            "frame_sample0_overflow_count": int(
                status.get("pfb_frame_sample0_overflow_count", 0)
            ),
            "peak_chan": int(status.get("pfb_peak_chan", 0)),
            "peak_power": int(status.get("pfb_peak_power", 0)),
            "coefficient_id": f"0x{int(status.get('pfb_coeff_active_id', 0)):08x}",
            "coefficient_error_count": int(status.get("pfb_coeff_error_count", 0)),
        },
        "sample0": {
            "time": int(status.get("time_sample0", 0)),
            "rfdc": int(status.get("rfdc_sample_count", 0)),
        },
        "error_flags": int(status.get("error_flags", 0)),
        "scheduled_sync": scheduled_sync,
        "reference_watchdog": _reference_watchdog_status(),
        "output_load": _load_output_load_state(),
        "dac": controller.read_dac_channels(center_mhz=sum(dac_centers) / len(dac_centers) if len(dac_centers) == 8 and max(dac_centers) - min(dac_centers) < 1e-6 else None),
    }


def _config_from_saved_request(
    request: dict[str, Any],
    *,
    sample_rate_msps: int | None = None,
    center_mhz: float | None = None,
    mts_adc_target_latency: int | None = None,
    mts_dac_target_latency: int | None = None,
) -> FEngineConfig:
    """Rebuild the last production routing/config without downloading PL."""
    _load_control()
    assert DacChannelConfig is not None
    assert FlowDestination is not None
    assert FEngineConfig is not None
    body = _body(request)
    bitstream = _bitstream(request)
    endpoints = sorted(body["endpoints"], key=lambda item: int(item["endpoint_id"]))

    def destination(item: dict[str, Any]) -> FlowDestination:
        return FlowDestination(
            enabled=bool(item["enabled"]),
            ip=item["destination_ip"],
            mac=item["destination_mac"],
            destination_port=int(item["destination_port"]),
            source_port=int(item["source_port"]),
        )

    profile = body["profile"]
    source = body["source"]
    selected_center = float(
        profile["center_mhz"] if center_mhz is None else center_mhz
    )
    selected_rate = int(
        profile["sample_rate_msps"]
        if sample_rate_msps is None
        else sample_rate_msps
    )
    validation_dac_channels = tuple(
        DacChannelConfig(rf_frequency_mhz=selected_center) for _ in range(8)
    )
    return FEngineConfig(
        sample_rate_msps=selected_rate,
        mode=profile["mode"],
        center_mhz=selected_center,
        board_id=int(body["board_id"]),
        mts_adc_target_latency=int(
            bitstream.get("mts_adc_target_latency", -1)
            if mts_adc_target_latency is None
            else mts_adc_target_latency
        ),
        mts_dac_target_latency=int(
            bitstream.get("mts_dac_target_latency", -1)
            if mts_dac_target_latency is None
            else mts_dac_target_latency
        ),
        source_ip=source["ip"],
        source_mac=source["mac"],
        time_destinations=tuple(destination(item) for item in endpoints[:8]),
        spec_destinations=tuple(destination(item) for item in endpoints[8:]),
        dac_channels=validation_dac_channels,
    )


def _load_saved_configure_request() -> dict[str, Any]:
    try:
        value = json.loads(LAST_CONFIGURE_REQUEST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HelperError(
            "CLOCK_DIAGNOSTIC_CONFIGURE_REQUIRED",
            "a successful production CONFIGURE is required before clock diagnostics",
            exit_code=EXIT_STATE_CONFLICT,
            details={"reason": str(exc)},
        ) from exc
    if not isinstance(value, dict):
        raise HelperError(
            "CLOCK_DIAGNOSTIC_CONFIGURE_REQUIRED",
            "the saved production CONFIGURE request is invalid",
            exit_code=EXIT_STATE_CONFLICT,
        )
    return value


def _await_boot_reference(core, clock, checkpoint, wait_seconds):
    """Read the already programmed LMK. Never repeat a configure transaction."""
    if clock.get("configured") or wait_seconds <= 0:
        return clock
    checkpoint("WAIT_REFERENCE")
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        time.sleep(0.5)
        live = core.read_lmk_status(include_registers=True)
        if (live.get("selected_ref") == "external_10mhz" and live.get("configured")
                and live.get("pll1_lock") == 1 and live.get("pll2_lock") == 1):
            checkpoint("REFERENCE_LOCKED")
            core.clock_status = {**clock, **live}
            return core.clock_status
    return clock


def _apply_clock_profile(
    controller: FEngineController,
    saved_request: dict[str, Any],
    *,
    profile_id: str,
    sample_rate_msps: int,
    center_mhz: float,
    mts_adc_target_latency: int | None = None,
    mts_dac_target_latency: int | None = None,
    record_phase: Any = None,
) -> dict[str, Any]:
    profile_meta = CLOCK_DIAGNOSTIC_PROFILES[profile_id]
    def checkpoint(stage, **evidence):
        if record_phase is not None:
            record_phase(stage, **evidence)
    old_core = controller.require_core()
    old_core.stop()
    old_core.set_dac_enable_mask(0)
    checkpoint("SHUTDOWN_RFDC")
    # Shut the RFDC restart state machines down while the currently selected
    # LMK profile is still supplying their clocks.  Reprogramming the LMK first
    # can strand XRFdc_Reset at state 6 even though both PLL lock bits recover.
    pre_clock_tile_shutdown_calls = (
        controller.require_core().shutdown_all_rfdc_tiles()
    )
    config = _config_from_saved_request(
        saved_request,
        sample_rate_msps=sample_rate_msps,
        center_mhz=center_mhz,
        mts_adc_target_latency=mts_adc_target_latency,
        mts_dac_target_latency=mts_dac_target_latency,
    )
    # Program LMK while the old RFDC tiles are shut down, then re-load the
    # catalog-selected image only after the requested clock is stable.
    # Rewriting LMK after the overlay is loaded strands XRFdc_Reset at restart
    # state 6 on this board.  The image identity is unchanged.
    old_core = controller.require_core()
    checkpoint("PROGRAM_CLOCK", shutdown_calls=pre_clock_tile_shutdown_calls)
    pre_overlay_clock = old_core.configure_clock(
        ref=profile_meta[0], profile=profile_id
    )
    if profile_meta[0] == "external_10mhz":
        pre_overlay_clock = _await_boot_reference(
            old_core, pre_overlay_clock, checkpoint,
            int(os.environ.get("T510_BOOT_LOCK_WAIT_SECONDS", "0")))
    if not pre_overlay_clock.get("configured"):
        raise RuntimeError("CLOCK_HANDOFF_LOCK_FAILED: clock did not lock before PL reload")
    time.sleep(float(old_core.RFDC_CLOCK_RECOVERY_SETTLE_SECONDS))
    pre_overlay_sysref = None
    if str(pre_overlay_clock.get("sysref_policy")) == "mts_only":
        pre_overlay_sysref = old_core.clock.set_sysref(True)
    checkpoint("DOWNLOAD_AFTER_CLOCK", clock=pre_overlay_clock)
    controller.connect(download=True)
    controller.require_core().stop()
    controller.require_core().set_dac_enable_mask(0)
    running_capture = (
        _read_sysref_capture_evidence(controller.require_core())
        if str(pre_overlay_clock.get("sysref_policy")) == "mts_only"
        else None
    )
    checkpoint("RESET_RFDC_AFTER_PL")
    post_overlay_tile_reset_calls = controller.require_core().reset_all_rfdc_tiles()
    checkpoint("MTS", reset_calls=post_overlay_tile_reset_calls)
    applied = controller.prepare(
        config,
        fresh_download=False,
        program_dac=False,
        clock_ref=profile_meta[0],
        clock_profile=profile_id,
        force_clock_reconfigure=False,
        require_clock_preserved=True,
    )
    checkpoint("MTS_VALID")
    core = controller.require_core()
    core_status = core.read_status()
    core_version = f"0x{int(core_status.get('core_version', 0)):08x}"
    mts = _mts_summary(core, core_version=core_version)
    _persist_mts_summary(mts)
    clock = dict(core.read_lmk_status(include_registers=True))
    return {
        "applied": applied,
        "clock": clock,
        "mts": mts,
        "config": config,
        "pre_clock_tile_shutdown_calls": pre_clock_tile_shutdown_calls,
        "pre_overlay_clock": pre_overlay_clock,
        "pre_overlay_sysref": pre_overlay_sysref,
        "sysref_running_capture": running_capture,
        "post_overlay_tile_reset_calls": post_overlay_tile_reset_calls,
    }


def _repeat_active_clock_profile_mts(
    controller: FEngineController,
    saved_request: dict[str, Any],
    *,
    profile_id: str,
    sample_rate_msps: int,
    center_mhz: float,
    mts_adc_target_latency: int | None = None,
    mts_dac_target_latency: int | None = None,
) -> dict[str, Any]:
    """Repeat MTS with RFDC tile resets while preserving the active LMK profile."""
    profile_meta = CLOCK_DIAGNOSTIC_PROFILES[profile_id]
    core = controller.require_core()
    core.stop()
    live_before = dict(core.read_lmk_status(include_registers=True))
    if (
        str(live_before.get("profile_id")) != profile_id
        or str(live_before.get("sysref_policy")) != "mts_only"
        or int(live_before.get("pll1_lock", 0)) != 1
        or int(live_before.get("pll2_lock", 0)) != 1
    ):
        raise RuntimeError(f"active phase profile cannot be reused: {live_before}")
    sysref_for_reset = core.clock.set_sysref(True)
    reset_calls = core.reset_all_rfdc_tiles()
    running_capture = _read_sysref_capture_evidence(core)
    config = _config_from_saved_request(
        saved_request,
        sample_rate_msps=sample_rate_msps,
        center_mhz=center_mhz,
        mts_adc_target_latency=mts_adc_target_latency,
        mts_dac_target_latency=mts_dac_target_latency,
    )
    applied = controller.prepare(
        config,
        fresh_download=False,
        program_dac=False,
        clock_ref=profile_meta[0],
        clock_profile=profile_id,
        force_clock_reconfigure=False,
    )
    core_status = core.read_status()
    core_version = f"0x{int(core_status.get('core_version', 0)):08x}"
    mts = _mts_summary(core, core_version=core_version)
    _persist_mts_summary(mts)
    clock = dict(core.read_lmk_status(include_registers=True))
    return {
        "applied": applied,
        "clock": clock,
        "mts": mts,
        "config": config,
        "pre_clock_tile_shutdown_calls": [],
        "pre_overlay_clock": live_before,
        "pre_overlay_sysref": sysref_for_reset,
        "sysref_running_capture": running_capture,
        "post_overlay_tile_reset_calls": reset_calls,
        "attempt_kind": "rfdc_reset",
    }


def _configure(request: dict[str, Any]) -> dict[str, Any]:
    _invalidate_clock_diagnostic_state("CONFIGURE_STARTED")
    _invalidate_ocb1_state("CONFIGURE_STARTED")
    _invalidate_output_load_state("CONFIGURE_STARTED")
    _invalidate_rfdc_power_state("CONFIGURE_STARTED")
    body = _body(request)
    update_mode = str(body.get("update_mode", CONFIGURE_UPDATE_FULL)).strip().lower()
    if update_mode not in (
        CONFIGURE_UPDATE_FULL,
        CONFIGURE_UPDATE_CLOCK_PRESERVING,
    ):
        raise HelperError(
            "CONFIGURE_UPDATE_MODE_INVALID",
            "update_mode must be full or clock_preserving",
            exit_code=EXIT_INVALID,
        )
    hot_update = update_mode == CONFIGURE_UPDATE_CLOCK_PRESERVING
    if hot_update and body.get("receiver_stream_accepting") is not False:
        raise HelperError(
            "HOT_UPDATE_RECEIVER_QUIESCENCE_REQUIRED",
            "clock-preserving update requires receiver_stream_accepting=false",
            exit_code=EXIT_STATE_CONFLICT,
        )
    clock_selection = _production_clock_selection(body)
    bitstream = _bitstream(request)
    path = _verify_bitstream(bitstream, hash_file=True)
    _load_control()
    assert DacChannelConfig is not None
    assert FlowDestination is not None
    assert FEngineConfig is not None
    assert FEngineController is not None
    endpoints = sorted(body["endpoints"], key=lambda item: int(item["endpoint_id"]))
    time_destinations = tuple(
        FlowDestination(
            enabled=bool(item["enabled"]),
            ip=item["destination_ip"],
            mac=item["destination_mac"],
            destination_port=int(item["destination_port"]),
            source_port=int(item["source_port"]),
        )
        for item in endpoints[:8]
    )
    spec_destinations = tuple(
        FlowDestination(
            enabled=bool(item["enabled"]),
            ip=item["destination_ip"],
            mac=item["destination_mac"],
            destination_port=int(item["destination_port"]),
            source_port=int(item["source_port"]),
        )
        for item in endpoints[8:]
    )
    profile = body["profile"]
    source = body["source"]
    center_mhz = float(profile["center_mhz"])
    # CONFIGURE deliberately leaves the live DAC registers untouched
    # (program_dac=False below).  Still give FEngineConfig an in-band
    # placeholder for validation. The DAC bank itself remains untouched.
    validation_dac_channels = tuple(
        DacChannelConfig(rf_frequency_mhz=center_mhz) for _ in range(8)
    )
    config = FEngineConfig(
        sample_rate_msps=int(profile["sample_rate_msps"]),
        mode=profile["mode"],
        center_mhz=center_mhz,
        board_id=int(body["board_id"]),
        mts_adc_target_latency=int(bitstream.get("mts_adc_target_latency", -1)),
        mts_dac_target_latency=int(bitstream.get("mts_dac_target_latency", -1)),
        source_ip=source["ip"],
        source_mac=source["mac"],
        time_destinations=time_destinations,
        spec_destinations=spec_destinations,
        dac_channels=validation_dac_channels,
    )
    hot_update_transaction_id = secrets.token_hex(16) if hot_update else None
    hot_update_preflight = None
    hot_update_state = None
    if hot_update:
        hot_update_state = _persist_hot_update_state(
            {
                "state": "PREFLIGHT_STARTED",
                "transaction_id": hot_update_transaction_id,
                "bitstream_id": bitstream["id"],
                "bitstream_sha256": bitstream["sha256"],
                "clock_reference": clock_selection["api_reference"],
                "profile_id": clock_selection["profile_id"],
                "receiver_stream_accepting": False,
                "ready": False,
            }
        )
        try:
            hot_update_preflight = _clock_preserving_preflight(clock_selection)
        except Exception as exc:
            _persist_hot_update_state(
                {
                    **hot_update_state,
                    "state": "FAILED",
                    "failed_stage": "CLOCK_PREFLIGHT",
                    "error": f"{type(exc).__name__}:{exc}",
                    "ready": False,
                }
            )
            raise
        hot_update_state = _persist_hot_update_state(
            {
                **hot_update_state,
                "state": "CLOCK_VERIFIED",
                "preflight": hot_update_preflight,
                "ready": False,
            }
        )
    controller = FEngineController(
        path,
        expected_core_version=int(str(bitstream["core_version"]), 0),
    )
    _write_json_atomic(GAIN_STATE_PATH, dict(state='CONFIGURING'))
    started = time.monotonic()
    full_handoff = None
    full_progress = None
    def record_full_phase(stage, **evidence):
        nonlocal full_progress
        full_progress = {**(full_progress or {}), 'state':'RUNNING', 'stage':stage,
            'bitstream_sha256':bitstream['sha256'], 'updated_at_unix_ms':time.time_ns()//1_000_000, **evidence}
        _write_json_atomic(LAST_CONFIGURE_REQUEST_PATH.with_name('t510-configure-progress.json'),full_progress)
    try:
        if hot_update:
            applied = controller.prepare_clock_preserving_hot_update(
                config,
                program_dac=False,
                clock_ref=clock_selection["driver_ref"],
                clock_profile=clock_selection["profile_id"],
            )
        else:
            # Bootstrap the current register map, including an unconfigured PL.
            # The shared handoff reloads PL again *after* programming the LMK;
            # Reset alone cannot recover converters stranded by clock loss.
            record_full_phase('BOOTSTRAP_PL')
            controller.connect(download=True)
            handoff = _apply_clock_profile(
                controller, request, profile_id=clock_selection['profile_id'],
                sample_rate_msps=config.sample_rate_msps, center_mhz=config.center_mhz,
                mts_adc_target_latency=config.mts_adc_target_latency,
                mts_dac_target_latency=config.mts_dac_target_latency,
                record_phase=record_full_phase,
            )
            applied = handoff['applied']
            full_handoff = {key:handoff[key] for key in ('pre_clock_tile_shutdown_calls',
                'pre_overlay_clock','post_overlay_tile_reset_calls')}
            full_handoff['pl_reloaded_after_clock'] = True
    except Exception as exc:
        if full_progress is not None:
            full_progress.update(state='FAILED',error=f'{type(exc).__name__}:{exc}')
            _write_json_atomic(LAST_CONFIGURE_REQUEST_PATH.with_name('t510-configure-progress.json'),full_progress)
        if hot_update and hot_update_state is not None:
            _persist_hot_update_state(
                {
                    **hot_update_state,
                    "state": "FAILED",
                    "failed_stage": "PL_RELOAD_OR_RFDC_MTS",
                    "error": f"{type(exc).__name__}:{exc}",
                    "ready": False,
                }
            )
        raise
    if hot_update and hot_update_state is not None:
        hot_update_state = _persist_hot_update_state(
            {
                **hot_update_state,
                "state": "RFDC_MTS_VALID",
                "ready": False,
            }
        )
    _record_active_bitstream_state(path)
    applied_core = controller.require_core()
    applied_core_status = applied_core.read_status()
    applied_core_version = f"0x{int(applied_core_status.get('core_version', 0)):08x}"
    _persist_mts_summary(
        _mts_summary(applied_core, core_version=applied_core_version)
    )
    live_clock = dict(applied_core.read_lmk_status(include_registers=True))
    clock_errors = _production_clock_readback_errors(clock_selection, live_clock)
    if clock_errors:
        if hot_update and hot_update_state is not None:
            _persist_hot_update_state(
                {
                    **hot_update_state,
                    "state": "FAILED",
                    "failed_stage": "POST_UPDATE_CLOCK_READBACK",
                    "error": f"clock_errors={clock_errors}",
                    "live_clock": live_clock,
                    "ready": False,
                }
            )
        raise RuntimeError(
            "production clock readback failed: "
            f"errors={clock_errors}; live={live_clock}"
        )
    _write_json_atomic(LAST_CONFIGURE_REQUEST_PATH, request)
    ocb1 = _mark_ocb1_dynamic()
    clock_diagnostic = _mark_clock_production(
        clock_selection,
        live=live_clock,
        sample_rate_msps=int(profile["sample_rate_msps"]),
        center_mhz=center_mhz,
    )
    output_load = _mark_output_load_production()
    rfdc_power = _mark_rfdc_power_normal()
    if int(applied_core_status.get('core_version', 0)) in (0x00010038, 0x00010039, 0x0001003b):
        applied_core.read_digital_scaling(require=True)
        _write_json_atomic(GAIN_STATE_PATH, dict(state='VALID', settings=applied_core.read_gain_settings()))
        if int(applied_core_status.get('core_version', 0)) in (0x00010038, 0x00010039, 0x0001003b):
            correction = applied_core.read_correction()
            _write_json_atomic(CORRECTION_STATE_PATH, dict(state='VALID',
                correction_id=correction['correction_id'], model_tag=correction['model_tag'],
                identity=correction['identity'], effective_sample0=correction['effective_sample0']))
    status = _status_snapshot(controller)
    if full_progress is not None:
        full_progress.update(state='DONE',stage='CONFIGURED',board_id=int(applied['status'].get('board_id',0)))
        _write_json_atomic(LAST_CONFIGURE_REQUEST_PATH.with_name('t510-configure-progress.json'),full_progress)
    if hot_update and hot_update_state is not None:
        hot_update_state = _persist_hot_update_state(
            {
                **hot_update_state,
                "state": "READY",
                "live_clock": live_clock,
                "core_version": applied_core_version,
                "board_id": int(applied["status"].get("board_id", 0)),
                "ready": True,
            }
        )
    return {
        "bitstream": {
            "id": bitstream["id"],
            "path": str(path),
            "sha256": bitstream["sha256"],
            "core_version": bitstream["core_version"],
        },
        "elapsed_ms": round((time.monotonic() - started) * 1000.0, 3),
        "streaming": bool(applied["status"].get("streaming", 0)),
        "board_id": int(applied["status"].get("board_id", 0)),
        "source_identity": applied["source_identity"],
        "clock_reference": clock_selection["api_reference"],
        "update_mode": update_mode,
        "full_clock_handoff": full_handoff,
        "hot_update": (
            {
                "transaction_id": hot_update_transaction_id,
                "preflight": hot_update_preflight,
                "journal": hot_update_state,
            }
            if hot_update
            else None
        ),
        "endpoints": applied["endpoint_readback"],
        "ocb1": ocb1,
        "clock_diagnostic": clock_diagnostic,
        "output_load": output_load,
        "rfdc_power": rfdc_power,
        "status": status,
    }


def _load_gain_state() -> dict[str, Any]:
    try:
        value = json.loads(GAIN_STATE_PATH.read_text())
        return value if isinstance(value, dict) else {"state": "INVALID"}
    except (OSError, ValueError):
        return {"state": "UNCONFIGURED"}


def _timed(phase, fn, *args, **kwargs):
    started = time.monotonic_ns()
    try:
        return fn(*args, **kwargs)
    finally:
        elapsed = (time.monotonic_ns() - started) / 1e6
        print(f'control_phase={phase} elapsed_ms={elapsed:.3f}', file=sys.stderr)


def _gain_validated(controller) -> dict[str, Any]:
    core = controller.require_core()
    actual = core.read_gain_settings()
    journal = _load_gain_state()
    if journal.get("state") != "VALID" or journal.get("settings") != actual or not actual['valid']:
        raise HelperError("GAIN_RECONFIGURE_REQUIRED", "gain transaction incomplete or hardware drifted; full configure required",
                          exit_code=EXIT_STATE_CONFLICT, details={"journal": journal, "actual": actual})
    core.read_digital_scaling(require=True, gain_settings=actual)
    return actual


def _require_gain_start(controller) -> None:
    if int(controller.require_core().read_status().get('core_version', 0)) in (0x00010038, 0x00010039, 0x0001003b):
        _gain_validated(controller)
        if not _correction_snapshot(controller)['valid']:
            raise HelperError('CORRECTION_RECONFIGURE_REQUIRED', 'correction journal or registers are inconsistent', exit_code=EXIT_STATE_CONFLICT)


def _gain_snapshot(controller, *, scaling=None):
    from python.t510_gain import adu_reference, configuration_hash
    core = controller.require_core()
    if not isinstance(scaling, dict) or not scaling.get('gain'):
        scaling = core.read_digital_scaling(require=False)
    settings = scaling.get('gain') or core.read_gain_settings()
    journal = _load_gain_state()
    valid = journal.get('state') == 'VALID' and journal.get('settings') == settings and settings['valid']
    channels = [dict(row, time_gain=row['time_code']/4096, spec_gain=row['spec_code']/4096,
                     dsa_db=row['dsa']['Attenuation']) for row in settings['channels']]
    return dict(valid=valid and scaling['ok'], state=journal.get('state'), channels=channels,
                configuration_sha256=configuration_hash(settings), digital_scaling=scaling,
                saturation=core.read_gain_counters(), reference=adu_reference())


def _correction_snapshot(controller):
    actual = controller.read_correction()
    try:
        journal = json.loads(CORRECTION_STATE_PATH.read_text())
    except (OSError, ValueError):
        journal = {}
    same = (journal.get('identity') == actual['identity'] and
            journal.get('correction_id') == actual['correction_id'] and
            journal.get('model_tag') == actual['model_tag'])
    valid = same and journal.get('state') in ('PENDING', 'VALID') and actual['committed']
    if valid and actual['output_applied'] and journal.get('state') == 'PENDING':
        journal['state'] = 'VALID'
        journal['effective_sample0'] = actual['effective_sample0']
        _write_json_atomic(CORRECTION_STATE_PATH, journal)
    if not valid:
        journal = dict(state='FAULT', error='hardware and correction transaction record cannot be reconciled', previous=journal if journal.get('state') != 'FAULT' else journal.get('previous'))
        _write_json_atomic(CORRECTION_STATE_PATH, journal)
        actual = dict(actual, state='FAULT', committed=False, output_applied=False)
    return dict(actual, valid=valid, requested=journal.get('requested'), transaction_state=journal.get('state', 'UNCONFIGURED'))


def _correction_status(request):
    return _correction_snapshot(_controller(request))


def _correction_apply(request):
    controller = _controller(request)
    body = _body(request)
    _expected_board(controller, body)
    before = _correction_snapshot(controller)
    if not before['valid']:
        raise HelperError('CORRECTION_RECONFIGURE_REQUIRED', 'correction state is not verified; full configure required', exit_code=EXIT_STATE_CONFLICT)
    began = False
    def begin():
        nonlocal began
        _write_json_atomic(CORRECTION_STATE_PATH, dict(state='APPLYING', requested=body, before=before))
        began = True
    try:
        result = controller.apply_correction(body, before_mutation=begin)
        _write_json_atomic(CORRECTION_STATE_PATH, dict(
            state='VALID' if result['output_applied'] else 'PENDING',
            correction_id=result['correction_id'], model_tag=result['model_tag'],
            identity=result['identity'], effective_sample0=result['effective_sample0'], requested=body))
    except Exception as exc:
        if began:
            _write_json_atomic(CORRECTION_STATE_PATH, dict(state='FAULT', error=str(exc), requested=body))
            controller.require_core().stop()
        raise
    return dict(result, **{'valid': True})


def _gain_status(request):
    return _gain_snapshot(_controller(request))


def _require_gain_production():
    if (_load_ocb1_state().get('ocb1_override_state') != OCB1_DYNAMIC or
        _load_output_load_state().get('state') != OUTPUT_LOAD_PRODUCTION or
        _load_rfdc_power_state().get('state') != RFDC_POWER_NORMAL or
        _load_clock_diagnostic_state().get('state') != 'PRODUCTION'):
        raise HelperError('GAIN_DIAGNOSTIC_CONFLICT', 'finish active diagnostic transactions before gain changes', exit_code=EXIT_STATE_CONFLICT)


def _gain_apply(request):
    from python.t510_gain import validate_channels
    body = _body(request)
    if set(body) != {'expected_board_id', 'receiver_stream_accepting', 'channels'}:
        raise ValueError('gain request requires board, receiver state and channels only')
    validate_channels(body['channels'])
    if type(body['expected_board_id']) is not int or not 0 <= body['expected_board_id'] <= 65535:
        raise ValueError('invalid board id')
    controller = _timed('gain_apply.connect', _controller, request)
    _expected_board(controller, body)
    core = controller.require_core()
    live = core.read_status()
    sync = core.read_scheduled_sync_status()
    if (body['receiver_stream_accepting'] is not False or live.get('streaming') or live.get('armed')
            or any(sync.get(k) for k in ('prepared', 'armed', 'selected'))
            or int(core.ctrl.read(core.regs.CONTROL)) & 1):
        raise HelperError('GAIN_REQUIRES_QUIESCENCE', 'stop and disarm board and receiver before changing gain', exit_code=EXIT_STATE_CONFLICT)
    _require_gain_production()
    from python.t510_gain import updated_settings
    before = _timed('gain.validate', _gain_validated, controller)
    if updated_settings(before, body['channels']) == before:
        return dict(requested=body['channels'], changed=False, **_gain_snapshot(controller))
    journal = dict(state='APPLYING', transaction_id=secrets.token_hex(16), before=before,
                   requested=body['channels'], started_unix_ms=time.time_ns()//1_000_000)
    # Written before the first hardware mutation. A killed/timed-out helper remains APPLYING.
    _write_json_atomic(GAIN_STATE_PATH, journal)
    try:
        actual = _timed('gain.apply_readback', core.apply_gain_settings, body['channels'])
        scaling = _timed('gain.scaling', core.read_digital_scaling, require=True, gain_settings=actual)
        _write_json_atomic(GAIN_STATE_PATH, dict(journal, state='VALID', settings=actual))
    except Exception as exc:
        _write_json_atomic(GAIN_STATE_PATH, dict(journal, state='FAULT', error=str(exc)))
        core.stop()
        raise
    return dict(requested=body['channels'], changed=True, **_gain_snapshot(controller, scaling=scaling))


def _dsa_conflict(reason):
    raise HelperError('DSA_CONFLICT', reason, exit_code=EXIT_STATE_CONFLICT)


def _dsa_boundary(core, body):
    """Bracket the software transaction in the scheduled observation's raw ticks."""
    from python import t510_independent_control as independent
    status = core.read_status()
    sync = core.read_scheduled_sync_status()
    if (status['board_id'] != body['expected_board_id'] or not status['streaming']
            or not status['rfdc_adc_valid'] or sync['error']
            or not all(sync[k] for k in ('selected', 'epoch_valid', 'streaming',
                                        'ref_locked', 'pps_recent', 'rfdc_ready', 'mts_result_valid'))):
        _dsa_conflict('live scheduled stream and locked RFDC required')
    rx = independent.status(core, 'receiver')
    clock = independent.time_context(core)
    if (not rx['active'] or rx['expired'] or rx['time_invalid'] or rx['cancelled'] or rx['errors']
            or not clock['valid'] or clock['busy'] or clock['errors']
            or rx['session_id'] != body['session_id'] or clock['receive_session_id'] != rx['session_id']
            or rx['time_mapping_id'] == '0' or clock['time_mapping_id'] != rx['time_mapping_id']):
        _dsa_conflict('receiver or time binding differs')
    capture = independent.pps_status(core)
    epoch = sync['actual_epoch_raw_sample0']
    raw = int(capture['adc_sample0'])
    if (not capture['recent'] or not capture['reference_locked']
            or capture['sample0_rate_hz'] != 320000000 or raw < epoch):
        _dsa_conflict('invalid ADC sample clock')
    identity = dict(session_id=rx['session_id'], time_mapping_id=rx['time_mapping_id'],
                    sync_generation=str(sync['active_generation']), epoch_raw_sample0=str(epoch))
    return identity, raw - epoch


def _dsa_plan(request, owner):
    from python import t510_science_control as science
    from python.t510_gain import configuration_hash, updated_settings, validate_channels
    body = _body(request)
    if (set(body) != {'expected_board_id', 'session_id', 'expected_configuration_sha256',
                      'receiver_isolated', 'channels'}
            or type(body['expected_board_id']) is not int or not 0 <= body['expected_board_id'] <= 65535
            or not isinstance(body['session_id'], str) or not body['session_id'].isascii()
            or not body['session_id'].isdigit() or not 0 < int(body['session_id']) < 2**64
            or str(int(body['session_id'])) != body['session_id']):
        raise ValueError('invalid DSA request or identity')
    if body['receiver_isolated'] is not True:
        _dsa_conflict('all consumers must already be isolated')
    if any(set(row) != {'adc', 'dsa_db'} for row in validate_channels(body['channels'])):
        raise ValueError('online gain accepts DSA only')
    receiver = science.load(_independent_path('receiver'))
    if receiver.get('state') != 'READY' or receiver.get('owner') != dict(owner, session_id=body['session_id']):
        _dsa_conflict('current receiver owner and session required')
    _require_gain_production()
    controller = _controller(request)
    before = _gain_validated(controller)
    if configuration_hash(before) != body['expected_configuration_sha256']:
        _dsa_conflict('gain configuration changed')
    target = updated_settings(before, body['channels'])
    identity, start = _dsa_boundary(controller.require_core(), body)
    return controller, before, target, identity, start


def _dsa_apply(request):
    body = _body(request)
    controller, before, target, identity, start = request['_dsa_plan']
    core = controller.require_core()
    mask = sum(1 << row['adc'] for row in target['channels'] if row != before['channels'][row['adc']])
    transaction = dict(state='APPLYING', transaction_id=request['science_context']['operation_id'],
                       requested=body['channels'], before=before, started_unix_ms=time.time_ns()//1_000_000)
    if mask:
        _write_json_atomic(GAIN_STATE_PATH, transaction)
    try:
        if mask:
            _timed('dsa.write', core.write_dsa_changes, before, target)
        actual = core.read_gain_settings()
        if actual != target:
            raise RuntimeError('DSA readback mismatch')
        scaling = core.read_digital_scaling(require=True, gain_settings=actual)
        current, end = _dsa_boundary(core, body)
        if current != identity or end <= start:
            raise RuntimeError('DSA sample interval or observation identity changed')
        if mask:
            _write_json_atomic(GAIN_STATE_PATH, dict(transaction, state='VALID', settings=actual))
        gain = _gain_snapshot(controller, scaling=scaling)
        if not gain['valid']:
            raise RuntimeError('DSA journal mismatch')
    except Exception as exc:
        if mask:
            _write_json_atomic(GAIN_STATE_PATH, dict(transaction, state='FAULT', error=str(exc)))
        raise HelperError('DSA_OUTCOME_UNKNOWN', 'keep receivers isolated and reconcile the board',
                          exit_code=EXIT_HARDWARE_UNAVAILABLE) from exc
    return dict(schema='t510.dsa.v1', board_id=body['expected_board_id'], **request['science_context'],
                **identity, changed_adc_mask=mask, before_sample0=str(start), after_sample0=str(end),
                sample0_rate_hz=320000000, effective_sample0=None, settling_verified=False,
                hardware_quality_marker=False, before_configuration_sha256=body['expected_configuration_sha256'],
                **gain)


def _status(request: dict[str, Any]) -> dict[str, Any]:
    return _status_snapshot(_controller(request))


def _require_clock_diagnostic_quiescent(
    controller: FEngineController, body: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], float]:
    if body.get("receiver_stream_accepting") is not False:
        raise HelperError(
            "CLOCK_RECEIVER_QUIESCENCE_REQUIRED",
            "caller must prove receiver_stream_accepting=false",
            exit_code=EXIT_STATE_CONFLICT,
        )
    status, dac, center_mhz = _require_calibration_quiescent(
        controller,
        allow_training_dac=False,
    )
    calibration = controller.require_core().read_adc_calibration_status(require=True)
    if int(calibration.get("frozen_adc_mask", -1)) != 0:
        raise HelperError(
            "CLOCK_CALIBRATION_FREEZE_CONFLICT",
            "clock diagnostics require frozen_adc_mask=0x00",
            exit_code=EXIT_STATE_CONFLICT,
            details={"calibration": calibration},
        )
    ocb1 = _ocb1_status_snapshot(controller)
    if str(ocb1.get("ocb1_override_state")) != OCB1_DYNAMIC:
        raise HelperError(
            "CLOCK_OCB1_STATE_CONFLICT",
            "clock diagnostics require OCB1 state DYNAMIC after fresh CONFIGURE/MTS",
            exit_code=EXIT_STATE_CONFLICT,
            details={"ocb1": ocb1},
        )
    return status, dac, center_mhz


def _recover_clock_diagnostic_failure(
    request: dict[str, Any],
    controller: FEngineController,
    *,
    saved_request: dict[str, Any],
    sample_rate_msps: int,
    center_mhz: float,
) -> list[str]:
    errors: list[str] = []
    core = controller.require_core()
    for label, action in (
        ("STOP", controller.stop_and_verify),
        # Force the hardware gate low before touching clocking.  A partially
        # applied RFDC profile can make mixer readback temporarily disagree
        # across tiles, so the full eight-lane zero-amplitude transaction is
        # deliberately deferred until production clock/MTS has been restored.
        ("DAC_DISABLE_MASK", lambda: core.set_dac_enable_mask(0)),
        ("CALIBRATION_UNFREEZE", lambda: core.set_adc_calibration_freeze(False)),
    ):
        try:
            action()
        except Exception as exc:  # noqa: BLE001 - retain every recovery failure
            errors.append(f"{label}:{type(exc).__name__}:{exc}")
    try:
        if _load_ocb1_state().get("ocb1_override_state") == OCB1_OVERRIDE_ACTIVE:
            core.release_adc_ocb1_override()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"OCB1_RELEASE:{type(exc).__name__}:{exc}")
    try:
        production_clock = _production_clock_selection(_body(saved_request))
        result = _apply_clock_profile(
            controller,
            saved_request,
            profile_id=production_clock["profile_id"],
            sample_rate_msps=sample_rate_msps,
            center_mhz=center_mhz,
        )
        live_clock = dict(result["clock"])
        readback_errors = _production_clock_readback_errors(
            production_clock, live_clock
        )
        if readback_errors:
            raise RuntimeError(
                "production clock recovery readback failed: "
                f"errors={readback_errors}; live={live_clock}"
            )
        _mark_ocb1_dynamic()
        _mark_clock_production(
            production_clock,
            live=live_clock,
            sample_rate_msps=sample_rate_msps,
            center_mhz=center_mhz,
        )
    except Exception as exc:  # noqa: BLE001
        errors.append(f"PRODUCTION_CLOCK_RESTORE:{type(exc).__name__}:{exc}")
    else:
        try:
            _mute_all_dac(controller, center_mhz)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"DAC_MUTE:{type(exc).__name__}:{exc}")
    if errors:
        _persist_clock_diagnostic_state(
            {
                **_load_clock_diagnostic_state(),
                "state": "FAULT_LATCHED",
                "clock_transaction_id": None,
                "clock_transaction_valid": False,
                "restore_required": True,
                "fault": errors,
            }
        )
    return errors


def _clock_diagnostic_status(request: dict[str, Any]) -> dict[str, Any]:
    controller = _controller(request)
    core_status = controller.require_core().read_status()
    return {
        **_clock_diagnostic_status_snapshot(controller, include_registers=True),
        "core_version": f"0x{int(core_status.get('core_version', 0)):08x}",
        "board_id": int(core_status.get("board_id", 0)),
        "bitstream_sha256": str(_bitstream(request)["sha256"]).lower(),
        "mts": _mts_summary(
            controller.require_core(),
            core_version=f"0x{int(core_status.get('core_version', 0)):08x}",
        ),
    }


def _clock_diagnostic_prepare(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    board_id = _expected_board(controller, body)
    _require_clock_diagnostic_quiescent(controller, body)
    current_state = _load_clock_diagnostic_state()
    attempt_kind = str(body.get("attempt_kind", "overlay_reload")).strip().lower()
    repeat_active = (
        attempt_kind == "rfdc_reset"
        and current_state.get("state") == "ACTIVE"
        and current_state.get("clock_transaction_valid") is True
        and str(current_state.get("profile_id")) == str(body.get("profile_id"))
    )
    if current_state.get("state") != "PRODUCTION" and not repeat_active:
        raise HelperError(
            "CLOCK_DIAGNOSTIC_STATE_CONFLICT",
            "diagnostic prepare requires production state, or an active matching profile for rfdc_reset",
            exit_code=EXIT_STATE_CONFLICT,
            details={"clock_diagnostic": current_state},
        )
    profile_id = str(body["profile_id"])
    if profile_id not in CLOCK_DIAGNOSTIC_PROFILES:
        raise HelperError(
            "CLOCK_DIAGNOSTIC_PROFILE_INVALID",
            f"unsupported clock diagnostic profile {profile_id!r}",
            exit_code=EXIT_INVALID,
        )
    sample_rate_msps = int(body["sample_rate_msps"])
    if sample_rate_msps not in (160, 320):
        raise HelperError(
            "CLOCK_DIAGNOSTIC_SAMPLE_RATE_INVALID",
            "sample_rate_msps must be 160 or 320",
            exit_code=EXIT_INVALID,
        )
    center_mhz = float(body["center_mhz"])
    if not math.isfinite(center_mhz):
        raise HelperError(
            "CLOCK_DIAGNOSTIC_CENTER_INVALID",
            "center_mhz must be finite",
            exit_code=EXIT_INVALID,
        )
    saved_request = _load_saved_configure_request()
    saved_board = int(_body(saved_request)["board_id"])
    if saved_board != board_id:
        raise HelperError(
            "CLOCK_DIAGNOSTIC_CONFIGURE_REQUIRED",
            "saved production CONFIGURE belongs to a different board_id",
            exit_code=EXIT_STATE_CONFLICT,
            details={"saved_board_id": saved_board, "actual_board_id": board_id},
        )
    target_mode = str(body.get("mts_target_mode", "catalog")).strip().lower()
    if target_mode not in ("catalog", "discovery", "fixed"):
        raise HelperError(
            "CLOCK_DIAGNOSTIC_TARGET_MODE_INVALID",
            "mts_target_mode must be catalog, discovery, or fixed",
            exit_code=EXIT_INVALID,
        )
    adc_target: int | None = None
    dac_target: int | None = None
    if target_mode == "discovery":
        adc_target = -1
        dac_target = -1
    elif target_mode == "fixed":
        adc_target = int(body["mts_adc_target_latency"])
        dac_target = int(body["mts_dac_target_latency"])
        if adc_target < 0 or dac_target < 0:
            raise HelperError(
                "CLOCK_DIAGNOSTIC_TARGET_INVALID",
                "fixed MTS targets must be non-negative",
                exit_code=EXIT_INVALID,
            )
    try:
        negative_control: dict[str, Any] | None = None
        if bool(body.get("verify_sysref_negative_control", False)):
            if not _is_external_request_clock_profile(profile_id):
                raise ValueError(
                    "SYSREF negative control is only valid for the external request profile"
                )
            negative_seed = _apply_clock_profile(
                controller,
                saved_request,
                profile_id=profile_id,
                sample_rate_msps=sample_rate_msps,
                center_mhz=center_mhz,
                mts_adc_target_latency=adc_target,
                mts_dac_target_latency=dac_target,
            )
            core = controller.require_core()
            core.stop()
            core.clock.set_sysref(False)
            original_set_sysref = core.clock.set_sysref
            started = time.monotonic()
            timed_out = False
            forced_result: dict[str, Any] | None = None
            forced_error: str | None = None

            def timeout_handler(_signum: int, _frame: Any) -> None:
                raise TimeoutError("MTS did not complete with SYSREF_REQ held low")

            previous_handler = signal.signal(signal.SIGALRM, timeout_handler)
            core.clock.set_sysref = lambda _enable: original_set_sysref(False)
            native_stdout = ""
            with tempfile.TemporaryFile(mode="w+b") as native_output:
                sys.stdout.flush()
                saved_stdout_fd = os.dup(1)
                os.dup2(native_output.fileno(), 1)
                try:
                    try:
                        signal.setitimer(signal.ITIMER_REAL, 15.0)
                        forced_result = core._run_rfdc_mts_sequence(
                            required=False,
                            adc_target_latency=-1,
                            dac_target_latency=-1,
                        )
                    except TimeoutError as exc:
                        timed_out = True
                        forced_error = str(exc)
                    except Exception as exc:  # noqa: BLE001 - expected negative path
                        forced_error = f"{type(exc).__name__}: {exc}"
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0.0)
                    signal.signal(signal.SIGALRM, previous_handler)
                    core.clock.set_sysref = original_set_sysref
                    original_set_sysref(False)
                    ctypes.CDLL(None).fflush(None)
                    os.dup2(saved_stdout_fd, 1)
                    os.close(saved_stdout_fd)
                native_output.seek(0)
                native_stdout = native_output.read(32_768).decode(
                    "utf-8", errors="replace"
                )
            calls = list((forced_result or {}).get("calls", []))
            failures = list((forced_result or {}).get("failures", []))
            sync_succeeded = any(
                str(call.get("label", "")).endswith("_mts_sync")
                and int(call.get("result", 1)) == 0
                for call in calls
            )
            negative_control = {
                "sysref_request_held_low": True,
                "timeout_seconds": 15.0,
                "timed_out": timed_out,
                "elapsed_seconds": time.monotonic() - started,
                # The bounded low-request MTS runs against the just-qualified
                # tile state.  Reset is intentionally deferred to the normal
                # high-request apply below: this RFDC restart sequencer itself
                # waits for SYSREF at state 6 when the request is held low.
                "reset_calls": [],
                "reset_after_negative_control": "performed_by_final_qualified_apply",
                "qualified_seed": {
                    "clock": negative_seed["clock"],
                    "mts": negative_seed["mts"],
                    "pre_clock_tile_shutdown_calls": negative_seed[
                        "pre_clock_tile_shutdown_calls"
                    ],
                },
                "result": forced_result,
                "error": forced_error,
                "vendor_stdout": native_stdout,
                "passed": bool(timed_out or forced_error or failures or not sync_succeeded),
            }
            if not negative_control["passed"]:
                raise RuntimeError(
                    "MTS unexpectedly succeeded while external request SYSREF was held low"
                )
        apply_function = (
            _repeat_active_clock_profile_mts if attempt_kind == "rfdc_reset" else _apply_clock_profile
        )
        result = apply_function(
            controller,
            saved_request,
            profile_id=profile_id,
            sample_rate_msps=sample_rate_msps,
            center_mhz=center_mhz,
            mts_adc_target_latency=adc_target,
            mts_dac_target_latency=dac_target,
        )
        core = controller.require_core()
        live = dict(result["clock"])
        expected_reference = (
            "external_gpsdo"
            if CLOCK_DIAGNOSTIC_PROFILES[profile_id][0] == "external_10mhz"
            else "onboard_tcxo"
        )
        errors: list[str] = []
        if str(live.get("profile_id")) != profile_id:
            errors.append("PROFILE_READBACK_MISMATCH")
        if str(live.get("clock_reference")) != expected_reference:
            errors.append("REFERENCE_READBACK_MISMATCH")
        if int(live.get("pll1_lock", 0)) != 1:
            errors.append("PLL1_NOT_LOCKED")
        if int(live.get("pll2_lock", 0)) != 1:
            errors.append("PLL2_NOT_LOCKED")
        policy = CLOCK_DIAGNOSTIC_PROFILES[profile_id][1]
        if str(live.get("sysref_policy")) != policy:
            errors.append("SYSREF_POLICY_READBACK_MISMATCH")
        capture = _read_sysref_capture_evidence(core)
        if policy == "mts_only" and (
            int(live.get("sysref_request_gpio", -1)) != 0
            or bool(live.get("sysref_output_expected_on", True))
        ):
            errors.append("SYSREF_NOT_OFF_AFTER_MTS")
        if bool(capture.get("supported")):
            if capture.get("observation_error"):
                errors.append("SYSREF_CAPTURE_OBSERVATION_FAILED")
            elif policy == "mts_only" and bool(capture.get("running")):
                errors.append("PHYSICAL_SYSREF_NOT_OFF_AFTER_MTS")
            elif policy == "continuous" and not bool(capture.get("running")):
                errors.append("PHYSICAL_SYSREF_NOT_RUNNING")
        if errors:
            raise RuntimeError(f"clock diagnostic readback failed: {errors}; live={live}")
        transaction_id = f"clock-{secrets.token_hex(16)}"
        mts = dict(result["mts"])
        state = _persist_clock_diagnostic_state(
            {
                "schema_version": 1,
                "state": "ACTIVE",
                "clock_transaction_id": transaction_id,
                "clock_transaction_valid": True,
                "profile_id": profile_id,
                "profile_sha256": live.get("profile_sha256"),
                "clock_reference": expected_reference,
                "sysref_policy": policy,
                "sample_rate_msps": sample_rate_msps,
                "center_mhz": center_mhz,
                "restore_required": False,
                "invalid_reason": None,
                "fault": None,
                "board_id": board_id,
                "bitstream_sha256": str(_bitstream(request)["sha256"]).lower(),
                "mts_target_mode": target_mode,
                "attempt_kind": attempt_kind,
                "mts": mts,
                "sysref_negative_control": negative_control,
                "sysref_capture": capture,
                "sysref_running_capture": result.get("sysref_running_capture"),
                "created_at_unix_ms": time.time_ns() // 1_000_000,
            }
        )
        return {
            "prepared": True,
            "clock_transaction_id": transaction_id,
            "clock_diagnostic": {**state, "live": live, "integrity_ok": True},
            "mts": mts,
            "sysref_negative_control": negative_control,
            "attempt_kind": attempt_kind,
            "sysref_capture": capture,
            "sysref_running_capture": result.get("sysref_running_capture"),
            "snapshot": _status_snapshot(controller),
        }
    except Exception as exc:
        recovery_errors = _recover_clock_diagnostic_failure(
            request,
            controller,
            saved_request=saved_request,
            sample_rate_msps=sample_rate_msps,
            center_mhz=center_mhz,
        )
        raise HelperError(
            "CLOCK_DIAGNOSTIC_PREPARE_FAILED",
            str(exc),
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"recovery_errors": recovery_errors},
        ) from exc


def _clock_diagnostic_restore(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    _require_clock_diagnostic_quiescent(controller, body)
    saved_request = _load_saved_configure_request()
    saved_profile = _body(saved_request)["profile"]
    sample_rate_msps = int(saved_profile["sample_rate_msps"])
    center_mhz = float(saved_profile["center_mhz"])
    production_clock = _production_clock_selection(_body(saved_request))
    try:
        result = _apply_clock_profile(
            controller,
            saved_request,
            profile_id=production_clock["profile_id"],
            sample_rate_msps=sample_rate_msps,
            center_mhz=center_mhz,
        )
        live = dict(result["clock"])
        readback_errors = _production_clock_readback_errors(
            production_clock, live
        )
        if readback_errors:
            raise RuntimeError(
                "production clock restore readback failed: "
                f"errors={readback_errors}; live={live}"
            )
        state = _mark_clock_production(
            production_clock,
            live=live,
            sample_rate_msps=sample_rate_msps,
            center_mhz=center_mhz,
        )
        _mark_ocb1_dynamic()
        return {
            "restored": True,
            "clock_diagnostic": {**state, "live": live, "integrity_ok": True},
            "mts": result["mts"],
            "snapshot": _status_snapshot(controller),
        }
    except Exception as exc:
        _persist_clock_diagnostic_state(
            {
                **_load_clock_diagnostic_state(),
                "state": "FAULT_LATCHED",
                "clock_transaction_id": None,
                "clock_transaction_valid": False,
                "restore_required": True,
                "fault": f"{type(exc).__name__}: {exc}",
            }
        )
        raise HelperError(
            "CLOCK_DIAGNOSTIC_RESTORE_FAILED",
            str(exc),
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
        ) from exc


def _calibration_status(request: dict[str, Any]) -> dict[str, Any]:
    controller = _controller(request)
    status = controller.require_core().read_status()
    return {
        **_calibration_snapshot(controller),
        "core_version": f"0x{int(status.get('core_version', 0)):08x}",
        "board_id": int(status.get("board_id", 0)),
        "bitstream_sha256": str(_bitstream(request)["sha256"]).lower(),
        "mts": _mts_summary(
            controller.require_core(),
            core_version=f"0x{int(status.get('core_version', 0)):08x}",
        ),
        "ocb1": _ocb1_status_snapshot(controller),
    }


def _ocb1_status(request: dict[str, Any]) -> dict[str, Any]:
    controller = _controller(request)
    status = controller.require_core().read_status()
    return {
        **_ocb1_status_snapshot(controller),
        "core_version": f"0x{int(status.get('core_version', 0)):08x}",
        "board_id": int(status.get("board_id", 0)),
        "bitstream_sha256": str(_bitstream(request)["sha256"]).lower(),
        "mts": _mts_summary(
            controller.require_core(),
            core_version=f"0x{int(status.get('core_version', 0)):08x}",
        ),
    }


def _require_ocb1_quiescent(
    controller: FEngineController, body: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], float]:
    if body.get("receiver_stream_accepting") is not False:
        raise HelperError(
            "OCB1_RECEIVER_QUIESCENCE_REQUIRED",
            "caller must prove receiver_stream_accepting=false",
            exit_code=EXIT_STATE_CONFLICT,
        )
    status, dac, center_mhz = _require_calibration_quiescent(
        controller,
        allow_training_dac=False,
    )
    if bool(status.get("streaming", 0)):
        raise HelperError(
            "OCB1_STATE_CONFLICT",
            "OCB1 control requires streaming=false",
            exit_code=EXIT_STATE_CONFLICT,
        )
    return status, dac, center_mhz


def _recover_ocb1_failure(
    request: dict[str, Any], controller: FEngineController, center_mhz: float
) -> list[str]:
    errors: list[str] = []
    for label, action in (
        ("STOP", controller.stop_and_verify),
        ("DAC_MUTE", lambda: _mute_all_dac(controller, center_mhz)),
        ("OCB1_RELEASE", controller.require_core().release_adc_ocb1_override),
    ):
        try:
            action()
        except Exception as exc:  # noqa: BLE001 - preserve every recovery fault
            errors.append(f"{label}:{type(exc).__name__}:{exc}")
    try:
        saved = json.loads(LAST_CONFIGURE_REQUEST_PATH.read_text(encoding="utf-8"))
        if not isinstance(saved, dict):
            raise ValueError("saved configure request is not an object")
        with _configure_hardware_guard(True):
            _configure(saved)
    except Exception as exc:  # noqa: BLE001 - failure is latched below
        errors.append(f"RECONFIGURE_MTS:{type(exc).__name__}:{exc}")
    if errors:
        _persist_ocb1_state(
            {
                **_load_ocb1_state(),
                "ocb1_override_state": OCB1_FAULT_LATCHED,
                "ocb1_transaction_id": None,
                "ocb1_transaction_valid": False,
                "ocb1_restore_required": True,
                "fault": errors,
            }
        )
    return errors


def _ocb1_snapshot_override(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    _status, dac, center_mhz = _require_ocb1_quiescent(controller, body)
    before_state = _load_ocb1_state()
    if before_state.get("ocb1_override_state") != OCB1_DYNAMIC:
        raise HelperError(
            "OCB1_STATE_CONFLICT",
            "OCB1 snapshot override requires DYNAMIC state after a fresh CONFIGURE/MTS",
            exit_code=EXIT_STATE_CONFLICT,
            details={"ocb1": before_state},
        )
    before_calibration = controller.require_core().read_adc_calibration_status(require=True)
    if int(before_calibration.get("frozen_adc_mask", -1)) != 0:
        raise HelperError(
            "OCB1_CALIBRATION_FREEZE_CONFLICT",
            "GCB/TSCB freeze mask must remain 0x00 for the OCB1 experiment",
            exit_code=EXIT_STATE_CONFLICT,
            details={"calibration": before_calibration},
        )
    try:
        result = controller.require_core().set_adc_ocb1_snapshot_override()
        transaction_id = f"ocb1-{secrets.token_hex(16)}"
        state = _persist_ocb1_state(
            {
                "schema_version": 1,
                "ocb1_override_state": OCB1_OVERRIDE_ACTIVE,
                "ocb1_override_adc_mask": 0xFF,
                "ocb1_transaction_id": transaction_id,
                "ocb1_transaction_valid": True,
                "ocb1_snapshot_sha256": result["snapshot_sha256"],
                "ocb1_current_sha256": result["current_sha256"],
                "ocb1_restore_required": False,
                "fault": None,
                "created_at_unix_ms": time.time_ns() // 1_000_000,
                "board_id": int(body["expected_board_id"]),
                "bitstream_sha256": str(_bitstream(request)["sha256"]).lower(),
            }
        )
        return {
            "updated": True,
            "dac": dac,
            "ocb1": {**state, **result},
            "snapshot": _status_snapshot(controller),
        }
    except Exception as exc:
        recovery_errors = _recover_ocb1_failure(request, controller, center_mhz)
        raise HelperError(
            "RFDC_OCB1_OVERRIDE_FAILED",
            str(exc),
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"recovery_errors": recovery_errors},
        ) from exc


def _ocb1_release(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    _status, dac, center_mhz = _require_ocb1_quiescent(controller, body)
    before = _load_ocb1_state()
    if before.get("ocb1_override_state") != OCB1_OVERRIDE_ACTIVE:
        raise HelperError(
            "OCB1_STATE_CONFLICT",
            "OCB1 release requires an active snapshot override",
            exit_code=EXIT_STATE_CONFLICT,
            details={"ocb1": before},
        )
    supplied = body.get("ocb1_transaction_id")
    if not supplied or str(supplied) != str(before.get("ocb1_transaction_id")):
        raise HelperError(
            "OCB1_TRANSACTION_REQUIRED",
            "release requires the matching active ocb1_transaction_id",
            exit_code=EXIT_STATE_CONFLICT,
        )
    try:
        release = controller.require_core().release_adc_ocb1_override()
        state = _persist_ocb1_state(
            {
                **before,
                "ocb1_override_state": OCB1_RECONFIGURE_REQUIRED,
                "ocb1_override_adc_mask": 0,
                "ocb1_transaction_id": None,
                "ocb1_transaction_valid": False,
                "ocb1_restore_required": True,
                "invalid_reason": "OCB1_OVERRIDE_RELEASED",
            }
        )
        return {
            "updated": True,
            "dac": dac,
            "release": release,
            "ocb1": state,
            "required_action": "fresh CONFIGURE/MTS",
            "snapshot": _status_snapshot(controller),
        }
    except Exception as exc:
        recovery_errors = _recover_ocb1_failure(request, controller, center_mhz)
        raise HelperError(
            "RFDC_OCB1_RELEASE_FAILED",
            str(exc),
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"recovery_errors": recovery_errors},
        ) from exc


def _require_calibration_quiescent(
    controller: FEngineController,
    *,
    allow_training_dac: bool,
    training_amplitude_percent: float | None = None,
) -> tuple[dict[str, Any], dict[str, Any], float]:
    core = controller.require_core()
    status = core.read_status()
    if bool(status.get("streaming", 0)):
        raise HelperError(
            "CALIBRATION_STATE_CONFLICT",
            "RFDC calibration control requires science streaming to be stopped",
            exit_code=EXIT_STATE_CONFLICT,
        )
    sync = core.read_scheduled_sync_status()
    if any(bool(sync.get(name, False)) for name in ("prepared", "armed", "selected")):
        raise HelperError(
            "CALIBRATION_STATE_CONFLICT",
            "RFDC calibration control is blocked while scheduled sync is prepared or armed",
            exit_code=EXIT_STATE_CONFLICT,
            details={"scheduled_sync": sync},
        )
    centers = [
        float(item["frequency_mhz"])
        for item in core.read_rfdc_mixer_frequencies().get("mixers", [])
        if item.get("kind") == "dac" and float(item.get("frequency_mhz", 0.0)) > 0.0
    ]
    if len(centers) != 8 or max(centers) - min(centers) > 1.0e-6:
        raise HelperError(
            "CALIBRATION_STATE_CONFLICT",
            "all eight DAC mixer centers must be available and identical",
            exit_code=EXIT_STATE_CONFLICT,
            details={"dac_centers_mhz": centers},
        )
    center_mhz = sum(centers) / len(centers)
    dac = controller.read_dac_channels(center_mhz=center_mhz)
    channels = list(dac.get("channels", []))
    muted = int(dac.get("enable_mask", 0)) == 0 and len(channels) == 8 and all(
        not bool(item.get("enabled", False))
        and int(item.get("amplitude_code", 0)) == 0
        and abs(float(item.get("amplitude_percent", 0.0))) <= 1.0e-9
        for item in channels
    )
    if not muted and not allow_training_dac:
        raise HelperError(
            "CALIBRATION_DAC_NOT_MUTED",
            "RFDC calibration control requires all eight DAC channels to be muted",
            exit_code=EXIT_STATE_CONFLICT,
            details={"dac": dac},
        )
    if allow_training_dac:
        if training_amplitude_percent is None:
            raise HelperError(
                "CALIBRATION_TRAINING_AMPLITUDE_REQUIRED",
                "training_amplitude_percent is required while the training DAC is active",
                exit_code=EXIT_INVALID,
            )
        expected_amplitude = float(training_amplitude_percent)
        if not 0.0 < expected_amplitude <= 100.0:
            raise HelperError(
                "CALIBRATION_TRAINING_AMPLITUDE_INVALID",
                "training_amplitude_percent must be within (0, 100]",
                exit_code=EXIT_INVALID,
            )
        expected_frequency = center_mhz + 60.0
        valid_training = int(dac.get("enable_mask", 0)) == 0xFF and len(channels) == 8 and all(
            bool(item.get("enabled", False))
            and abs(float(item.get("rf_frequency_mhz", 0.0)) - expected_frequency) <= 1.0e-6
            and abs(float(item.get("amplitude_percent", 0.0)) - expected_amplitude) <= 0.01
            for item in channels
        )
        if not valid_training:
            raise HelperError(
                "CALIBRATION_TRAINING_DAC_INVALID",
                "training requires all eight DACs at center+60 MHz and the declared amplitude",
                exit_code=EXIT_STATE_CONFLICT,
                details={
                    "center_mhz": center_mhz,
                    "expected_frequency_mhz": expected_frequency,
                    "expected_amplitude_percent": expected_amplitude,
                    "dac": dac,
                },
            )
    return status, dac, center_mhz


def _mute_all_dac(controller: FEngineController, center_mhz: float) -> dict[str, Any]:
    _load_control()
    assert DacChannelConfig is not None
    channels = tuple(
        DacChannelConfig(
            enabled=False,
            rf_frequency_mhz=float(center_mhz),
            amplitude=0.0,
            phase_deg=0.0,
        )
        for _ in range(8)
    )
    return controller.apply_dac_live(channels, center_mhz=float(center_mhz))


def _calibration_set(request: dict[str, Any], *, freeze: bool) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    training = bool(body.get("training_dac_active", False))
    _status, dac_before, center_mhz = _require_calibration_quiescent(
        controller,
        allow_training_dac=training and freeze,
        training_amplitude_percent=(
            float(body["training_amplitude_percent"])
            if training and freeze
            else None
        ),
    )
    try:
        result = controller.require_core().set_adc_calibration_freeze(bool(freeze))
        mute_result = _mute_all_dac(controller, center_mhz) if training else None
        return {
            "updated": True,
            "requested_freeze": bool(freeze),
            "training_dac_active": training,
            "dac_before": dac_before,
            "dac_after_training": mute_result,
            "calibration": result,
            "snapshot": _status_snapshot(controller),
        }
    except Exception as exc:
        cleanup_errors: list[str] = []
        try:
            controller.stop_and_verify()
        except Exception as cleanup:
            cleanup_errors.append(f"STOP: {type(cleanup).__name__}: {cleanup}")
        try:
            _mute_all_dac(controller, center_mhz)
        except Exception as cleanup:
            cleanup_errors.append(f"DAC_MUTE: {type(cleanup).__name__}: {cleanup}")
        raise HelperError(
            "RFDC_CALIBRATION_UPDATE_FAILED",
            str(exc),
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"requested_freeze": bool(freeze), "cleanup_errors": cleanup_errors},
        ) from exc


def _calibration_freeze(request: dict[str, Any]) -> dict[str, Any]:
    return _calibration_set(request, freeze=True)


def _calibration_unfreeze(request: dict[str, Any]) -> dict[str, Any]:
    return _calibration_set(request, freeze=False)


def _calibration_preview(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    status, dac, _center_mhz = _require_calibration_quiescent(
        controller,
        allow_training_dac=bool(body.get("training_dac_active", False)),
        training_amplitude_percent=(
            float(body["training_amplitude_percent"])
            if bool(body.get("training_dac_active", False))
            else None
        ),
    )
    core = controller.require_core()
    if not hasattr(core, "capture_preview_calibration_quiescent"):
        raise HelperError(
            "CALIBRATION_PREVIEW_UNAVAILABLE",
            "the board helper has no dry-run calibration preview transaction",
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
        )
    preview = core.capture_preview_calibration_quiescent(
        n=1024,
        input_mask=0xFF,
        timeout=1.0,
    )
    channels = []
    for adc in range(8):
        samples = preview["iq"][adc]
        pairs = samples.tolist() if hasattr(samples, "tolist") else list(samples)
        powers = [int(i_value) ** 2 + int(q_value) ** 2 for i_value, q_value in pairs]
        rms_code = math.sqrt(sum(powers) / max(len(powers), 1))
        max_abs = max(
            (max(abs(int(i_value)), abs(int(q_value))) for i_value, q_value in pairs),
            default=0,
        )
        channels.append(
            {
                "adc": adc,
                "sample_count": len(pairs),
                "rms_code": rms_code,
                "rms_dbfs": 20.0 * math.log10(max(rms_code / 32768.0, 1.0e-12)),
                "max_abs_code": max_abs,
                "peak_dbfs": 20.0 * math.log10(max(max_abs / 32768.0, 1.0e-12)),
                "clipped": max_abs >= 32760,
            }
        )
    return {
        "captured": True,
        "streaming": bool(status.get("streaming", 0)),
        "science_udp_stopped": not bool(status.get("streaming", 0)),
        "dac": dac,
        "sample0": int(preview["sample0"]),
        "sample_rate_hz": int(preview["sample_rate_hz"]),
        "dry_run": preview.get("calibration_dry_run"),
        "channels": channels,
    }


def _calibration_train_freeze(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    if not bool(body.get("training_dac_active", False)):
        raise HelperError(
            "CALIBRATION_TRAINING_DAC_REQUIRED",
            "train-freeze requires training_dac_active=true and the fixed all-eight tone",
            exit_code=EXIT_INVALID,
        )
    training_amplitude_percent = float(body["training_amplitude_percent"])
    controller = _controller(request)
    _expected_board(controller, body)
    _status, dac_before, center_mhz = _require_calibration_quiescent(
        controller,
        allow_training_dac=True,
        training_amplitude_percent=training_amplitude_percent,
    )
    core = controller.require_core()
    try:
        preview = core.capture_preview_calibration_quiescent(
            n=1024,
            input_mask=0xFF,
            timeout=1.0,
        )
        levels = []
        for adc in range(8):
            samples = preview["iq"][adc]
            pairs = samples.tolist() if hasattr(samples, "tolist") else list(samples)
            powers = [int(i_value) ** 2 + int(q_value) ** 2 for i_value, q_value in pairs]
            rms_code = math.sqrt(sum(powers) / max(len(powers), 1))
            max_abs = max(
                (max(abs(int(i_value)), abs(int(q_value))) for i_value, q_value in pairs),
                default=0,
            )
            rms_dbfs = 20.0 * math.log10(max(rms_code / 32768.0, 1.0e-12))
            peak_dbfs = 20.0 * math.log10(max(max_abs / 32768.0, 1.0e-12))
            levels.append(
                {
                    "adc": adc,
                    "rms_code": rms_code,
                    "rms_dbfs": rms_dbfs,
                    "max_abs_code": max_abs,
                    "peak_dbfs": peak_dbfs,
                    "clipped": max_abs >= 32760,
                }
            )
        bad_levels = [
            item
            for item in levels
            if item["clipped"]
            or not CALIBRATION_ENGINEERING_MIN_DBFS
            <= float(item["rms_dbfs"])
            <= CALIBRATION_ENGINEERING_MAX_DBFS
            or float(item["peak_dbfs"]) >= CALIBRATION_PEAK_MAX_DBFS
        ]
        if bad_levels:
            raise RuntimeError(
                f"CALIBRATION_TRAINING_LEVEL_FAILED: channels={bad_levels}"
            )
        convergence = core.wait_adc_calibration_convergence(
            poll_hz=5.0,
            stable_seconds=2.0,
            timeout_seconds=30.0,
            median_delta_lsb=1,
            p95_delta_lsb=4,
            max_delta_lsb=32,
        )
        frozen = core.set_adc_calibration_freeze(True)
        muted = _mute_all_dac(controller, center_mhz)
        return {
            "trained_and_frozen": True,
            "center_mhz": center_mhz,
            "tone_frequency_mhz": center_mhz + 60.0,
            "amplitude_percent": training_amplitude_percent,
            "level_policy": {
                "source": "AMD PG269 GCB/TSCB minimum input power",
                "official_min_dbfs": CALIBRATION_OFFICIAL_MIN_DBFS,
                "engineering_min_dbfs": CALIBRATION_ENGINEERING_MIN_DBFS,
                "engineering_max_dbfs": CALIBRATION_ENGINEERING_MAX_DBFS,
                "peak_max_dbfs": CALIBRATION_PEAK_MAX_DBFS,
            },
            "dac_before": dac_before,
            "preview": {
                "sample0": int(preview["sample0"]),
                "sample_rate_hz": int(preview["sample_rate_hz"]),
                "dry_run": preview.get("calibration_dry_run"),
                "channels": levels,
            },
            "convergence": convergence,
            "calibration": frozen,
            "dac_after": muted,
            "snapshot": _status_snapshot(controller),
        }
    except Exception as exc:
        cleanup_errors: list[str] = []
        try:
            core.set_adc_calibration_freeze(False)
        except Exception as cleanup:
            cleanup_errors.append(f"UNFREEZE: {type(cleanup).__name__}: {cleanup}")
        try:
            controller.stop_and_verify()
        except Exception as cleanup:
            cleanup_errors.append(f"STOP: {type(cleanup).__name__}: {cleanup}")
        try:
            _mute_all_dac(controller, center_mhz)
        except Exception as cleanup:
            cleanup_errors.append(f"DAC_MUTE: {type(cleanup).__name__}: {cleanup}")
        raise HelperError(
            "RFDC_CALIBRATION_TRAINING_FAILED",
            str(exc),
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"cleanup_errors": cleanup_errors},
        ) from exc


def _diagnostic_fingerprint(controller: FEngineController) -> dict[str, Any]:
    """Fingerprint state that output-load and DAC-power interventions may not alter."""
    core = controller.require_core()
    status = core.read_status()
    core_version = f"0x{int(status.get('core_version', 0)):08x}"
    mts = _load_mts_summary(core_version=core_version) or _mts_summary(
        core, core_version=core_version
    )
    mixers = core.read_rfdc_mixer_frequencies()
    clock = core.read_lmk_status(include_registers=False)
    protected = {
        "core_version": core_version,
        "mts": mts,
        "mixers": mixers,
        "clock_profile_id": clock.get("profile_id"),
        "clock_profile_sha256": clock.get("profile_sha256"),
        "sysref_policy": clock.get("sysref_policy"),
        "pfb_nchan": int(status.get("pfb_nchan", 0)),
        "pfb_taps": int(status.get("pfb_taps", 0)),
        "pfb_coefficient_id": int(status.get("pfb_coeff_active_id", 0)),
        "pfb_coefficient_crc32": int(status.get("pfb_coeff_crc32", 0)),
        "fft_shift": int(status.get("pfb_fft_shift", 0)),
    }
    encoded = json.dumps(protected, sort_keys=True, separators=(",", ":")).encode()
    return {"sha256": hashlib.sha256(encoded).hexdigest(), "protected": protected}


def _require_diagnostic_quiescent(
    controller: FEngineController, body: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], float]:
    if body.get("receiver_stream_accepting") is not False:
        raise HelperError(
            "DIAGNOSTIC_RECEIVER_QUIESCENCE_REQUIRED",
            "caller must prove receiver_stream_accepting=false",
            exit_code=EXIT_STATE_CONFLICT,
        )
    status, dac, center_mhz = _require_calibration_quiescent(
        controller, allow_training_dac=False
    )
    calibration = controller.require_core().read_adc_calibration_status(require=True)
    if int(calibration.get("frozen_adc_mask", -1)) != 0:
        raise HelperError(
            "DIAGNOSTIC_CALIBRATION_STATE_CONFLICT",
            "diagnostic interventions require freeze mask 0x00",
            exit_code=EXIT_STATE_CONFLICT,
            details={"calibration": calibration},
        )
    ocb1 = _ocb1_status_snapshot(controller)
    if str(ocb1.get("ocb1_override_state")) != OCB1_DYNAMIC:
        raise HelperError(
            "DIAGNOSTIC_OCB1_STATE_CONFLICT",
            "diagnostic interventions require dynamic OCB1",
            exit_code=EXIT_STATE_CONFLICT,
            details={"ocb1": ocb1},
        )
    clock = _clock_diagnostic_status_snapshot(controller, include_registers=False)
    if str(clock.get("state")) != "PRODUCTION" or not bool(clock.get("integrity_ok")):
        raise HelperError(
            "DIAGNOSTIC_CLOCK_STATE_CONFLICT",
            "diagnostic interventions require the production clock profile",
            exit_code=EXIT_STATE_CONFLICT,
            details={"clock": clock},
        )
    return status, dac, center_mhz


def _output_load_status_snapshot(controller: FEngineController) -> dict[str, Any]:
    state = _load_output_load_state()
    status = controller.require_core().read_status()
    profile = _profile_name(status)
    fingerprint = _diagnostic_fingerprint(controller)
    integrity_errors: list[str] = []
    if state.get("state") == OUTPUT_LOAD_ACTIVE:
        if str(profile.get("mode")) != str(state.get("mode")):
            integrity_errors.append("OUTPUT_MODE_CHANGED")
        if str(fingerprint["sha256"]) != str(state.get("mts_fingerprint")):
            integrity_errors.append("PROTECTED_CONFIGURATION_CHANGED")
    return {
        **state,
        "live_mode": profile.get("mode"),
        "live_sample_rate_msps": profile.get("sample_rate_msps"),
        "live_fingerprint": fingerprint,
        "integrity_ok": not integrity_errors,
        "integrity_errors": integrity_errors,
    }


def _apply_output_load_mode(
    controller: FEngineController, mode: str
) -> dict[str, Any]:
    if mode not in ("spec_only", "time_spec"):
        raise HelperError(
            "OUTPUT_LOAD_MODE_INVALID",
            "mode must be spec_only or time_spec",
            exit_code=EXIT_INVALID,
        )
    core = controller.require_core()
    current = _profile_name(core.read_status())
    if int(current.get("sample_rate_msps") or 0) != 160:
        raise HelperError(
            "OUTPUT_LOAD_RATE_INVALID",
            "output-load diagnostics are only qualified at 160 MS/s",
            exit_code=EXIT_STATE_CONFLICT,
            details={"profile": current},
        )
    saved = _load_saved_configure_request()
    endpoints = sorted(_body(saved)["endpoints"], key=lambda row: int(row["endpoint_id"]))
    time_endpoints = []
    for item in endpoints[:8]:
        time_endpoints.append(
            {
                "id": int(item["endpoint_id"]),
                "enable": mode == "time_spec",
                "ip": str(item["destination_ip"]),
                "mac": str(item["destination_mac"]),
                "dst_port": int(item["destination_port"]),
                "src_port": int(item["source_port"]),
            }
        )
    core.configure_tx_endpoints(time_endpoints)
    # The wide TIME packetizer receives one 8-input vector per beat.  Its
    # route lookup therefore matches the aggregate 0x00ff input mask once;
    # SCIENCE_TIME_MULTIFLOW_CONTROL then rotates the resulting packets over
    # endpoints 0..7.  Eight one-bit routes never match the aggregate mask and
    # produce a real route miss/drop on every TIME frame.
    core.configure_time_routes(
        [
            {
                "id": 0,
                "enable": True,
                "endpoint_id": 0,
                "input_mask": 0x00FF,
            }
        ],
        clear_unlisted=True,
    )
    applied = core.configure_science_output(
        160,
        mode,
        force_dry_run=False,
        cmac_enable=True,
        clear_counters=False,
        validate_live_ready=False,
    )
    live = _profile_name(core.read_status())
    if live.get("mode") != mode or int(live.get("sample_rate_msps") or 0) != 160:
        raise RuntimeError(f"output-load readback mismatch: {live}")
    endpoint_readback = core.read_tx_endpoints(range(8))
    route_readback = core.read_time_route_table()
    science_readback = core.read_science_output_status()
    if endpoint_readback != time_endpoints:
        raise RuntimeError(
            f"output-load TIME endpoint readback mismatch: requested={time_endpoints}; "
            f"actual={endpoint_readback}"
        )
    expected_routes = [
        {"id": route_id, "enable": int(route_id == 0), "endpoint_id": 0, "input_mask": 0x00FF if route_id == 0 else 0}
        for route_id in range(8)
    ]
    route_geometry = [
        {key: int(row[key]) for key in ("id", "enable", "endpoint_id", "input_mask")}
        for row in route_readback
    ]
    if route_geometry != expected_routes:
        raise RuntimeError(
            f"output-load TIME route readback mismatch: expected={expected_routes}; "
            f"actual={route_geometry}"
        )
    if (
        int(science_readback.get("time_multiflow_enable", 0)) != 1
        or int(science_readback.get("time_multiflow_base_endpoint", -1)) != 0
        or int(science_readback.get("time_multiflow_count", 0)) != 8
    ):
        raise RuntimeError(
            f"output-load TIME multiflow readback mismatch: {science_readback}"
        )
    return {
        "applied": applied,
        "profile": live,
        "time_endpoints": time_endpoints,
        "time_endpoint_readback": endpoint_readback,
        "time_route_readback": route_readback,
        "time_multiflow_readback": {
            key: science_readback[key]
            for key in (
                "time_multiflow_enable",
                "time_multiflow_base_endpoint",
                "time_multiflow_count",
            )
        },
    }


def _output_load_apply(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    _require_diagnostic_quiescent(controller, body)
    if _load_rfdc_power_state().get("state") != RFDC_POWER_NORMAL:
        raise HelperError(
            "OUTPUT_LOAD_POWER_STATE_CONFLICT",
            "restore normal RFDC power before changing output load",
            exit_code=EXIT_STATE_CONFLICT,
        )
    before_state = _load_output_load_state()
    if before_state.get("state") != OUTPUT_LOAD_PRODUCTION:
        raise HelperError(
            "OUTPUT_LOAD_TRANSACTION_ACTIVE",
            "restore the existing output-load transaction first",
            exit_code=EXIT_STATE_CONFLICT,
            details={"output_load": before_state},
        )
    mode = str(body.get("mode", ""))
    before_fingerprint = _diagnostic_fingerprint(controller)
    before_profile = _profile_name(controller.require_core().read_status())
    try:
        applied = _apply_output_load_mode(controller, mode)
        after_fingerprint = _diagnostic_fingerprint(controller)
        if after_fingerprint["sha256"] != before_fingerprint["sha256"]:
            raise RuntimeError("output-load intervention changed MTS/NCO/PFB/clock state")
        transaction_id = f"output-load-{secrets.token_hex(16)}"
        state = _persist_output_load_state(
            {
                "state": OUTPUT_LOAD_ACTIVE,
                "output_load_transaction_id": transaction_id,
                "transaction_valid": True,
                "consumed": False,
                "mode": mode,
                "previous_mode": before_profile.get("mode"),
                "sample_rate_msps": 160,
                "mts_fingerprint": before_fingerprint["sha256"],
                "restore_required": True,
                "board_id": int(body["expected_board_id"]),
            }
        )
        return {
            "updated": True,
            "output_load_transaction_id": transaction_id,
            "output_load": state,
            "before_fingerprint": before_fingerprint,
            "after_fingerprint": after_fingerprint,
            "applied": applied,
            "snapshot": _status_snapshot(controller),
        }
    except Exception as exc:
        recovery_errors: list[str] = []
        try:
            _apply_output_load_mode(controller, str(before_profile.get("mode")))
            _mark_output_load_production()
        except Exception as cleanup:
            recovery_errors.append(f"OUTPUT_RESTORE:{type(cleanup).__name__}:{cleanup}")
            _persist_output_load_state(
                {
                    **_load_output_load_state(),
                    "state": OUTPUT_LOAD_FAULT_LATCHED,
                    "restore_required": True,
                    "fault": str(exc),
                }
            )
        raise HelperError(
            "OUTPUT_LOAD_APPLY_FAILED",
            str(exc),
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"recovery_errors": recovery_errors},
        ) from exc


def _output_load_restore(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    _require_diagnostic_quiescent(controller, body)
    state = _load_output_load_state()
    if state.get("state") == OUTPUT_LOAD_PRODUCTION:
        return {"restored": True, "already_production": True, "output_load": state}
    if state.get("state") not in (OUTPUT_LOAD_ACTIVE, OUTPUT_LOAD_RESTORE_REQUIRED):
        raise HelperError(
            "OUTPUT_LOAD_RESTORE_BLOCKED",
            "output-load state is fault-latched; full CONFIGURE is required",
            exit_code=EXIT_STATE_CONFLICT,
            details={"output_load": state},
        )
    mode = str(state.get("previous_mode") or "spec_only")
    try:
        applied = _apply_output_load_mode(controller, mode)
        restored = _mark_output_load_production()
        return {
            "restored": True,
            "applied": applied,
            "output_load": restored,
            "snapshot": _status_snapshot(controller),
        }
    except Exception as exc:
        failed = _persist_output_load_state(
            {
                **state,
                "state": OUTPUT_LOAD_FAULT_LATCHED,
                "transaction_valid": False,
                "restore_required": True,
                "fault": str(exc),
            }
        )
        raise HelperError(
            "OUTPUT_LOAD_RESTORE_FAILED",
            str(exc),
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"output_load": failed},
        ) from exc


def _rfdc_power_status(request: dict[str, Any]) -> dict[str, Any]:
    controller = _controller(request)
    return {
        **_load_rfdc_power_state(),
        "live": controller.require_core().read_rfdc_tile_power_status(),
    }


def _recover_full_production_configure(saved_request: dict[str, Any]) -> dict[str, Any]:
    result = _configure(saved_request)
    _mark_output_load_production()
    _mark_rfdc_power_normal()
    return result


def _rfdc_power_dac_shutdown(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    _require_diagnostic_quiescent(controller, body)
    if _load_output_load_state().get("state") != OUTPUT_LOAD_PRODUCTION:
        raise HelperError(
            "RFDC_POWER_OUTPUT_LOAD_CONFLICT",
            "restore output-load diagnostics before DAC shutdown",
            exit_code=EXIT_STATE_CONFLICT,
        )
    state = _load_rfdc_power_state()
    if state.get("state") != RFDC_POWER_NORMAL:
        raise HelperError(
            "RFDC_POWER_TRANSACTION_ACTIVE",
            "restore the existing RFDC power transaction first",
            exit_code=EXIT_STATE_CONFLICT,
            details={"rfdc_power": state},
        )
    saved = _load_saved_configure_request()
    before_fingerprint = _diagnostic_fingerprint(controller)
    try:
        shutdown = controller.require_core().shutdown_all_dac_tiles()
        after_fingerprint = _diagnostic_fingerprint(controller)
        if after_fingerprint["sha256"] != before_fingerprint["sha256"]:
            raise RuntimeError("DAC tile shutdown changed MTS/NCO/PFB/clock state")
        transaction_id = f"rfdc-power-{secrets.token_hex(16)}"
        persisted = _persist_rfdc_power_state(
            {
                "state": RFDC_POWER_DAC_SHUTDOWN,
                "rfdc_power_transaction_id": transaction_id,
                "transaction_valid": True,
                "consumed": False,
                "restore_required": True,
                "mts_fingerprint": before_fingerprint["sha256"],
                "board_id": int(body["expected_board_id"]),
                "live": shutdown["after"],
            }
        )
        return {
            "shutdown": True,
            "rfdc_power_transaction_id": transaction_id,
            "rfdc_power": persisted,
            "driver": shutdown,
            "before_fingerprint": before_fingerprint,
            "after_fingerprint": after_fingerprint,
            "snapshot": _status_snapshot(controller),
        }
    except Exception as exc:
        recovery_errors: list[str] = []
        try:
            controller.require_core().startup_all_dac_tiles()
        except Exception as cleanup:
            recovery_errors.append(f"DAC_STARTUP:{type(cleanup).__name__}:{cleanup}")
        try:
            _recover_full_production_configure(saved)
        except Exception as cleanup:
            recovery_errors.append(f"CONFIGURE:{type(cleanup).__name__}:{cleanup}")
            _persist_rfdc_power_state(
                {
                    **_load_rfdc_power_state(),
                    "state": RFDC_POWER_FAULT_LATCHED,
                    "transaction_valid": False,
                    "restore_required": True,
                    "fault": str(exc),
                }
            )
        raise HelperError(
            "RFDC_DAC_SHUTDOWN_FAILED",
            str(exc),
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"recovery_errors": recovery_errors},
        ) from exc


def _rfdc_power_restore(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    _require_diagnostic_quiescent(controller, body)
    state = _load_rfdc_power_state()
    if state.get("state") == RFDC_POWER_NORMAL:
        return {"restored": True, "already_normal": True, "rfdc_power": state}
    saved = _load_saved_configure_request()
    startup = None
    try:
        try:
            startup = controller.require_core().startup_all_dac_tiles()
        except Exception as startup_error:
            startup = {"ok": False, "error": f"{type(startup_error).__name__}:{startup_error}"}
        configured = _recover_full_production_configure(saved)
        verifier = _controller(request)
        live = verifier.require_core().read_rfdc_tile_power_status()
        if int(live.get("adc_enabled_mask", 0)) != 0xF or int(live.get("dac_enabled_mask", 0)) != 0xF:
            raise RuntimeError(f"RFDC tile restore readback failed: {live}")
        normal = _mark_rfdc_power_normal()
        return {
            "restored": True,
            "startup": startup,
            "configure": configured,
            "live": live,
            "rfdc_power": normal,
        }
    except Exception as exc:
        failed = _persist_rfdc_power_state(
            {
                **state,
                "state": RFDC_POWER_FAULT_LATCHED,
                "transaction_valid": False,
                "restore_required": True,
                "fault": str(exc),
            }
        )
        raise HelperError(
            "RFDC_POWER_RESTORE_FAILED",
            str(exc),
            exit_code=EXIT_HARDWARE_UNAVAILABLE,
            details={"rfdc_power": failed, "startup": startup},
        ) from exc


def _require_output_load_start_authorization(
    controller: FEngineController, body: dict[str, Any]
) -> dict[str, Any]:
    status = _output_load_status_snapshot(controller)
    requested = body.get("output_load_transaction_id")
    if status.get("state") == OUTPUT_LOAD_PRODUCTION:
        if requested not in (None, ""):
            raise HelperError(
                "OUTPUT_LOAD_TRANSACTION_UNEXPECTED",
                "output_load_transaction_id is only valid during an active output-load intervention",
                exit_code=EXIT_STATE_CONFLICT,
            )
        return status
    if status.get("state") != OUTPUT_LOAD_ACTIVE or not status.get("transaction_valid"):
        raise HelperError(
            "OUTPUT_LOAD_RESTORE_REQUIRED",
            "output-load state requires restore before START",
            exit_code=EXIT_STATE_CONFLICT,
            details={"output_load": status},
        )
    if status.get("consumed"):
        raise HelperError(
            "OUTPUT_LOAD_TRANSACTION_CONSUMED",
            "output-load transaction was already consumed",
            exit_code=EXIT_STATE_CONFLICT,
        )
    if not requested or str(requested) != str(status.get("output_load_transaction_id")):
        raise HelperError(
            "OUTPUT_LOAD_TRANSACTION_REQUIRED",
            "START requires the matching output_load_transaction_id",
            exit_code=EXIT_STATE_CONFLICT,
            details={"output_load": status},
        )
    if not status.get("integrity_ok"):
        raise HelperError(
            "OUTPUT_LOAD_INTEGRITY_FAILED",
            "output-load protected state changed",
            exit_code=EXIT_STATE_CONFLICT,
            details={"output_load": status},
        )
    _persist_output_load_state({**_load_output_load_state(), "consumed": True})
    return status


def _require_rfdc_power_start_authorization(
    controller: FEngineController, body: dict[str, Any]
) -> dict[str, Any]:
    state = _load_rfdc_power_state()
    requested = body.get("rfdc_power_transaction_id")
    if state.get("state") == RFDC_POWER_NORMAL:
        if requested not in (None, ""):
            raise HelperError(
                "RFDC_POWER_TRANSACTION_UNEXPECTED",
                "rfdc_power_transaction_id is only valid while DAC tiles are shut down",
                exit_code=EXIT_STATE_CONFLICT,
            )
        return state
    live = controller.require_core().read_rfdc_tile_power_status()
    if (
        state.get("state") != RFDC_POWER_DAC_SHUTDOWN
        or not state.get("transaction_valid")
        or int(live.get("adc_enabled_mask", 0)) != 0xF
        or int(live.get("dac_enabled_mask", -1)) != 0
    ):
        raise HelperError(
            "RFDC_POWER_RESTORE_REQUIRED",
            "RFDC power state is not a valid DAC-shutdown intervention",
            exit_code=EXIT_STATE_CONFLICT,
            details={"rfdc_power": state, "live": live},
        )
    if state.get("consumed"):
        raise HelperError(
            "RFDC_POWER_TRANSACTION_CONSUMED",
            "RFDC power transaction was already consumed",
            exit_code=EXIT_STATE_CONFLICT,
        )
    if not requested or str(requested) != str(state.get("rfdc_power_transaction_id")):
        raise HelperError(
            "RFDC_POWER_TRANSACTION_REQUIRED",
            "START requires the matching rfdc_power_transaction_id",
            exit_code=EXIT_STATE_CONFLICT,
            details={"rfdc_power": state},
        )
    _persist_rfdc_power_state({**state, "consumed": True, "live": live})
    return {**state, "live": live}


def _require_hot_update_ready(bitstream: dict[str, Any]) -> dict[str, Any] | None:
    try:
        saved = json.loads(LAST_CONFIGURE_REQUEST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    saved_body = saved.get("request", {}) if isinstance(saved, dict) else {}
    if (
        not isinstance(saved_body, dict)
        or str(saved_body.get("update_mode", CONFIGURE_UPDATE_FULL)).lower()
        != CONFIGURE_UPDATE_CLOCK_PRESERVING
    ):
        return None
    try:
        state = json.loads(HOT_UPDATE_STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HelperError(
            "HOT_UPDATE_NOT_READY",
            "the last CONFIGURE was clock-preserving but its journal is unavailable",
            exit_code=EXIT_STATE_CONFLICT,
            details={"path": str(HOT_UPDATE_STATE_PATH), "reason": str(exc)},
        ) from exc
    valid = (
        isinstance(state, dict)
        and state.get("state") == "READY"
        and state.get("ready") is True
        and str(state.get("bitstream_id")) == str(bitstream.get("id"))
        and str(state.get("bitstream_sha256", "")).lower()
        == str(bitstream.get("sha256", "")).lower()
    )
    if not valid:
        raise HelperError(
            "HOT_UPDATE_NOT_READY",
            "clock-preserving CONFIGURE did not reach the READY checkpoint",
            exit_code=EXIT_STATE_CONFLICT,
            details={"hot_update": state},
        )
    return state


def _start(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    hot_update = _require_hot_update_ready(_bitstream(request))
    controller = _controller(request)
    _expected_board(controller, body)
    _require_gain_start(controller)
    ocb1 = _require_ocb1_start_authorization(controller, body)
    clock_diagnostic = _require_clock_start_authorization(controller, body)
    output_load = _require_output_load_start_authorization(controller, body)
    rfdc_power = _require_rfdc_power_start_authorization(controller, body)
    watchdog = _require_reference_watchdog_ready(_bitstream(request))
    status = controller.start_immediate()
    return {
        "started": True,
        "hot_update": hot_update,
        "reference_watchdog": watchdog,
        "ocb1": ocb1,
        "clock_diagnostic": clock_diagnostic,
        "output_load": output_load,
        "rfdc_power": rfdc_power,
        "status": status,
        "snapshot": _status_snapshot(controller),
    }


def _require_external_clock_for_scheduled_sync(
    controller: FEngineController,
) -> None:
    status = controller.require_core().read_status()
    if int(status.get("configured_clock_ref", -1)) != 0:
        raise HelperError(
            "SCHEDULED_SYNC_REQUIRES_EXTERNAL_REFERENCE",
            "scheduled PPS start requires clock_reference=external_10mhz; "
            "onboard_tcxo supports immediate free-run start only",
            exit_code=EXIT_STATE_CONFLICT,
            details={
                "configured_clock_ref": status.get("configured_clock_ref"),
                "configured_sync_mode": status.get("configured_sync_mode"),
            },
        )


def _sync_snapshot(body, controller, phase):
    if body.get("compact_reply") is True:
        return {}
    return {"snapshot": _timed(f"sync_{phase}.snapshot", _status_snapshot, controller)}


def _sync_prepare(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    hot_update = _require_hot_update_ready(_bitstream(request))
    controller = _timed('sync_prepare.connect', _controller, request)
    _expected_board(controller, body)
    _timed('sync_prepare.gain_check', _require_gain_start, controller)
    ocb1 = _require_ocb1_start_authorization(controller, body)
    clock_diagnostic = _require_clock_start_authorization(controller, body)
    output_load = _require_output_load_start_authorization(controller, body)
    rfdc_power = _require_rfdc_power_start_authorization(controller, body)
    _require_external_clock_for_scheduled_sync(controller)
    core = controller.require_core()
    status = _timed('sync_prepare.hardware', core.prepare_scheduled_sync,
        generation=int(body["generation"]),
        target_pps_count=int(body["target_pps_count"]),
        epoch_tai_seconds=int(body["epoch_tai_seconds"]),
        first_sample0=(
            None if body.get("first_sample0") is None else int(body["first_sample0"])
        ),
        observation_tag=int(body.get("observation_tag", 0)),
        signal_chain_tag=int(body.get("signal_chain_tag", 0)),
        schedule_tag=int(body.get("schedule_tag", 0)),
        mts_result_id=int(body["mts_result_id"]),
    )
    return {
        "prepared": True,
        "hot_update": hot_update,
        "ocb1": ocb1,
        "clock_diagnostic": clock_diagnostic,
        "output_load": output_load,
        "rfdc_power": rfdc_power,
        "sync": status,
        **_sync_snapshot(body, controller, "prepare"),
    }


def _sync_arm(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _timed('sync_arm.connect', _controller, request)
    _expected_board(controller, body)
    _timed('sync_arm.gain_check', _require_gain_start, controller)
    ocb1 = _require_ocb1_start_authorization(controller, body)
    clock_diagnostic = _require_clock_start_authorization(controller, body)
    output_load = _load_output_load_state()
    rfdc_power = _load_rfdc_power_state()
    _require_external_clock_for_scheduled_sync(controller)
    watchdog = _timed('sync_arm.watchdog', _require_reference_watchdog_ready, _bitstream(request))
    status = _timed('sync_arm.hardware', controller.require_core().arm_scheduled_sync)
    return {
        "armed": True,
        "reference_watchdog": watchdog,
        "ocb1": ocb1,
        "clock_diagnostic": clock_diagnostic,
        "output_load": output_load,
        "rfdc_power": rfdc_power,
        "sync": status,
        **_sync_snapshot(body, controller, "arm"),
    }


def _sync_abort(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _timed('sync_abort.connect', _controller, request)
    _expected_board(controller, body)
    status = controller.require_core().abort_scheduled_sync()
    return {"aborted": True, "sync": status, "snapshot": _timed('sync_abort.snapshot', _status_snapshot, controller)}


def _sync_progress(request: dict[str, Any]) -> dict[str, Any]:
    """Read the live scheduler only. Full status remains the MTS evidence."""
    controller = _controller(request)
    return {"sync": controller.require_core().read_scheduled_sync_status()}


def _sync_status(request: dict[str, Any]) -> dict[str, Any]:
    controller = _timed('sync_status.connect', _controller, request)
    return {
        "sync": controller.require_core().read_scheduled_sync_status(),
        "snapshot": _timed('sync_status.snapshot', _status_snapshot, controller),
    }


def _stop(request: dict[str, Any]) -> dict[str, Any]:
    controller = _controller(request)
    status = controller.stop_and_verify()
    clock_diagnostic = _invalidate_clock_diagnostic_state("STOP")
    return {
        "stopped": True,
        "status": status,
        "clock_diagnostic": clock_diagnostic,
        "snapshot": _status_snapshot(controller),
    }


def _stop_control(request: dict[str, Any]) -> dict[str, Any]:
    status = _controller(request).stop_and_verify()
    if status.get("streaming") is None or bool(status["streaming"]):
        raise RuntimeError("streaming stop readback missing")
    return {"board_id": _body(request)["expected_board_id"], "stopped": True, "status": status}


def _reset(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    _invalidate_ocb1_state("RFDC_RESET")
    _invalidate_clock_diagnostic_state("RFDC_RESET")
    _invalidate_output_load_state("RFDC_RESET")
    _invalidate_rfdc_power_state("RFDC_RESET")
    controller.stop_and_verify()
    controller.require_core().reset()
    return {"reset": True, "snapshot": _status_snapshot(controller)}


def _set_dac(request: dict[str, Any]) -> dict[str, Any]:
    body = _body(request)
    controller = _controller(request)
    _expected_board(controller, body)
    previous_science_source_disabled = False
    science_queue_reset = False
    assert DacChannelConfig is not None
    channels = tuple(
        DacChannelConfig(
            enabled=bool(item["enabled"]),
            rf_frequency_mhz=float(item["rf_frequency_mhz"]),
            amplitude=float(item["amplitude_percent"]),
            phase_deg=float(item["phase_deg"]),
        )
        for item in sorted(body["channels"], key=lambda item: int(item["channel"]))
    )
    try:
        result = controller.apply_dac_live(channels, center_mhz=float(body["center_mhz"]))
    except Exception as exc:
        if RfdcCenterConflict is not None and isinstance(exc, RfdcCenterConflict):
            raise HelperError(
                "RFDC_CENTER_CONFLICT",
                str(exc),
                exit_code=EXIT_STATE_CONFLICT,
                details={
                    "requested_center_mhz": exc.requested_mhz,
                    "actual_center_mhz": exc.actual_mhz,
                },
            ) from exc
        raise
    return {"updated": True, "previous_science_source_disabled": previous_science_source_disabled, "science_queue_reset":science_queue_reset, **result}


def _science_path():
    return CORRECTION_STATE_PATH.parent / 'science.json'


def _science_operation(request, action):
    if action in {'tracking-load', 'tracking-commit', 'tracking-cancel', 'source-configure'}:
        raise HelperError('INTERFACE_RETIRED', 'use independent source/receiver endpoints', exit_code=EXIT_STATE_CONFLICT)
    from python import t510_science_control as science
    controller = _controller(request)
    core = controller.require_core()
    if int(core.ctrl.read(0))==0x0001003b and action.startswith('timing-'):
        return science.execute(core,_independent_path('source'),action,_body(request)) if action!='timing-status' else science.timing_status(core,_independent_path('source'))
    if action == 'science-status':
        status=_status_snapshot(controller)
        return dict(source=status,correction=status.get('correction'),tracking=science.tracking_status(core,_science_path()),source_identity=science.source_status(core))
    if action == 'tracking-status': return science.tracking_status(core, _science_path())
    if action == 'source-status':
        from python import t510_source_clock
        return t510_source_clock.configuration(core,_independent_path('source'))
    if action == 'timing-status': return science.timing_status(core, _science_path())
    return science.execute(core, _science_path(), action, _body(request))


def _independent_path(kind):
    return CORRECTION_STATE_PATH.parent / (kind+'-models.json')

def _independent_operation(request,action):
    from python import t510_independent_control as independent
    core=_controller(request).require_core()
    if action=='independent-capabilities':return independent.capability(core)
    if action=='independent-receiver-configuration':return independent.receiver_configuration(core, snapshot=True)
    if action=='independent-pps-status':return independent.pps_status(core)
    kind,operation=action.removeprefix('independent-').split('-',1)
    if operation=='status':
        result=independent.status(core,kind)
        operation_id=_body(request).get('operation_id')
        if operation_id is not None:
            result['operation']=independent.receipt(_independent_path(kind),operation_id)
        return result
    return _timed(action, independent.execute, core, _independent_path(kind), kind, operation, _body(request))

def _maintenance(request, kind, append):
    from python import t510_independent_control as independent
    core = _controller(request).require_core()
    path = _independent_path(kind)
    if append:
        return independent.guarded_append(core, path, kind, _body(request))
    return independent.maintenance_status(core, path, kind)

_INDEPENDENT_READS={'independent-capabilities','independent-receiver-status','independent-source-status','independent-receiver-configuration','independent-pps-status','maintenance-receiver-status','maintenance-source-status'}
_INDEPENDENT_WRITES={f'independent-{kind}-{action}' for kind in ('receiver','source') for action in ('load','commit','cancel','reset')}|{'independent-receiver-configure','independent-source-configure','independent-source-output','independent-source-prepare','maintenance-receiver-append','maintenance-source-append'}
_FLOW_ROUTING_CONFIGURE = 'flow-routing-configure'
_RF_WORKPOINT_WRITES = {'receiver-workpoint', 'source-workpoint'}

def _rf_workpoint_plan(request, kind):
    from python import t510_rf_workpoints as rf
    core = _controller(request).require_core()
    try:
        return rf.prepare(core, kind, _body(request))
    except rf.Rejected as exc:
        raise RfWorkpointRejected(str(exc)) from exc


def _rf_workpoint_operation(request, kind):
    from python import t510_rf_workpoints as rf
    core = _controller(request).require_core()
    plan = request.get('_rf_prepared') or _rf_workpoint_plan(request, kind)
    return rf.apply(core, plan)


class RfWorkpointRejected(HelperError):
    def __init__(self, message):
        super().__init__('RF_WORKPOINT_REJECTED', message, exit_code=EXIT_STATE_CONFLICT)

def _routing_operation(request, write):
    from python import t510_routing
    core = _controller(request).require_core()
    return t510_routing.apply(core, _body(request)) if write else t510_routing.read(core)


class FlowRoutingRejected(HelperError):
    def __init__(self, message):
        super().__init__('FLOW_ROUTING_CONFLICT', message, exit_code=EXIT_STATE_CONFLICT)


def _flow_routing_operation(request, write):
    from python import t510_routing
    core = _controller(request).require_core()
    if not write:
        return t510_routing.read_flows(core)
    try:
        plan = t510_routing.prepare_flows(core, _body(request))
    except t510_routing.RoutingConflict as exc:
        raise FlowRoutingRejected(str(exc)) from exc
    return t510_routing.apply_flows(core, *plan)


def _time_evidence(request):
    from python import t510_independent_control as independent
    return independent.time_evidence(_controller(request).require_core())


def _adc_iq_stats(iq):
    # Promote int16 before abs, squaring or accumulating (including -32768).
    si = sq = ii = qq = pi = pq = peak_power = 0
    for i, q in iq:
        i, q = int(i), int(q)
        si += i
        sq += q
        ii += i*i
        qq += q*q
        pi = max(pi, abs(i))
        pq = max(pq, abs(q))
        peak_power = max(peak_power, i*i + q*q)
    n = len(iq)
    power = (ii + qq) / n
    return dict(i_mean=si/n, q_mean=sq/n,
                i_std=math.sqrt(n*ii - si*si)/n, q_std=math.sqrt(n*qq - sq*sq)/n,
                i_peak_abs=pi, q_peak_abs=pq, complex_peak=math.sqrt(peak_power),
                complex_rms=math.sqrt(power),
                papr_db=10*math.log10(peak_power/power) if power else None)


def _adc_events(core, adc):
    # XRFdc_GetIntrStatus returns the shifted API masks (xrfdc_hw.h).
    # Read only. Interrupt flags have no per-event timestamp or count.
    try:
        import xrfdc
        value = xrfdc._ffi.new('u32 *')
        block = core.rfdc.adc_tiles[adc//2].blocks[adc%2]
        block._call_function('GetIntrStatus', value)
        bits = int(value[0])
    except Exception as exc:
        return dict(available=False, error=type(exc).__name__, raw=None,
                    adc_overrange=None, adc_overvoltage=None, datapath_overflow=None,
                    data_overflow=None)
    return dict(available=True, raw=bits, adc_overrange=bool(bits & 0x08000000),
                adc_overvoltage=bool(bits & 0x04000000),
                datapath_overflow=bool(bits & 0x00000ff0), data_overflow=bool(bits & 0x40000000))


def _adc_capture(request, *, idle=False):
    body = _body(request)
    if set(body) != {'expected_board_id'} or type(body['expected_board_id']) is not int:
        raise ValueError('expected_board_id required')
    controller = _controller(request)
    core = controller.require_core()
    status = core.read_status()
    board = status['board_id']
    if board != body['expected_board_id']:
        raise HelperError('BOARD_ID_MISMATCH', 'ADC diagnostic board mismatch',
                          exit_code=EXIT_STATE_CONFLICT)
    if idle:
        sync = core.read_scheduled_sync_status()
        if status["streaming"] or status.get("armed") or any(sync.get(k) for k in ("prepared","armed","selected")):
            raise HelperError('ADC_IDLE_REQUIRED', 'stop stream before isolated capture',
                              exit_code=EXIT_STATE_CONFLICT)
    elif not status['streaming'] or not status['rfdc_adc_valid']:
        raise HelperError('ADC_STREAM_REQUIRED', 'ADC preview needs live RFDC data',
                          exit_code=EXIT_STATE_CONFLICT)
    active = (status['rfdc_active_mask'] & 0xffff) or 0xffff
    profile = _profile_name(status)
    gain = _gain_snapshot(controller)
    before = gain['saturation']['spec']
    if idle:
        preview = core.capture_preview_calibration_quiescent(n=1024, input_mask=0xff, timeout=1.0)
        proof = preview["calibration_dry_run"]
        if (not all(proof.get(k) is True for k in ("science_udp_stopped", "science_control_restored", "tx_control_restored"))
                or any(proof["packet_counter_deltas"].get(k) != 0 for k in
                       ("time_packet_count", "spec_packet_count", "tx_frame_sent_count"))):
            raise RuntimeError("idle preview failed isolation or restoration checks")
    else:
        preview = core.capture_preview_fast(n=1024, input_mask=0xff, timeout=1.0)
    after = core.read_gain_counters()['spec']
    if (preview['count'] != 1024 or preview['input_mask'] != 0xff or
            preview['sample_rate_hz'] <= 0 or
            any(len(preview['iq'].get(a, ())) != 1024 for a in range(8))):
        raise RuntimeError('incomplete ADC preview')
    events = [_adc_events(core, a) for a in range(8)]
    channels = []
    for a in range(8):
        start, end = before[a], after[a]
        spec = profile['mode'] in ('spec_only', 'time_spec')
        delta = end - start if spec and start <= end < 0xffffffff else None
        enabled = ((active >> (2*a)) & 3) == 3
        iq = _adc_iq_stats(preview['iq'][a]) if enabled else None
        if idle and enabled:
            import numpy as np
            pairs = np.asarray(preview["iq"][a], dtype=float)
            iq["rail_fraction"] = float(np.mean(np.any((pairs == -32768) | (pairs == 32767), axis=1)))
            samples = pairs[:, 0] + 1j * pairs[:, 1]
            power = abs(np.fft.fft((samples - samples.mean()) * np.hanning(len(samples)))) ** 2
            peak = int(np.argmax(power))
            iq["peak_offset_hz"] = float(np.fft.fftfreq(len(samples))[peak] * preview["sample_rate_hz"]) if power.sum() else None
            iq["peak_fraction"] = float(power[peak] / power.sum()) if power.sum() else None
        channels.append(dict(adc=a, active=enabled, iq=iq, rfdc=events[a],
                             fir_clip_before=start, fir_clip_after=end, fir_clip_delta=delta))
    return dict(schema='t510.adc.v1', board_id=board,
                **({'isolation': proof, 'mode':'idle'} if idle else {}), **request['science_context'],
                sample0=str(preview['sample0']), sample_rate_hz=preview['sample_rate_hz'],
                count=preview['count'], profile=profile, tap='post_rfdc_pre_gain', gain_valid=gain['valid'],
                gain_sha256=gain['configuration_sha256'], gains=gain['channels'], channels=channels)


def _integrity_snapshot(request):
    from python import t510_integrity
    return t510_integrity.snapshot(_controller(request).require_core())


def _science_operation_status(request):
    """Read the unique exact receipt across current journals, without replay."""
    import uuid
    from python import t510_science_control as science
    operation = str(uuid.UUID(_body(request)['operation_id']))
    from python import t510_independent_control as independent
    record = science.load(independent.operation_path(_independent_path('receiver'), operation))
    if record.get('operation_id') == operation:
        return record
    found = []
    for path in (_science_path(), _independent_path('receiver'), _independent_path('source')):
        state = science.load(path)
        for table in ('legacy_operations', 'operations'):
            record = science.store.lookup(path, state, table, operation)
            if record is not None:
                found.append((path, table, record))
    if not found:
        return dict(operation_id=operation, state='NOT_FOUND')
    if len(found) != 1:
        raise HelperError('OPERATION_ID_COLLISION', 'operation UUID occurs in multiple journals; reconcile all evidence', exit_code=EXIT_STATE_CONFLICT)
    path, table, record = found[0]
    kind = record.get('command') if record.get('command') in ('receiver', 'source') else None
    hash_kind = 'legacy' if table == 'legacy_operations' else 'independent' if kind else 'timing'
    receipt = dict(operation_id=operation, state=record['state'],
                   request_sha256=record['sha256'], request_hash_kind=hash_kind)
    if 'command' in record: receipt['command'] = record['command']
    if kind: receipt['kind'] = kind
    if 'action' in record: receipt['action'] = record['action']
    if record['state'] == 'DONE':
        receipt['result'] = science.operation_result(path, record)
    elif record.get('command') in (_FLOW_ROUTING_CONFIGURE, 'dsa-apply') or record.get('command') in _RF_WORKPOINT_WRITES:
        # The shared lock excludes a live writer during receipt reads.
        if receipt['state'] == 'MUTATING':
            receipt['state'] = 'UNKNOWN'
        receipt['request'] = record['request']
        if 'error' in record:
            receipt['error'] = record['error']
        if 'reconciliation' in record:
            receipt['reconciliation'] = record['reconciliation']
    elif record.get('action') in science.TIMING_ACTIONS:
        for key in ('error','result','diagnostics','reconciliation'):
            if key in record:
                receipt[key]=record[key]
    return receipt


_SCIENCE_READS = {'integrity-status', 'routing-status', 'flow-routing-status', 'time-evidence', 'science-operation-status', 'status', 'correction-status', 'gain-status', 'calibration-status',
    'ocb1-status', 'clock-diagnostic-status', 'output-load-status', 'rfdc-power-status',
    'sync-status', 'sync-progress', 'science-status', 'tracking-status', 'source-status', 'timing-status'} | _INDEPENDENT_READS
_SCIENCE_WRITES = {'tracking-load', 'tracking-commit', 'tracking-cancel',
    'source-configure', 'timing-marker', 'timing-capture', 'timing-qualify', 'timing-reuse'} | _INDEPENDENT_WRITES


def _controller_idle(request):
    from python import t510_science_control as science, t510_independent_control as independent
    core = _controller(request).require_core()
    status = core.read_status()
    sync = core.read_scheduled_sync_status()
    if (status["board_id"] != _body(request)["expected_board_id"] or status["streaming"]
            or status.get("armed") or any(sync[k] for k in ("selected","prepared","armed"))
            or int(core.ctrl.read(core.regs.CONTROL)) & 1):
        raise ValueError("controller transfer requires stopped, disarmed hardware")
    for path in (_science_path(), _independent_path("receiver"), _independent_path("source")):
        state = science.load(path)
        if state.get("owner") or state.get("state") not in ("EMPTY","IDLE","CANCELLED"):
            raise ValueError("unreleased owner or unresolved journal")
    for kind in ("receiver","source"):
        q = independent.status(core,kind)
        if (independent.unresolved_append(_independent_path(kind)) or q["active"]
                or q["armed"] or q["publishing"] or q["staged"]):
            raise ValueError("model queue not idle")
    if _load_gain_state().get("state") in ("APPLYING","CONFIGURING","UNKNOWN"):
        raise ValueError("unresolved gain operation")
    return {"idle": True}


def _science_dispatch(command, request):
    """Apply owner fencing inside the same exclusive lock as every hardware write.

    Legacy JSON bodies remain unchanged; the HTTP bridge carries owner context
    separately. Unknown outcomes stay in the journal and are never replayed.
    """
    if command == 'controller-idle':
        return _controller_idle(request)
    if command in _SCIENCE_READS:
        return COMMANDS[command](request)
    from python import t510_science_control as science
    context = request.get('science_context')
    body = _body(request)
    flow_write = command == _FLOW_ROUTING_CONFIGURE
    dsa_write = command == 'dsa-apply'
    if dsa_write:
        import uuid
        if not context:
            raise HelperError('SCIENCE_OWNER_REQUIRED', 'DSA requires science headers', exit_code=EXIT_STATE_CONFLICT)
        op = context.get('operation_id')
        if not isinstance(op, str) or str(uuid.UUID(op)) != op:
            raise ValueError('DSA operation requires canonical UUID')
    if command in ('adc-capture', 'adc-idle') and context is None:
        raise HelperError('SCIENCE_OWNER_REQUIRED', 'ADC preview requires science headers',
                          exit_code=EXIT_STATE_CONFLICT)
    if command in _RF_WORKPOINT_WRITES and context is None:
        raise HelperError('SCIENCE_OWNER_REQUIRED', 'RF tuning requires the Hub owner and operation headers', exit_code=EXIT_STATE_CONFLICT)
    if command in _RF_WORKPOINT_WRITES:
        import uuid
        if str(uuid.UUID(context['operation_id'])) != context['operation_id']:
            raise ValueError('RF tuning requires a canonical operation UUID')
    routing_write = flow_write or command == 'routing-configure'
    if routing_write:
        import uuid
        from python.t510_routing import validate
        if context is None:
            raise HelperError('SCIENCE_OWNER_REQUIRED', 'routing changes require all four X-Science owner and operation headers', exit_code=EXIT_STATE_CONFLICT)
        validate(body, flows=flow_write)
        operation_id = context.get('operation_id')
        if not isinstance(operation_id, str) or str(uuid.UUID(operation_id)) != operation_id:
            raise ValueError('routing operation requires a canonical UUID')

    keys = ('owner_id', 'owner_generation', 'observation_id')
    owner = {k: context.get(k) for k in keys} if context else None
    operation_id = context.get('operation_id') if context else None
    path = _science_path()
    journal = science.load(path)
    from python import t510_independent_control as independent
    previous = science.store.lookup(path, journal, 'legacy_operations', operation_id)

    # A submitted flow request can retrieve its exact receipt after the
    # instrument changes hands. New writes still pass both ownership fences.
    lookup_flow = flow_write and previous is not None
    if not lookup_flow:
        for queue_kind in ('receiver', 'source'):
            other = science.load(_independent_path(queue_kind))
            if (flow_write or dsa_write) and science.store.lookup(_independent_path(queue_kind), other, 'operations', operation_id):
                raise HelperError('OPERATION_ID_COLLISION', 'operation UUID already belongs to an independent journal', exit_code=EXIT_STATE_CONFLICT)
            if (routing_write or dsa_write) and (other.get('state') in ('STARTED', 'MUTATING', 'UNKNOWN', 'FAULT')
                                  or independent.unresolved_append(_independent_path(queue_kind))):
                raise HelperError('SCIENCE_RECONCILIATION_REQUIRED', 'independent queue has an unresolved operation; reconcile before routing or DSA changes', exit_code=EXIT_STATE_CONFLICT)
            if other.get('owner') is not None and other.get('state') != 'IDLE':
                expected = {k: other['owner'].get(k) for k in keys}
                supplied = owner
                if not context and command in _INDEPENDENT_WRITES:
                    supplied = {k: body.get(k) for k in keys}
                if supplied != expected:
                    raise HelperError('SCIENCE_OWNED', 'independent instrument session belongs to another controller', exit_code=EXIT_STATE_CONFLICT)

    if command in _SCIENCE_WRITES:
        claimed = {k: body.get(k) for k in (*keys, 'operation_id')}
        if context is not None and claimed != context:
            raise HelperError('SCIENCE_OWNER_MISMATCH', 'HTTP owner context differs from body', exit_code=EXIT_STATE_CONFLICT)
        claimed_id = claimed['operation_id']
        legacy = previous if context else science.store.lookup(path, journal, 'legacy_operations', claimed_id)
        if (legacy or {}).get('command') == _FLOW_ROUTING_CONFIGURE:
            raise HelperError('OPERATION_ID_COLLISION', 'operation UUID already belongs to a flow routing request', exit_code=EXIT_STATE_CONFLICT)
        if journal.get('flow_routing_operation') is not None and journal.get('owner') is not None:
            if {k: claimed[k] for k in keys} != journal['owner']:
                raise HelperError('SCIENCE_OWNED', 'flow routing belongs to another controller', exit_code=EXIT_STATE_CONFLICT)
            if journal['state'] in ('MUTATING', 'UNKNOWN', 'FAULT'):
                raise HelperError('SCIENCE_RECONCILIATION_REQUIRED', 'reconcile the original flow routing operation before another mutation', exit_code=EXIT_STATE_CONFLICT)
        return COMMANDS[command](request)

    if not lookup_flow and journal.get('owner') is not None and owner != journal['owner']:
        raise HelperError('SCIENCE_OWNED', 'hardware belongs to another science observation', exit_code=EXIT_STATE_CONFLICT)
    if context is None:
        return COMMANDS[command](request)
    for k in (*keys, 'operation_id'):
        if not isinstance(context.get(k), str) or not 1 <= len(context[k]) <= 160:
            raise ValueError('invalid science context ' + k)
    generation = context['owner_generation']
    if not generation.isdigit() or str(int(generation)) != generation or not 0 < int(generation) < 1 << 64:
        raise ValueError('invalid owner generation')
    intent = {'command': command, 'body': body, 'owner': owner}
    digest = hashlib.sha256(science.canonical(intent).encode()).hexdigest()
    if command == 'stop-control':
        stop_receipt_path = independent.operation_path(_independent_path('receiver'), operation_id)
        stop_receipt = science.load(stop_receipt_path)
        if stop_receipt.get('operation_id') == operation_id:
            if stop_receipt.get('request_sha256') != digest:
                raise HelperError('OPERATION_CONFLICT', 'operation ID reused with different request', exit_code=EXIT_STATE_CONFLICT)
            if stop_receipt['state'] == 'DONE':
                return stop_receipt['result']
            raise HelperError('OUTCOME_UNKNOWN', 'original stop requires readback', exit_code=EXIT_STATE_CONFLICT)
    if previous:
        if previous['sha256'] != digest:
            raise HelperError('OPERATION_CONFLICT', 'operation ID reused with different request', exit_code=EXIT_STATE_CONFLICT)
        if previous['state'] == 'DONE':
            return science.operation_result(path, previous)
        if flow_write and previous['state'] == 'REJECTED':
            raise FlowRoutingRejected(previous['error'])
        raise HelperError('OUTCOME_UNKNOWN','interrupted operation requires readback and controlled stop',exit_code=EXIT_STATE_CONFLICT)
    if (flow_write or dsa_write) and science.store.lookup(path, journal, 'operations', operation_id):
        raise HelperError('OPERATION_ID_COLLISION', 'operation UUID already belongs to another journal', exit_code=EXIT_STATE_CONFLICT)
    if journal.get('state') in ('MUTATING','UNKNOWN','FAULT') and command not in ('stop', 'stop-control'):
        raise HelperError('SCIENCE_RECONCILIATION_REQUIRED','read back and stop before another mutation',exit_code=EXIT_STATE_CONFLICT)

    if dsa_write:
        if journal.get('state') != 'VERIFIED' or journal.get('owner') != owner:
            _dsa_conflict('verified current stream owner required')
        if independent.operation_path(_independent_path('receiver'), operation_id).exists():
            _dsa_conflict('operation UUID already has a model or stop receipt')
        request['_dsa_plan'] = _timed('dsa.preflight', _dsa_plan, request, owner)

    if command == 'adc-idle':
        import uuid
        if str(uuid.UUID(operation_id)) != operation_id or journal.get("owner") is not None:
            raise HelperError('SCIENCE_OWNED', 'isolated capture requires an idle board', exit_code=EXIT_STATE_CONFLICT)
        core = _controller(request).require_core()
        if core.read_status()['streaming'] or core.read_status()['board_id'] != body.get('expected_board_id'):
            raise HelperError('ADC_IDLE_REQUIRED', 'wrong board or still streaming', exit_code=EXIT_STATE_CONFLICT)
        for kind in ('receiver', 'source'):
            path_q = _independent_path(kind)
            other = science.load(path_q)
            q = independent.status(core, kind)
            if (other.get('owner') or other['state'] not in ('EMPTY','IDLE','CANCELLED')
                    or independent.unresolved_append(path_q) or q['armed'] or q['active']
                    or q['publishing'] or q['staged']):
                raise HelperError('SCIENCE_OWNED', 'queue not idle', exit_code=EXIT_STATE_CONFLICT)

    if command == 'adc-capture':
        # A fresh measurement never claims a board or creates a persistent receipt.
        if journal.get('owner') != owner or journal.get('state') != 'VERIFIED':
            raise HelperError('SCIENCE_OWNED', 'ADC preview requires the verified stream owner',
                              exit_code=EXIT_STATE_CONFLICT)
        return COMMANDS[command](request)

    if command == 'stop-control':
        core = _controller(request).require_core()
        if (set(body) != {'expected_board_id'} or type(body['expected_board_id']) is not int
                or body['expected_board_id'] != int(core.ctrl.read(core.regs.BOARD_ID))):
            raise HelperError('SCIENCE_CONTEXT_INVALID', 'stop board identity differs',
                              exit_code=EXIT_STATE_CONFLICT)

    if command == 'stop-control':
        science.store.admit_receipt(stop_receipt_path, stopping=True)
    journal = _timed('journal.prepare', science.store.prepare, path, journal, command)
    record = {'sha256': digest, 'command': command, 'request': body, 'state': 'MUTATING'}
    if command in _RF_WORKPOINT_WRITES:
        plan = _rf_workpoint_plan(request, command.split('-')[0])
        request['_rf_prepared'] = plan
        record['rf_workpoints_before'] = plan['before']
        record['source_identity_before'] = {k: plan['source'][k] for k in ('source_epoch','time_mapping_id','sky_time_mapping_id','baseband_frequency_hz','flags')}
    journal.setdefault('legacy_operations', {})[operation_id] = record
    mutation = dict(owner=owner, state='MUTATING', last_operation=operation_id)
    if flow_write:
        # Preserve the board fence across subsequent same-owner legacy commands.
        mutation['flow_routing_operation'] = operation_id
    science.save(path, {**journal, **mutation})
    if command == 'stop-control':
        stop_receipt = dict(operation_id=operation_id, request_hash_kind='legacy',
                            request_sha256=digest, state='STARTED')
        science.save(stop_receipt_path, stop_receipt)
    readback_complete = False
    try:
        result = COMMANDS[command](request)
        readback_complete = True
        if command == 'stop-control':
            science.save(stop_receipt_path, dict(stop_receipt, state='DONE', result=result))
            _invalidate_clock_diagnostic_state("STOP")
        completed = science.load(path)
        completed['legacy_operations'][operation_id].update(state='DONE', result=result)
        completed['state'] = 'VERIFIED'
        if command == 'adc-idle':
            completed.update(owner=None, state=journal['state'])
        if command in ('configure', 'set-dac'):
            completed['state'] = 'EMPTY'
            completed.pop('plan_tag', None)
        if command in ('stop', 'stop-control'):
            completed.update(owner=None, state='CANCELLED')
            completed.pop('flow_routing_operation', None)
        science.save(path, completed)
        return result
    except (FlowRoutingRejected, RfWorkpointRejected) as exc:
        # The hardware precheck rejected the plan. Keep the previous owner and
        # instrument state, and preserve the rejection under the original UUID.
        record.update(state='REJECTED', error=str(exc))
        science.save(path, journal)
        raise
    except Exception as exc:
        if not (flow_write and readback_complete):
            record.update(state='UNKNOWN', error=str(exc))
            science.save(path, {**journal, **mutation, 'state': 'UNKNOWN'})
        if flow_write:
            raise HelperError('FLOW_ROUTING_OUTCOME_UNKNOWN', str(exc),
                              exit_code=EXIT_HARDWARE_UNAVAILABLE,
                              details={'operation_id': operation_id}) from exc
        raise


COMMANDS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    'receiver-workpoint': lambda request: _rf_workpoint_operation(request, 'receiver'),
    'source-workpoint': lambda request: _rf_workpoint_operation(request, 'source'),
    'controller-idle': _controller_idle,
    'adc-capture': _adc_capture,
    'adc-idle': lambda request: _adc_capture(request, idle=True),
    'dsa-apply': _dsa_apply,
    'integrity-status': lambda request: _integrity_snapshot(request),
    'routing-status': lambda request: _routing_operation(request, False),
    'routing-configure': lambda request: _routing_operation(request, True),
    'flow-routing-status': lambda request: _flow_routing_operation(request, False),
    _FLOW_ROUTING_CONFIGURE: lambda request: _flow_routing_operation(request, True),
    'time-evidence': lambda request: _time_evidence(request),
    'science-operation-status': _science_operation_status,
    **{name:(lambda request,action=name:_independent_operation(request,action)) for name in _INDEPENDENT_READS | _INDEPENDENT_WRITES},
    **{name:(lambda request,action=name:_science_operation(request,action)) for name in
       ('science-status','tracking-status','tracking-load','tracking-commit','tracking-cancel',
        'source-status','source-configure','timing-status','timing-marker','timing-capture','timing-qualify','timing-reuse')},
    "status": _status,
    "correction-status": _correction_status,
    "correction-apply": _correction_apply,
    "gain-status": _gain_status,
    "gain-apply": _gain_apply,
    "calibration-status": _calibration_status,
    "calibration-freeze": _calibration_freeze,
    "calibration-unfreeze": _calibration_unfreeze,
    "calibration-preview": _calibration_preview,
    "calibration-train-freeze": _calibration_train_freeze,
    "ocb1-status": _ocb1_status,
    "ocb1-snapshot-override": _ocb1_snapshot_override,
    "ocb1-release": _ocb1_release,
    "clock-diagnostic-status": _clock_diagnostic_status,
    "clock-diagnostic-prepare": _clock_diagnostic_prepare,
    "clock-diagnostic-restore": _clock_diagnostic_restore,
    "output-load-status": lambda request: _output_load_status_snapshot(_controller(request)),
    "output-load-apply": _output_load_apply,
    "output-load-restore": _output_load_restore,
    "rfdc-power-status": _rfdc_power_status,
    "rfdc-power-dac-shutdown": _rfdc_power_dac_shutdown,
    "rfdc-power-restore": _rfdc_power_restore,
    "configure": _configure,
    "start": _start,
    "sync-prepare": _sync_prepare,
    "sync-arm": _sync_arm,
    "sync-abort": _sync_abort,
    "sync-status": _sync_status,
    "sync-progress": _sync_progress,
    "stop": _stop,
    "stop-control": _stop_control,
    "maintenance-receiver-status": lambda request: _maintenance(request, 'receiver', False),
    "maintenance-source-status": lambda request: _maintenance(request, 'source', False),
    "maintenance-receiver-append": lambda request: _maintenance(request, 'receiver', True),
    "maintenance-source-append": lambda request: _maintenance(request, 'source', True),
    "reset": _reset,
    "set-dac": _set_dac,
}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ['--worker']:
        from python.t510_science_worker import serve
        return serve()
    if len(args) != 1 or args[0] not in COMMANDS:
        json.dump(
            {
                "ok": False,
                "error": {
                    "code": "UNKNOWN_COMMAND",
                    "message": "command must be a supported status, gain, calibration, configure, stream, sync, reset, or DAC operation",
                },
            },
            sys.stdout,
        )
        sys.stdout.write("\n")
        return EXIT_INVALID
    try:
        request = _read_request()
        with contextlib.redirect_stdout(sys.stderr):
            with _agent_hardware_guard():
                with _configure_hardware_guard(args[0] in (
                    "configure", "clock-diagnostic-prepare", "clock-diagnostic-restore",
                    "rfdc-power-dac-shutdown", "rfdc-power-restore")):
                    result = _science_dispatch(args[0], request)
    except HelperError as exc:
        payload: dict[str, Any] = {
            "ok": False,
            "error": {"code": exc.code, "message": exc.message},
        }
        if exc.details is not None:
            payload["error"]["details"] = exc.details
        json.dump(payload, sys.stdout, separators=(",", ":"))
        sys.stdout.write("\n")
        return exc.exit_code
    except (KeyError, TypeError, ValueError) as exc:
        json.dump(
            {
                "ok": False,
                "error": {"code": "INVALID_HELPER_REQUEST", "message": str(exc)},
            },
            sys.stdout,
            separators=(",", ":"),
        )
        sys.stdout.write("\n")
        return EXIT_INVALID
    except Exception as exc:  # pragma: no cover - exercised on the board
        traceback.print_exc(file=sys.stderr)
        json.dump(
            {
                "ok": False,
                "error": {
                    "code": "HARDWARE_OPERATION_FAILED",
                    "message": str(exc),
                    "details": {"type": type(exc).__name__},
                },
            },
            sys.stdout,
            separators=(",", ":"),
        )
        sys.stdout.write("\n")
        return EXIT_HARDWARE_UNAVAILABLE
    json.dump({"ok": True, "result": result}, sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
