"""Exact hardware identities shared by current Python control and packaging.

Legacy joint tracking is deliberately separate: core3a uses independent queues.
Unknown cores are never accepted by a monotonic version comparison.
"""
CURRENT_CORE_VERSION = 0x0001003A
GAIN_CORE_VERSIONS = (0x00010038, 0x00010039, CURRENT_CORE_VERSION)
CORRECTION_CORE_VERSIONS = GAIN_CORE_VERSIONS
SPEC_CONTRACTS = {
    0x00010038: (4, 160),
    0x00010039: (5, 192),
    CURRENT_CORE_VERSION: (6, 256),
}


def spec_contract(core_version):
    try:
        version, size = SPEC_CONTRACTS[int(core_version)]
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("unsupported core for current SPEC contract") from error
    return {"version": version, "header_bytes": size}
