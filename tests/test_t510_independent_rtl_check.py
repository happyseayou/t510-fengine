import pytest

from scripts.t510_independent_rtl_check import COMPLETION_MARKERS, validate_simulation_log


def test_checksum_subtest_does_not_hide_packetizer_assertion():
    log = ('PASS IPv4 checksum: 20000 independent sums including full carry\n'
           '[18519000] CHECK FAILED: v6 receiver session\n'
           'Error: v6 receiver session\n')
    with pytest.raises(RuntimeError, match='simulation error'):
        validate_simulation_log('tb_spec_udp_cmac512_v7', log)


@pytest.mark.parametrize('top', COMPLETION_MARKERS)
def test_only_matching_completion_marker_accepts_test(top):
    validate_simulation_log(top, '[20937000] '+COMPLETION_MARKERS[top]+'\n')
    with pytest.raises(RuntimeError, match='completion marker'):
        validate_simulation_log(top, 'PASS IPv4 checksum\n')


def test_v5_completion_cannot_complete_v6_and_fatal_overrides_pass():
    with pytest.raises(RuntimeError, match='completion marker'):
        validate_simulation_log('tb_spec_udp_cmac512_v7', '[20937000] PASS: tb_spec_udp_cmac512\n')
    with pytest.raises(RuntimeError, match='simulation error'):
        validate_simulation_log('tb_spec_udp_cmac512', 'Fatal: broken FIFO\n[20937000] PASS: tb_spec_udp_cmac512\n')


def test_early_arm_rejection_is_not_full_source_test():
    with pytest.raises(RuntimeError, match='completion marker'):
        validate_simulation_log('tb_science_source_controller', 'PASS source controller rejects arm before model prefetch completes\n')
