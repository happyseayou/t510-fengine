"""Exact hardware identities shared by current Python control and packaging.

Only the current core may be controlled. Historical SPEC metadata is read-only.
Unknown cores are never accepted by a monotonic version comparison.
"""
CURRENT_CORE_VERSION = 0x0001003B
GAIN_CORE_VERSIONS = (CURRENT_CORE_VERSION,)
HISTORICAL_GAIN_CORE_VERSIONS = (0x00010038, 0x00010039, 0x0001003A, CURRENT_CORE_VERSION)
CORRECTION_CORE_VERSIONS = GAIN_CORE_VERSIONS
SPEC_CONTRACTS = {
    0x00010038: (4, 160),
    0x00010039: (5, 192),
    0x0001003A: (7, 256),
    CURRENT_CORE_VERSION: (8, 256),
}


def spec_contract(core_version):
    try:
        version, size = SPEC_CONTRACTS[int(core_version)]
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("unsupported core for current SPEC contract") from error
    return {"version": version, "header_bytes": size}
