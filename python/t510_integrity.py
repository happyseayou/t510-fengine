"""Versioned first-error snapshots. The caller owns the hardware worker lock.

The snapshot request copies diagnostic state only; it never clears faults,
changes an epoch, grants time qualification or modifies scientific data.
"""
import time

BASE = 0xED00
RECORD_BASE = 0xEE00
MAGIC = 0x494E5431
VERSION = 2
SLOT_STAGES = (0, 1, 2, 3, 4, 5, 6, 7)
# Number of slots, bytes per slot, exact capability bitmap.
LAYOUTS = {1: (6, 64, 7), VERSION: (len(SLOT_STAGES), 64, 15)}
STAGES = {
    0: "adc_ingress", 1: "coarse_delay", 2: "spec_packet",
    3: "input_cdc", 4: "fft_output", 5: "spectral_packer",
    6: "spec_fifo_write", 7: "spec_fifo_read",
}
TIME_BASES = ("raw_adc", "observation_input", "pfb_window_reference",
              "coarse_reference", "pfb_window_reference", "pfb_window_reference",
              "pfb_window_reference", "pfb_window_reference")
CAUSES = {
    1: "time_discontinuity", 2: "physical_input_or_rate_drop",
    3: "frequency_index", 4: "frame_end", 5: "missing_frame_metadata",
    6: "packet_identity", 7: "packet_channel_geometry",
}


def capability(core):
    c = core.ctrl
    supported = int(c.read(BASE + 0x10)) == MAGIC
    version = int(c.read(BASE + 0x14)) if supported else None
    if supported and (version not in LAYOUTS or
                      tuple(int(c.read(BASE + offset)) for offset in (0x18, 0x1C, 0x20)) != LAYOUTS[version]):
        raise RuntimeError("integrity aperture contract mismatch")
    return {
        "path": "/api/v2/diagnostics/integrity",
        "schema": f"t510.integrity.v{version}" if supported else None,
        "supported": supported,
        "version": version,
        "spec_fifo_probes": version == 2,
        "science_qualified": False,
    }


def decode_record(words, slot):
    if len(words) != 16 or slot not in range(len(SLOT_STAGES)):
        raise ValueError("integrity record shape or slot")
    if any(type(w) is not int or not 0 <= w <= 0xFFFFFFFF for w in words):
        raise ValueError("integrity words must be uint32")
    status = words[0]
    present = bool(status & 1)
    stage = (status >> 16) & 255
    cause = (status >> 8) & 255
    if present and (stage != SLOT_STAGES[slot] or cause not in CAUSES
                    or (slot in (6, 7) and cause not in (1, 7))):
        raise ValueError("integrity stage or cause differs from slot contract")

    def u64(index):
        return str(words[index] | (words[index + 1] << 32))

    record = {
        "slot": slot, "stage": STAGES[SLOT_STAGES[slot]], "fault": present,
        "time_basis": TIME_BASES[slot],
        "cause": CAUSES[cause] if present else None,
        "event_count": str(words[1]),
        "previous_sample0": u64(2), "expected_sample0": u64(4),
        "actual_sample0": u64(6), "detail": words[8],
        "model_id": u64(9), "receive_session_id": u64(11),
        "sync_generation": u64(13), "raw_words": words,
    }
    if slot in (6, 7):
        record["monitor_only"] = True
        if present:
            beat = words[8] & 0x3FF
            record.update(frame_beat=beat, packet_beat=beat & 63,
                          expected_chan0=(beat >> 6) * 256,
                          chan0=None if words[8] & 0x400 else words[8] >> 16)
    elif slot == 2 and present:
        record.update(chan0=words[8] >> 16, packet_beat=words[8] & 0xFFFF)
    return record


def snapshot(core, timeout=0.5):
    result = capability(core)
    if not result["supported"]:
        return {**result, "state": "UNSUPPORTED", "records": []}
    c = core.ctrl
    slots = LAYOUTS[result["version"]][0]
    flags = int(c.read(BASE))
    sequence = int(c.read(BASE + 8))
    errors = int(c.read(BASE + 12))
    # Reconcile a pending request, including one left after a caller timeout.
    # It must not be replaced by a second snapshot request.
    reconciled = bool(flags & 1)
    if not reconciled:
        if sequence == 0xFFFFFFFF:
            raise RuntimeError("integrity snapshot sequence exhausted")
        c.write(BASE + 4, 1)
        sequence += 1
    deadline = time.monotonic() + timeout
    while True:
        flags = int(c.read(BASE))
        if flags == 2 and int(c.read(BASE + 8)) == sequence:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("integrity snapshot acknowledgement timeout; request retained")
        time.sleep(0.001)
    records = [decode_record([int(c.read(RECORD_BASE + slot * 64 + w * 4))
                              for w in range(16)], slot)
               for slot in range(slots)]
    if int(c.read(BASE)) != 2 or int(c.read(BASE + 8)) != sequence or int(c.read(BASE + 12)) != errors:
        raise RuntimeError("integrity snapshot changed while reading")
    return {
        **result, "state": "FAULT" if any(r["fault"] for r in records) else "NO_FAULT_OBSERVED",
        "snapshot_sequence": str(sequence), "reconciled_pending_request": reconciled,
        "coherence": "per_clock_domain; common request, distinct capture edges",
        "clear_policy": "new observation or hardware reset; STOP preserves first error",
        "records": records,
    }
