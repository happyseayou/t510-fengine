module t510_fengine_top (
    input  wire         clk,
    input  wire         rst_n,
    input  wire         ctrl_clk,
    input  wire         ctrl_rst_n,
    input  wire         pps_in,
    input  wire         ref_lock_in,
    input  wire         rfdc_ready_in,
    input  wire [31:0]  s_axi_awaddr,
    input  wire         s_axi_awvalid,
    output wire         s_axi_awready,
    input  wire [31:0]  s_axi_wdata,
    input  wire [3:0]   s_axi_wstrb,
    input  wire         s_axi_wvalid,
    output wire         s_axi_wready,
    output wire [1:0]   s_axi_bresp,
    output wire         s_axi_bvalid,
    input  wire         s_axi_bready,
    input  wire [31:0]  s_axi_araddr,
    input  wire         s_axi_arvalid,
    output wire         s_axi_arready,
    output wire [31:0]  s_axi_rdata,
    output wire [1:0]   s_axi_rresp,
    output wire         s_axi_rvalid,
    input  wire         s_axi_rready,
    input  wire [1023:0] s_axis_adc_tdata,
    input  wire [31:0]  s_axis_adc_tuser,
    input  wire [63:0]  s_axis_adc_sample0,
    input  wire         s_axis_adc_tvalid,
    input  wire         s_axis_adc_tlast,
    output wire         s_axis_adc_tready,
    input  wire [255:0] s_axis_preview_tdata0,
    input  wire [255:0] s_axis_preview_tdata1,
    input  wire [255:0] s_axis_preview_tdata2,
    input  wire [255:0] s_axis_preview_tdata3,
    input  wire [63:0]  s_axis_preview_sample0,
    input  wire         s_axis_preview_tvalid,
    input  wire [31:0]  rfdc_status_flags,
    input  wire [63:0]  rfdc_sample_count,
    input  wire [31:0]  rfdc_dropped_count,
    input  wire [15:0]  rfdc_current_valid_mask,
    input  wire [15:0]  rfdc_seen_valid_mask,
    output wire [15:0]  rfdc_active_port_mask,
    output wire [63:0]  m_axis_tx_tdata,
    output wire [7:0]   m_axis_tx_tkeep,
    output wire         m_axis_tx_tvalid,
    output wire         m_axis_tx_tlast,
    input  wire         m_axis_tx_tready,
    input  wire         cmac_tx_clk,
    input  wire         cmac_tx_rst_n,
    output wire [511:0] cmac_tx_axis_tdata,
    output wire [63:0]  cmac_tx_axis_tkeep,
    output wire         cmac_tx_axis_tvalid,
    output wire         cmac_tx_axis_tlast,
    input  wire         cmac_tx_axis_tready,
    output wire [5:0]   m_axi_ddr_awid,
    output wire [39:0]  m_axi_ddr_awaddr,
    output wire [7:0]   m_axi_ddr_awlen,
    output wire [2:0]   m_axi_ddr_awsize,
    output wire [1:0]   m_axi_ddr_awburst,
    output wire         m_axi_ddr_awlock,
    output wire [3:0]   m_axi_ddr_awcache,
    output wire [2:0]   m_axi_ddr_awprot,
    output wire [3:0]   m_axi_ddr_awqos,
    output wire         m_axi_ddr_awvalid,
    input  wire         m_axi_ddr_awready,
    output wire [127:0] m_axi_ddr_wdata,
    output wire [15:0]  m_axi_ddr_wstrb,
    output wire         m_axi_ddr_wlast,
    output wire         m_axi_ddr_wvalid,
    input  wire         m_axi_ddr_wready,
    input  wire [5:0]   m_axi_ddr_bid,
    input  wire [1:0]   m_axi_ddr_bresp,
    input  wire         m_axi_ddr_bvalid,
    output wire         m_axi_ddr_bready,
    output wire [5:0]   m_axi_ddr_arid,
    output wire [39:0]  m_axi_ddr_araddr,
    output wire [7:0]   m_axi_ddr_arlen,
    output wire [2:0]   m_axi_ddr_arsize,
    output wire [1:0]   m_axi_ddr_arburst,
    output wire         m_axi_ddr_arlock,
    output wire [3:0]   m_axi_ddr_arcache,
    output wire [2:0]   m_axi_ddr_arprot,
    output wire [3:0]   m_axi_ddr_arqos,
    output wire         m_axi_ddr_arvalid,
    input  wire         m_axi_ddr_arready,
    input  wire [5:0]   m_axi_ddr_rid,
    input  wire [127:0] m_axi_ddr_rdata,
    input  wire [1:0]   m_axi_ddr_rresp,
    input  wire         m_axi_ddr_rlast,
    input  wire         m_axi_ddr_rvalid,
    output wire         m_axi_ddr_rready,
    input  wire [31:0]  tx_link_status_flags,
    input  wire [31:0]  tx_dry_run_packet_count,
    input  wire [31:0]  tx_dry_run_byte_count,
    output wire         dac_tone_enable,
    output wire [15:0]  dac_tone_amplitude,
    output wire [31:0]  dac_tone_phase_step,
    output wire [7:0]   dac_enable_mask,
    output wire [127:0] dac_tone_amplitude_vec,
    output wire [255:0] dac_tone_phase_step_vec,
    output wire [255:0] dac_tone_phase0_vec,
    output wire [255:0] dac_tone_phase_inject_vec,
    output wire [15:0]  dac_tone_mode_vec,
    output wire [31:0]  dac_phase_epoch,
    input wire source_model_clk,
    input wire [255:0] source_applied_identity,
    input wire source_calibrating,
    input wire [12:0] source_model_rd_addr,
    output wire [31:0] source_model_rd_data,
    output wire [5:0] science_published_gray,
    output wire science_arm_toggle, science_cancel_toggle, science_reset_toggle,
    input wire [5:0] source_consumed_gray,
    input wire source_active, source_expired, source_time_invalid, source_saturated,
    input wire [63:0] source_invalid_start_adc, source_invalid_until_adc, source_current_epoch,
    output wire source_wr_en,
    output wire [7:0] source_wr_addr, source_rd_addr,
    output wire [31:0] source_wr_data,
    output wire [3:0] source_wr_strb,
    input wire [31:0] source_rd_data,
    output wire capture_wr_en,
    output wire [7:0] capture_wr_addr, capture_rd_addr,
    output wire [31:0] capture_wr_data,
    output wire [3:0] capture_wr_strb,
    input wire [31:0] capture_rd_data,
    output wire         irq
);

    localparam integer CORRECTION_EXTRA_W=1856;
    localparam integer CORRECTION_SIDE_W=CORRECTION_EXTRA_W+64;
    localparam integer SPEC_SIDE_W=1216;
    localparam [1:0] MODE_SPEC     = 2'd0;
    localparam [1:0] MODE_TIME     = 2'd1;
    localparam [1:0] MODE_DUAL     = 2'd2;
    localparam [1:0] MODE_SNAPSHOT = 2'd3;
    localparam bit   TIME_DDR_RING_COMPILED = 1'b0;
    localparam integer TX_ENDPOINTS = 24;
    localparam integer TX_SPEC_ROUTES = 16;
    localparam integer TX_TIME_ROUTES = 8;
    localparam [2:0] SCIENCE_MODE_TIME_ONLY = 3'd1;
    localparam [2:0] SCIENCE_MODE_SPEC_ONLY = 3'd2;
    localparam [2:0] SCIENCE_MODE_TIME_SPEC = 3'd3;
    localparam [15:0] FFT_ONLY_DEFAULT_SHIFT = 16'h0556;
    integer tx_reset_idx;

    wire [15:0] ctrl_board_id;
    wire [1:0]  ctrl_mode;
    wire        ctrl_arm_latched;
    wire        ctrl_soft_epoch_pulse;
    wire        ctrl_stop_pulse;
    wire        ctrl_soft_reset_pulse;
    wire        ctrl_scheduled_sync_prepare_pulse;
    wire        ctrl_scheduled_sync_arm_pulse;
    wire        ctrl_scheduled_sync_abort_pulse;
    wire        ctrl_scheduled_sync_clear_status_pulse;
    wire [63:0] ctrl_scheduled_sync_generation;
    wire [63:0] ctrl_scheduled_sync_target_pps_count;
    wire [63:0] ctrl_scheduled_sync_epoch_tai_seconds;
    wire [63:0] ctrl_scheduled_sync_first_sample0;
    wire [63:0] ctrl_scheduled_sync_observation_tag;
    wire [31:0] ctrl_scheduled_sync_signal_chain_tag;
    wire [31:0] ctrl_scheduled_sync_schedule_tag;
    wire [31:0] ctrl_mts_result_id;
    wire [1:0]  ctrl_sync_mode;
    wire [1:0]  ctrl_clock_ref;
    wire [31:0] ctrl_sample_rate_hz;
    wire [1:0] ctrl_science_sample_rate_mode_cfg;
    wire [15:0] ctrl_quant_mode;
    wire [15:0] ctrl_scale_mode;
    wire [31:0] ctrl_scale_id;
    wire [15:0] ctrl_time_payload_nsamp;
    wire [15:0] ctrl_spec_time_count;
    wire [15:0] ctrl_spec_chan_count;
    wire        ctrl_pfb_enable;
    wire        ctrl_pfb_clear_pulse;
    wire [15:0] ctrl_pfb_taps;
    wire [15:0] ctrl_pfb_fft_shift;
    wire [31:0] ctrl_pfb_chan0;
    wire [15:0] ctrl_pfb_chan_count;
    wire [15:0] ctrl_pfb_time_count;
    wire        ctrl_pfb_coeff_load_start_pulse;
    wire        ctrl_pfb_coeff_commit_pulse;
    wire        ctrl_pfb_coeff_abort_pulse;
    wire        ctrl_pfb_coeff_write_pulse;
    wire [3:0]  ctrl_pfb_coeff_requested_taps;
    wire [14:0] ctrl_pfb_coeff_index;
    wire signed [17:0] ctrl_pfb_coeff_data;
    wire [31:0] ctrl_pfb_coeff_id;
    wire [31:0] ctrl_chan_split;
    wire [31:0] ctrl_src_ip;
    wire [31:0] ctrl_dgx_a_ip;
    wire [31:0] ctrl_dgx_b_ip;
    wire [31:0] ctrl_time_dst_ip;
    wire [47:0] ctrl_src_mac;
    wire [47:0] ctrl_dgx_a_mac;
    wire [47:0] ctrl_dgx_b_mac;
    wire [15:0] ctrl_src_udp_port;
    wire [15:0] ctrl_dgx_a_udp_port;
    wire [15:0] ctrl_dgx_b_udp_port;
    wire [15:0] ctrl_time_udp_port;
    wire [31:0] ctrl_tx_control;
    wire        ctrl_tx_clear_pulse;
    wire [TX_ENDPOINTS-1:0]  ctrl_tx_endpoint_enable;
    wire [TX_ENDPOINTS*32-1:0] ctrl_tx_endpoint_ip_vec;
    wire [TX_ENDPOINTS*48-1:0] ctrl_tx_endpoint_mac_vec;
    wire [TX_ENDPOINTS*16-1:0] ctrl_tx_endpoint_src_port_vec;
    wire [TX_ENDPOINTS*16-1:0] ctrl_tx_endpoint_dst_port_vec;
    wire [31:0] ctrl_qsfp_test_interval_cycles;
    wire [TX_SPEC_ROUTES-1:0]  ctrl_tx_spec_route_enable;
    wire [TX_SPEC_ROUTES*32-1:0] ctrl_tx_spec_route_chan0_vec;
    wire [TX_SPEC_ROUTES*16-1:0] ctrl_tx_spec_route_chan_count_vec;
    wire [TX_SPEC_ROUTES*8-1:0] ctrl_tx_spec_route_endpoint_vec;
    wire [7:0]  ctrl_tx_time_route_enable;
    wire [127:0] ctrl_tx_time_route_input_mask_vec;
    wire [TX_TIME_ROUTES*8-1:0] ctrl_tx_time_route_endpoint_vec;
    wire [15:0] ctrl_rfdc_active_mask;
    wire        ctrl_dac_tone_enable;
    wire [15:0] ctrl_dac_tone_amplitude;
    wire [31:0] ctrl_dac_tone_phase_step;
    wire [7:0]  ctrl_dac_enable_mask;
    wire [127:0] ctrl_dac_tone_amplitude_vec;
    wire [255:0] ctrl_dac_tone_phase_step_vec;
    wire [255:0] ctrl_dac_tone_phase0_vec;
    wire [255:0] ctrl_dac_tone_phase_inject_vec;
    wire [15:0]  ctrl_dac_tone_mode_vec;
    wire [31:0]  ctrl_dac_phase_epoch;
    wire        ctrl_preview_capture_start_pulse;
    wire        ctrl_preview_capture_clear_pulse;
    wire [7:0]  ctrl_preview_input_mask;
    wire [2:0]  ctrl_preview_rd_input;
    wire [9:0]  ctrl_preview_rd_addr;
    wire [63:0] ctrl_unix_seconds;
    wire        ctrl_time_ddr_ring_enable;
    wire        ctrl_time_ddr_ring_clear_pulse;
    wire [63:0] ctrl_time_ddr_ring_base_addr;
    wire [15:0] ctrl_time_ddr_ring_slots;
    wire        ctrl_time_multiflow_enable;
    wire [2:0]  ctrl_time_multiflow_base_endpoint;
    wire [3:0]  ctrl_time_multiflow_count;

    (* ASYNC_REG = "TRUE" *) logic [15:0] board_id_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] board_id;
    (* ASYNC_REG = "TRUE" *) logic [1:0]  mode_meta;
    (* ASYNC_REG = "TRUE" *) logic [1:0]  mode;
    (* ASYNC_REG = "TRUE" *) logic [31:0] sample_rate_hz_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] sample_rate_hz;
    (* ASYNC_REG = "TRUE" *) logic [15:0] quant_mode_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] quant_mode;
    (* ASYNC_REG = "TRUE" *) logic [15:0] scale_mode_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] scale_mode;
    (* ASYNC_REG = "TRUE" *) logic [31:0] scale_id_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] scale_id;
    (* ASYNC_REG = "TRUE" *) logic [15:0] time_payload_nsamp_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] time_payload_nsamp;
    (* ASYNC_REG = "TRUE" *) logic [15:0] spec_time_count_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] spec_time_count;
    (* ASYNC_REG = "TRUE" *) logic [15:0] spec_chan_count_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] spec_chan_count;
    (* ASYNC_REG = "TRUE" *) logic [1:0]  pfb_enable_sync;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_taps_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_taps;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_fft_shift_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_fft_shift;
    (* ASYNC_REG = "TRUE" *) logic [31:0] pfb_chan0_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] pfb_chan0;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_chan_count_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_chan_count;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_time_count_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_time_count;
    (* ASYNC_REG = "TRUE" *) logic [31:0] chan_split_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] chan_split;
    (* ASYNC_REG = "TRUE" *) logic [31:0] src_ip_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] src_ip;
    (* ASYNC_REG = "TRUE" *) logic [47:0] src_mac_meta;
    (* ASYNC_REG = "TRUE" *) logic [47:0] src_mac;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_control_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_control;
    (* ASYNC_REG = "TRUE" *) logic [TX_ENDPOINTS-1:0] tx_endpoint_enable_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_ENDPOINTS-1:0] tx_endpoint_enable;
    (* ASYNC_REG = "TRUE" *) logic [TX_ENDPOINTS*32-1:0] tx_endpoint_ip_vec_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_ENDPOINTS*32-1:0] tx_endpoint_ip_vec;
    (* ASYNC_REG = "TRUE" *) logic [TX_ENDPOINTS*48-1:0] tx_endpoint_mac_vec_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_ENDPOINTS*48-1:0] tx_endpoint_mac_vec;
    (* ASYNC_REG = "TRUE" *) logic [TX_ENDPOINTS*16-1:0] tx_endpoint_src_port_vec_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_ENDPOINTS*16-1:0] tx_endpoint_src_port_vec;
    (* ASYNC_REG = "TRUE" *) logic [TX_ENDPOINTS*16-1:0] tx_endpoint_dst_port_vec_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_ENDPOINTS*16-1:0] tx_endpoint_dst_port_vec;
    (* ASYNC_REG = "TRUE" *) logic [TX_SPEC_ROUTES-1:0] tx_spec_route_enable_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_SPEC_ROUTES-1:0] tx_spec_route_enable;
    (* ASYNC_REG = "TRUE" *) logic [TX_SPEC_ROUTES*32-1:0] tx_spec_route_chan0_vec_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_SPEC_ROUTES*32-1:0] tx_spec_route_chan0_vec;
    (* ASYNC_REG = "TRUE" *) logic [TX_SPEC_ROUTES*16-1:0] tx_spec_route_chan_count_vec_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_SPEC_ROUTES*16-1:0] tx_spec_route_chan_count_vec;
    (* ASYNC_REG = "TRUE" *) logic [TX_SPEC_ROUTES*8-1:0] tx_spec_route_endpoint_vec_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_SPEC_ROUTES*8-1:0] tx_spec_route_endpoint_vec;
    (* ASYNC_REG = "TRUE" *) logic [7:0] tx_time_route_enable_meta;
    (* ASYNC_REG = "TRUE" *) logic [7:0] tx_time_route_enable;
    (* ASYNC_REG = "TRUE" *) logic [127:0] tx_time_route_input_mask_vec_meta;
    (* ASYNC_REG = "TRUE" *) logic [127:0] tx_time_route_input_mask_vec;
    (* ASYNC_REG = "TRUE" *) logic [TX_TIME_ROUTES*8-1:0] tx_time_route_endpoint_vec_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_TIME_ROUTES*8-1:0] tx_time_route_endpoint_vec;
    (* ASYNC_REG = "TRUE" *) logic [15:0] rfdc_active_mask_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] rfdc_active_mask;
    (* ASYNC_REG = "TRUE" *) logic [1:0]  sync_mode_meta;
    (* ASYNC_REG = "TRUE" *) logic [1:0]  sync_mode;
    (* ASYNC_REG = "TRUE" *) logic [63:0] unix_seconds_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0] unix_seconds;
    (* ASYNC_REG = "TRUE" *) logic [63:0] scheduled_sync_generation_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0] scheduled_sync_generation;
    (* ASYNC_REG = "TRUE" *) logic [63:0] scheduled_sync_target_pps_count_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0] scheduled_sync_target_pps_count;
    (* ASYNC_REG = "TRUE" *) logic [63:0] scheduled_sync_epoch_tai_seconds_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0] scheduled_sync_epoch_tai_seconds;
    (* ASYNC_REG = "TRUE" *) logic [63:0] scheduled_sync_first_sample0_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0] scheduled_sync_first_sample0;
    (* ASYNC_REG = "TRUE" *) logic [63:0] scheduled_sync_observation_tag_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0] scheduled_sync_observation_tag;
    (* ASYNC_REG = "TRUE" *) logic [31:0] scheduled_sync_signal_chain_tag_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] scheduled_sync_signal_chain_tag;
    (* ASYNC_REG = "TRUE" *) logic [31:0] scheduled_sync_schedule_tag_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] scheduled_sync_schedule_tag;
    (* ASYNC_REG = "TRUE" *) logic [31:0] mts_result_id_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] mts_result_id;
    (* ASYNC_REG = "TRUE" *) logic [1:0]  arm_latched_sync;
    logic        ctrl_soft_epoch_toggle;
    logic        ctrl_stop_toggle;
    logic        ctrl_soft_reset_toggle;
    logic        ctrl_scheduled_sync_prepare_toggle;
    logic        ctrl_scheduled_sync_arm_toggle;
    logic        ctrl_scheduled_sync_abort_toggle;
    logic        ctrl_scheduled_sync_clear_status_toggle;
    logic        ctrl_pfb_clear_toggle;
    logic        ctrl_pfb_coeff_load_start_toggle;
    logic        ctrl_pfb_coeff_commit_toggle;
    logic        ctrl_pfb_coeff_abort_toggle;
    logic        ctrl_pfb_coeff_write_toggle;
    logic        ctrl_tx_clear_toggle;
    logic        ctrl_time_ddr_ring_clear_toggle;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  soft_epoch_toggle_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  stop_toggle_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  soft_reset_toggle_sync;
    (* ASYNC_REG = "TRUE" *) logic [3:0]  scheduled_sync_prepare_toggle_sync;
    (* ASYNC_REG = "TRUE" *) logic [3:0]  scheduled_sync_arm_toggle_sync;
    (* ASYNC_REG = "TRUE" *) logic [3:0]  scheduled_sync_abort_toggle_sync;
    (* ASYNC_REG = "TRUE" *) logic [3:0]  scheduled_sync_clear_status_toggle_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  pfb_clear_toggle_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  pfb_coeff_load_start_toggle_cmac_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  pfb_coeff_commit_toggle_cmac_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  pfb_coeff_abort_toggle_cmac_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  pfb_coeff_write_toggle_cmac_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  tx_clear_toggle_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  tx_clear_toggle_cmac_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  time_ddr_ring_clear_toggle_cmac_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  packet_stream_reset_toggle_cmac_sync;
    logic        soft_epoch_toggle_seen;
    logic        stop_toggle_seen;
    logic        soft_reset_toggle_seen;
    logic        scheduled_sync_prepare_toggle_seen;
    logic        scheduled_sync_arm_toggle_seen;
    logic        scheduled_sync_abort_toggle_seen;
    logic        scheduled_sync_clear_status_toggle_seen;
    logic        pfb_clear_toggle_seen;
    logic        pfb_coeff_load_start_toggle_cmac_seen;
    logic        pfb_coeff_commit_toggle_cmac_seen;
    logic        pfb_coeff_abort_toggle_cmac_seen;
    logic        pfb_coeff_write_toggle_cmac_seen;
    logic        tx_clear_toggle_seen;
    logic        tx_clear_toggle_cmac_seen;
    logic        time_ddr_ring_clear_toggle_cmac_seen;
    logic        packet_stream_reset_toggle_cmac_seen;
    logic        packet_stream_reset_toggle_cmac_src;
    wire         arm_latched;
    wire         soft_epoch_pulse;
    wire         stop_pulse;
    wire         soft_reset_pulse;
    wire         scheduled_sync_prepare_pulse;
    wire         scheduled_sync_arm_pulse;
    wire         scheduled_sync_abort_pulse;
    wire         scheduled_sync_clear_status_pulse;
    wire         pfb_clear_pulse;
    wire         pfb_coeff_load_start_pulse_cmac;
    wire         pfb_coeff_commit_pulse_cmac;
    wire         pfb_coeff_abort_pulse_cmac;
    wire         pfb_coeff_write_pulse_cmac;
    wire         tx_clear_pulse;
    wire         tx_clear_pulse_cmac;
    wire         time_ddr_ring_clear_pulse_cmac;
    wire         packet_stream_reset_pulse_cmac;
    logic [1:0]  mode_prev;
    logic [31:0] mode_switch_reset_count;
    wire         mode_change_pulse;
    wire         packet_stream_reset_pulse;

    wire [3:0]  fsm_state;
    wire        armed;
    wire        streaming;
    wire        waiting_for_epoch;
    wire        epoch_reset_pulse;
    wire [3:0]  direct_fsm_state;
    wire        direct_armed;
    wire        direct_streaming;
    wire        direct_waiting_for_epoch;
    wire        direct_epoch_reset_pulse;
    wire        scheduled_sync_selected;
    wire        scheduled_sync_armed;
    wire        scheduled_sync_streaming;
    wire        scheduled_sync_release_stream_now;
    wire        scheduled_sync_waiting_for_epoch;
    wire        scheduled_sync_epoch_reset_pulse;
    wire        scheduled_sync_epoch_valid;
    wire [3:0]  scheduled_sync_state;
    wire [31:0] scheduled_sync_status;
    wire [31:0] scheduled_sync_error;
    wire [63:0] scheduled_sync_active_generation;
    wire [63:0] scheduled_sync_active_target_pps_count;
    wire [63:0] scheduled_sync_active_epoch_tai_seconds;
    wire [63:0] scheduled_sync_active_first_sample0;
    wire [63:0] scheduled_sync_active_observation_tag;
    wire [31:0] scheduled_sync_active_signal_chain_tag;
    wire [31:0] scheduled_sync_active_schedule_tag;
    wire [31:0] scheduled_sync_active_mts_result_id;
    wire [63:0] scheduled_sync_actual_commit_pps_count;
    wire [63:0] scheduled_sync_actual_epoch_raw_sample0;
    wire [63:0] scheduled_sync_actual_first_time_sample0;
    wire [63:0] scheduled_sync_actual_first_spec_sample0;
    wire [63:0] observation_adc_sample0;
    wire        pps_seen;
    logic [63:0] pps_count;
    wire [31:0] error_flags;
    (* ASYNC_REG = "TRUE" *) logic [1:0] pps_sync;
    logic       pps_count_d;
    logic       pps_seen_latched;
    (* ASYNC_REG = "TRUE" *) logic       pps_seen_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic       pps_seen_ctrl;
    (* ASYNC_REG = "TRUE" *) logic       ref_lock_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic       ref_lock_ctrl;

    wire [31:0] monitor_sample_count;
    wire [255:0] clip_counts;
    wire [255:0] mean_mags;
    wire        preview_busy_ctrl;
    wire        preview_done_ctrl;
    wire        preview_error_ctrl;
    wire [31:0] preview_capture_count_ctrl;
    wire [63:0] preview_sample0_ctrl;
    wire [31:0] preview_rd_data_ctrl;

    wire spec_enable;
    wire time_enable;
    wire snapshot_enable;
    wire monitor_enable;

    localparam integer SCIENCE_DATA_W = 1024;

    wire [SCIENCE_DATA_W-1:0] science_tdata;
    wire [31:0]  science_tuser;
    wire [63:0]  science_sample0;
    wire         science_tvalid;
    wire         science_tlast;
    wire         science_tready;
    wire [31:0]  science_output_beat_count;
    wire [31:0]  science_dropped_beat_count;
    wire         science_aa100_active;
    wire         science_aa100_primed;
    wire [31:0]  science_aa100_coeff_version;

    wire [SCIENCE_DATA_W-1:0] spec_tdata;
    wire [31:0]  spec_tuser;
    wire [63:0]  spec_sample0;
    wire         spec_tvalid;
    wire         spec_tlast;
    wire         spec_tready;
    wire [SCIENCE_DATA_W-1:0] time_tdata;
    wire [31:0]  time_tuser;
    wire [63:0]  time_sample0_sideband;
    wire         time_tvalid;
    wire         time_tlast;
    wire tracking_wr_en;
    wire [7:0] tracking_wr_addr, tracking_rd_addr;
    wire [31:0] tracking_wr_data, tracking_rd_data;
    wire [3:0] tracking_wr_strb;
    wire independent_wr_en;
    wire [15:0] independent_wr_addr,independent_rd_addr;
    wire [31:0] independent_wr_data;
    wire [31:0] integrity_rd_data,independent_read_data;
    wire [3:0] independent_wr_strb;
    wire [5:0] receiver_published_gray;
    wire receiver_arm_toggle,receiver_cancel_toggle,receiver_reset_toggle;
    wire independent_pps_time_valid;
    wire receiver_loopback,receiver_time_valid,receiver_context_valid;
    wire [447:0] receiver_context;
    wire [319:0] source_query_identity;
    wire source_query_found,source_status_fresh,source_status_fault;
    wire [255:0] source_applied_status;
    wire [CORRECTION_EXTRA_W-1:0] provenance_extra;
    logic [CORRECTION_EXTRA_W-1:0] static_extra;
    wire context_binding_valid=receiver_time_valid && receiver_context_valid && receiver_context[328]==receiver_loopback;

    wire [12:0] tracking_read_addr;
    wire [31:0] tracking_read_data;
    wire [5:0] tracking_consumed_gray;
    wire tracking_pending, tracking_take, tracking_armed, tracking_active, tracking_expired, tracking_time_invalid;
    wire tracking_ready, tracking_coarse_changed, tracking_frame_accept;
    wire [63:0] tracking_frame_sample0, tracking_origin, tracking_target_origin;
    wire [63:0] next_tracking_tag, next_tracking_id, next_tracking_ref, next_tracking_until, next_source_epoch, next_source_id;
    wire [31:0] next_tracking_crc, next_tracking_rate;
    wire [511:0] next_tracking_delay, next_tracking_delay_rate, next_tracking_phase, next_tracking_phase_rate;
    wire [255:0] tracking_delay;
    wire [511:0] tracking_phase;
    wire [63:0] tracking_id, tracking_tag, tracking_reference, tracking_until, tracking_source_epoch, tracking_source_id;
    wire [31:0] tracking_crc;
    (* ASYNC_REG="TRUE" *) logic [1:0] correction_rate_meta, correction_rate_mode;
    wire pfb_spec_cmac_tvalid, pfb_spec_cmac_tready;
    wire [CORRECTION_EXTRA_W-1:0] delayed_spec_extra, corrected_spec_extra;
    wire [CORRECTION_EXTRA_W-1:0] qualified_delayed_extra,source_qualified_extra,guarded_source_extra;
    logic correction_receive_fault;
    wire [511:0] integrity_adc_record,integrity_coarse_record,integrity_packet_record;
    wire [511:0] integrity_cdc_record,integrity_fft_record,integrity_pack_record;
    wire [511:0] integrity_fifo_write_record,integrity_fifo_read_record;
    wire integrity_adc_invalid,integrity_adc_fault,integrity_cdc_invalid,integrity_cdc_fault;
    wire [CORRECTION_EXTRA_W-1:0] integrity_cmac_extra;
    logic integrity_epoch_toggle;
    logic [63:0] integrity_receive_session_seen;
    (* ASYNC_REG="TRUE" *) logic [2:0] integrity_epoch_sync;
    logic integrity_epoch_seen;
    (* ASYNC_REG="TRUE" *) logic [1:0] integrity_rate_meta,integrity_rate_cmac;
    (* ASYNC_REG="TRUE" *) logic [1:0] integrity_fault_sync,integrity_ack_sync;
    wire integrity_new_receiver=receiver_context_valid &&
        receiver_context[63:0]!=integrity_receive_session_seen;
    wire integrity_new_observation=epoch_reset_pulse || soft_reset_pulse || integrity_new_receiver;
    wire integrity_new_observation_cmac=integrity_epoch_sync[2]!=integrity_epoch_seen;
    wire integrity_cmac_current=integrity_ack_sync[1]==integrity_epoch_toggle;
    always_ff @(posedge clk or negedge rst_n)begin
        if(!rst_n)begin integrity_epoch_toggle<=0;integrity_fault_sync<=0;integrity_ack_sync<=0;integrity_receive_session_seen<=0;end
        else begin
            if(integrity_new_observation)integrity_epoch_toggle<=!integrity_epoch_toggle;
            if(receiver_context_valid)integrity_receive_session_seen<=receiver_context[63:0];
            integrity_fault_sync<={integrity_fault_sync[0],integrity_cdc_record[0] ||
                integrity_fft_record[0] || integrity_pack_record[0]};
            integrity_ack_sync<={integrity_ack_sync[0],integrity_epoch_seen};
        end
    end
    always_ff @(posedge cmac_tx_clk or negedge cmac_tx_rst_n)begin
        if(!cmac_tx_rst_n)begin integrity_epoch_sync<=0;integrity_epoch_seen<=0;integrity_rate_meta<=1;integrity_rate_cmac<=1;end
        else begin
            integrity_epoch_sync<={integrity_epoch_sync[1:0],integrity_epoch_toggle};
            integrity_epoch_seen<=integrity_epoch_sync[2];
            integrity_rate_meta<=ctrl_science_sample_rate_mode_cfg;
            integrity_rate_cmac<=integrity_rate_meta;
        end
    end
    assign independent_read_data=independent_rd_addr[15:8]>=8'hed &&
        independent_rd_addr[15:8]<=8'hef ? integrity_rd_data : tracking_rd_data;
    feng_integrity_registers u_integrity_registers(
        .ctrl_clk(ctrl_clk),.ctrl_rst_n(ctrl_rst_n),
        .wr_en(independent_wr_en),.wr_addr(independent_wr_addr),.rd_addr(independent_rd_addr),
        .wr_data(independent_wr_data),.wr_strb(independent_wr_strb),.rd_data(integrity_rd_data),
        .adc_clk(clk),.adc_rst_n(rst_n),.cmac_clk(cmac_tx_clk),.cmac_rst_n(cmac_tx_rst_n),
        .adc_records({integrity_packet_record,integrity_coarse_record,integrity_adc_record}),
        .cmac_records({integrity_pack_record,integrity_fft_record,integrity_cdc_record}),
        .fifo_write_record(integrity_fifo_write_record),.fifo_read_record(integrity_fifo_read_record));

    logic [31:0] correction_drop_previous;
    wire [CORRECTION_EXTRA_W-1:0] spec_feng_cdc_extra,spec_feng_cmac_extra;
    wire delayed_spec_valid, delayed_spec_ready;
    // Equal-latency reset leaves keep all interacting CMAC-domain modules
    // aligned, while removing the raw reset from their wide control fanout.
    wire [20:0] cmac_local_rst_n;
    t510_cmac_reset_tree #(.LEAVES(21)) u_cmac_reset_tree (
        .clk(cmac_tx_clk),.raw_rst_n(cmac_tx_rst_n),.local_rst_n(cmac_local_rst_n));
    // Leaves: 0=source_guard, 1=tracking_status, 2=time_ring, 3=time_slice, 4=control, 5=packet_config, 6=gain, 7=input_cdc, 8=input_slice, 9=rate, 10=snapshot, 11=model_reader, 12=model, 13=ingress, 14=delay, 15=pfb, 16=output_cdc, 17=spec_packet_cdc, 18=time_packet_cdc, 19=mux, 20=output_slice

    feng_source_validity_guard #(.EXTRA_W(CORRECTION_EXTRA_W)) u_source_validity_guard (
        .clk(clk),.rst_n(rst_n),.calibrating(source_calibrating),
        .accepted(delayed_spec_valid && delayed_spec_ready),
        .s_extra(delayed_spec_extra),.m_extra(guarded_source_extra)
    );
    assign source_qualified_extra=delayed_spec_extra[1832] ? guarded_source_extra : delayed_spec_extra;
    independent_status_cdc u_source_applied_snapshot (
        .source_clk(source_model_clk),.source_rst_n(rst_n),.source_status(source_applied_identity),
        .adc_clk(clk),.adc_rst_n(rst_n),.status(source_applied_status),.fresh(source_status_fresh),.fault(source_status_fault));
    independent_metadata u_independent_metadata (
        .s_extra(source_qualified_extra),.source_found(source_query_found),.source_identity(source_query_identity),
        .source_status(source_applied_status),.source_status_fresh(source_status_fresh),.m_extra(provenance_extra));
    logic [CORRECTION_EXTRA_W-1:0] tracking_extra;
    logic [63:0] tracking_last_frame, tracking_output_id, tracking_live_id;
    (* ASYNC_REG="TRUE" *) logic [2:0] tracking_time_sync;
    (* ASYNC_REG="TRUE" *) logic [1:0] science_stop_sync;
    (* ASYNC_REG="TRUE" *) logic [2:0] source_fault_meta, source_fault_sync;
    logic [63:0] source_invalid_start_meta, source_invalid_start_sync, source_invalid_until_meta, source_invalid_until_sync;
    logic [63:0] source_epoch_meta, source_epoch_sync;
    wire binding_fault=tracking_ready && (tracking_source_epoch!=receiver_context[0+:64] || tracking_source_id!=receiver_context[64+:64]);
    wire science_stop=correction_receive_fault || integrity_adc_fault || integrity_coarse_record[0] ||
        integrity_packet_record[0] || (integrity_cmac_current && integrity_fault_sync[1]) ||
        tracking_expired || tracking_time_invalid || binding_fault ||
        (spec_enable && !context_binding_valid) ||
        (receiver_loopback && (tracking_armed || tracking_active || spec_enable) &&
            (!source_status_fresh || source_fault_sync[0] || source_fault_sync[1] || source_applied_status[196]));
    wire tracking_selected=(tracking_armed || tracking_active || tracking_expired || tracking_time_invalid) && tracking_frame_sample0>=tracking_origin;
    function automatic signed [31:0] tracking_fine(input signed [31:0] code);
        reg round_up;
        begin
            // Subtracting the rounded integer only changes the upper bits:
            // the Q16 fraction is either [0,+0.5] or [-0.5,0). Preserve the
            // negative tie (+0.5 fraction) without a second 32-bit carry chain.
            round_up=code[15] && (!code[31] || |code[14:0]);
            tracking_fine={{16{round_up}},code[15:0]};
        end
    endfunction
    always_ff @(posedge clk or negedge rst_n)
        if(!rst_n) science_stop_sync<=0;
        else science_stop_sync<={science_stop_sync[0],science_stop};
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            tracking_time_sync<=0; source_fault_meta<=0; source_fault_sync<=0; source_epoch_meta<=0; source_epoch_sync<=0;
            source_invalid_start_meta<=0; source_invalid_start_sync<=0;
            source_invalid_until_meta<=0; source_invalid_until_sync<=0;
            tracking_last_frame<=0; tracking_live_id<=0;
        end else begin
            tracking_time_sync<={tracking_time_sync[1:0],receiver_time_valid && context_binding_valid};
            source_fault_meta<={source_saturated === 1'b1,source_time_invalid === 1'b1,source_expired === 1'b1};
            source_fault_sync<=source_fault_meta;source_epoch_meta<=source_current_epoch;source_epoch_sync<=source_epoch_meta;
            source_invalid_start_meta<=source_invalid_start_adc; source_invalid_start_sync<=source_invalid_start_meta;
            source_invalid_until_meta<=source_invalid_until_adc; source_invalid_until_sync<=source_invalid_until_meta;
            if(tracking_frame_accept) begin
                tracking_last_frame<=tracking_frame_sample0;
                if(tracking_selected && tracking_ready) tracking_live_id<=tracking_id;
            end
        end
    end
    // Output identity is observed in the domain that actually emits it.
    // science_model_queue snapshots this bundle with a separate ACK.
    always_ff @(posedge cmac_tx_clk or negedge cmac_local_rst_n[1])
        if(!cmac_local_rst_n[1]) tracking_output_id<=0;
        else if(pfb_spec_cmac_tvalid && pfb_spec_cmac_tready && corrected_spec_extra[255:224]==1)
            tracking_output_id<=corrected_spec_extra[63:0];
    always_comb begin
        tracking_extra='0;
        tracking_extra[63:0]=tracking_id; tracking_extra[127:64]=tracking_tag;
        tracking_extra[191:128]=tracking_reference; tracking_extra[223:192]=tracking_crc;
        tracking_extra[255:224]=32'd1;
        if(tracking_coarse_changed) tracking_extra[255:224]=32'd2;
        if(!tracking_ready) tracking_extra[255:224]=
            (tracking_expired || (tracking_until>tracking_reference && tracking_frame_sample0>=tracking_until)) ? 32'd32 : 32'd64;
        if(receiver_loopback && source_fault_sync[0]) tracking_extra[255:224]=32'd32;
        if(receiver_loopback && source_fault_sync[1]) tracking_extra[255:224]=32'd64;
        if(receiver_loopback && source_fault_sync[2]) tracking_extra[255:224]=(tracking_extra[255:224]&~32'd1)|32'd8;
        // Conservative coverage of every per-input ring read plus the complete
        // current input frame. PFB further unions all eight contributing frames.
        if(receiver_loopback && source_invalid_until_sync>source_invalid_start_sync &&
           tracking_frame_sample0+(correction_rate_mode==1 ? 64'd16382 : 64'd8191)>source_invalid_start_sync &&
           tracking_frame_sample0<source_invalid_until_sync+(correction_rate_mode==1 ? 64'd8190 : 64'd4095))
            tracking_extra[255:224]=(tracking_extra[255:224]&~32'd1)|32'd4;
        tracking_extra[319:256]=tracking_reference; tracking_extra[383:320]=tracking_until;
        tracking_extra[447:384]=receiver_loopback ? receiver_context[384+:64] : 64'd0;
        tracking_extra[1344+:64]=tracking_source_epoch;tracking_extra[1408+:64]=tracking_source_id;
        tracking_extra[1472+:192]=receiver_context[128+:192];
        tracking_extra[1824+:32]=receiver_context[320+:32];
        if(!context_binding_valid || binding_fault)tracking_extra[255:224]=(tracking_extra[255:224]&~32'd1)|32'd64;
        for(integer ch=0;ch<8;ch=ch+1) tracking_extra[512+ch*32+:32]=tracking_fine($signed(tracking_delay[ch*32+:32]));
        tracking_extra[1279:768]=tracking_phase; tracking_extra[1280]=1;
    end
    always_comb begin
        static_extra='0;static_extra[255:224]=context_binding_valid ? 32'd1 : 32'd64;
        static_extra[1344+:320]=receiver_context[0+:320];
        static_extra[1824+:32]=receiver_context[320+:32];
    end
    wire correction_wr_en, correction_request, correction_ack;
    wire [7:0] correction_wr_addr, correction_rd_addr;
    wire [31:0] correction_wr_data, correction_rd_data, correction_crc;
    wire [3:0] correction_wr_strb;
    wire [255:0] correction_delay_bank, correction_clip_counts;
    wire [63:0] correction_id, correction_tag, correction_effective;
    wire correction_snapshot_request, correction_snapshot_ack;
    wire [255:0] correction_held_counts;
    wire correction_coeff_write, correction_coeff_bank;
    wire [15:0] correction_coeff_index;
    wire [17:0] correction_coeff_data;
    wire [1023:0] delayed_spec_data;
    wire [63:0] delayed_spec_sample0;
    wire [135:0] gain_time_bank, gain_spec_bank, time_gain_active, spec_gain_active;
    wire gain_request, gain_snapshot_request;
    wire [1:0] gain_ack, gain_snapshot_ack;
    wire [255:0] gain_time_counts, gain_spec_counts, time_clip_counts, spec_clip_counts;
    wire [SCIENCE_DATA_W-1:0] gained_time_data;
    wire [63:0] gained_time_sample0;
    wire gained_time_valid, gain_time_input_ready;
    wire         time_tready;
    wire         inactive_time_tready;
    wire         wide_time_tready;
    wire [SCIENCE_DATA_W-1:0] snapshot_tdata;
    wire [31:0]  snapshot_tuser;
    wire [63:0]  snapshot_sample0;
    wire         snapshot_tvalid;
    wire         snapshot_tlast;
    wire         snapshot_tready;
    wire [SCIENCE_DATA_W-1:0] monitor_tdata;
    wire [31:0]  monitor_tuser;
    wire [63:0]  monitor_sample0;
    wire         monitor_tvalid;
    wire         monitor_tlast;
    wire         monitor_tready;

    wire [SCIENCE_DATA_W-1:0] quant_spec_tdata;
    wire         quant_clip_any;
    wire [SCIENCE_DATA_W-1:0] spec_feng_cmac_tdata;
    wire [63:0]  spec_feng_cmac_sample0;
    wire         spec_feng_cmac_tvalid;
    wire         spec_feng_cmac_tready;
    wire [SCIENCE_DATA_W-1:0] spec_feng_cdc_tdata;
    wire [63:0]  spec_feng_cdc_sample0;
    wire         spec_feng_cdc_tvalid;
    wire         spec_feng_cdc_tready;
    wire         spec_feng_input_cdc_ready;
    wire         spec_feng_cmac_fifo_full;
    wire         spec_feng_cmac_fifo_empty;
    wire [31:0]  spec_feng_cmac_wr_level_words;
    wire [31:0]  spec_feng_cmac_rd_level_words;
    wire [SCIENCE_DATA_W-1:0] pfb_spec_cmac_tdata;
    wire [63:0]  pfb_spec_cmac_sample0;
    wire         pfb_spec_cmac_to_data_fifo_full;
    wire         pfb_spec_cmac_to_data_fifo_empty;
    wire [31:0]  pfb_spec_cmac_to_data_wr_level_words;
    wire [31:0]  pfb_spec_cmac_to_data_rd_level_words;
    wire [SPEC_SIDE_W-1:0] pfb_spec_cmac_sideband;
    wire [SPEC_SIDE_W-1:0] pfb_spec_sideband;
    wire [SCIENCE_DATA_W-1:0] pfb_spec_tdata;
    wire [63:0]  pfb_spec_sample0;
    wire         pfb_spec_tvalid;
    wire         pfb_spec_tready;
    wire         inactive_pfb_spec_tready;
    wire         wide_pfb_spec_tready;
    wire [31:0] pfb_status;
    wire [17:0] pfb_quality;
    wire [31:0] pfb_frame_count;
    wire [31:0] pfb_overflow_count;
    wire [31:0] pfb_data_halt_count;
    wire [31:0] pfb_xfft_event_count;
    wire [31:0] pfb_tile_overflow_count;
    wire [31:0] pfb_xfft_tlast_unexpected_count;
    wire [31:0] pfb_xfft_tlast_missing_count;
    wire [31:0] pfb_xfft_fft_overflow_count;
    wire [31:0] pfb_xfft_data_out_halt_count;
    wire [31:0] pfb_xfft_status_halt_count;
    wire [31:0] pfb_capture_backpressure_count;
    wire [31:0] pfb_frame_sample0_overflow_count;
    wire [31:0] pfb_input_fifo_level;
    wire [31:0] pfb_peak_chan;
    wire [31:0] pfb_peak_power;
    wire [31:0] pfb_coeff_status;
    wire [31:0] pfb_coeff_loaded_count;
    wire [31:0] pfb_coeff_active_id;
    wire [31:0] pfb_coeff_active_checksum;
    wire [31:0] pfb_coeff_error_count;
    wire [31:0] pfb_packet_chan0;
    wire [15:0] pfb_packet_chan_count;
    wire [15:0] pfb_packet_time_count;
    wire [31:0] pfb_packet_chan0_data;
    wire [15:0] pfb_packet_chan_count_data;
    wire [15:0] pfb_packet_time_count_data;
    wire [15:0] pfb_taps_data;
    wire [15:0] pfb_fft_shift_data;
    wire [31:0] pfb_status_data;
    wire [31:0] spec_product_status_flags;
    wire [2:0] ctrl_science_output_mode_cfg;
    wire [31:0] ctrl_time_live_interval_beats;
    (* ASYNC_REG = "TRUE" *) logic        time_multiflow_enable_meta;
    (* ASYNC_REG = "TRUE" *) logic        time_multiflow_enable;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  time_multiflow_base_endpoint_meta;
    (* ASYNC_REG = "TRUE" *) logic [2:0]  time_multiflow_base_endpoint;
    (* ASYNC_REG = "TRUE" *) logic [3:0]  time_multiflow_count_meta;
    (* ASYNC_REG = "TRUE" *) logic [3:0]  time_multiflow_count;
    (* ASYNC_REG = "TRUE" *) logic        time_ddr_ring_enable_meta;
    (* ASYNC_REG = "TRUE" *) logic        time_ddr_ring_enable_cmac;
    (* ASYNC_REG = "TRUE" *) logic [63:0] time_ddr_ring_base_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0] time_ddr_ring_base_cmac;
    (* ASYNC_REG = "TRUE" *) logic [15:0] time_ddr_ring_slots_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] time_ddr_ring_slots_cmac;
    (* ASYNC_REG = "TRUE" *) logic [1:0] science_sample_rate_mode_meta;
    (* ASYNC_REG = "TRUE" *) logic [1:0] science_sample_rate_mode;
    (* ASYNC_REG = "TRUE" *) logic [2:0] science_output_mode_meta;
    (* ASYNC_REG = "TRUE" *) logic [2:0] science_output_mode;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_live_interval_beats_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_live_interval_beats;

    wire [63:0] spec_axis_tdata;
    wire [7:0]  spec_axis_tkeep;
    wire        spec_axis_tvalid;
    wire        spec_axis_tlast;
    wire        spec_axis_tready;

    wire [63:0] time_axis_tdata;
    wire [7:0]  time_axis_tkeep;
    wire        time_axis_tvalid;
    wire        time_axis_tlast;
    wire        time_axis_tready;

    wire [63:0] arb_tx_tdata;
    wire [7:0]  arb_tx_tkeep;
    wire        arb_tx_tvalid;
    wire        arb_tx_tlast;
    wire        arb_tx_tready;

    wire [31:0] tx_fifo_level_words;
    wire [31:0] tx_fifo_high_water_words;
    wire [31:0] tx_fifo_backpressure_cycles;
    wire [63:0] internal_tx_tdata;
    wire [7:0]  internal_tx_tkeep;
    wire        internal_tx_tvalid;
    wire        internal_tx_tlast;
    wire        internal_tx_tready;
    wire [63:0] routed_tx_tdata;
    wire [7:0]  routed_tx_tkeep;
    wire        routed_tx_tvalid;
    wire        routed_tx_tlast;
    wire        routed_tx_tready;
    wire [47:0] routed_dst_mac;
    wire [31:0] routed_dst_ip;
    wire [15:0] routed_src_udp_port;
    wire [15:0] routed_dst_udp_port;
    wire [31:0] routed_t510_payload_bytes;
    wire [15:0] routed_stream_type;
    wire [7:0]  routed_endpoint_id;
    wire [5:0]  routed_route_id;
    wire        routed_route_is_time;
    wire [31:0] tx_route_forwarded_count;
    wire [31:0] inactive_tx_route_forwarded_count;
    wire [31:0] wide_tx_route_forwarded_count;
    wire [31:0] wide_spec_tx_route_forwarded_count;
    wire [31:0] tx_route_dropped_count;
    wire [31:0] inactive_tx_route_dropped_count;
    wire [31:0] wide_tx_route_dropped_count;
    wire [31:0] wide_spec_tx_route_dropped_count;
    wire [31:0] tx_route_miss_count;
    wire [31:0] inactive_tx_route_miss_count;
    wire [31:0] wide_tx_route_miss_count;
    wire [31:0] wide_spec_tx_route_miss_count;
    wire [31:0] tx_route_error_count;
    wire [31:0] inactive_tx_route_error_count;
    wire [31:0] wide_tx_route_error_count;
    wire [31:0] wide_spec_tx_route_error_count;
    wire [7:0]  tx_selected_endpoint_id;
    wire [7:0]  inactive_tx_selected_endpoint_id;
    wire [7:0]  wide_tx_selected_endpoint_id;
    wire [7:0]  wide_spec_tx_selected_endpoint_id;
    wire [5:0]  tx_selected_route_id;
    wire [5:0]  inactive_tx_selected_route_id;
    wire [5:0]  wide_tx_selected_route_id;
    wire [5:0]  wide_spec_tx_selected_route_id;
    wire        tx_selected_route_is_time;
    wire        inactive_tx_selected_route_is_time;
    wire        wide_tx_selected_route_is_time;
    wire        wide_spec_tx_selected_route_is_time;
    wire [TX_SPEC_ROUTES*32-1:0] tx_spec_route_hit_counts;
    wire [TX_SPEC_ROUTES*32-1:0] inactive_tx_spec_route_hit_counts;
    wire [TX_SPEC_ROUTES*32-1:0] wide_spec_tx_route_hit_counts;
    wire [255:0] tx_time_route_hit_counts;
    wire [255:0] inactive_tx_time_route_hit_counts;
    wire [255:0] wide_tx_time_route_hit_counts;
    wire [31:0] tx_frame_built_count;
    wire [31:0] inactive_tx_frame_built_count;
    wire [31:0] wide_tx_frame_built_count;
    wire [31:0] wide_spec_tx_frame_built_count;
    wire [31:0] tx_frame_byte_count;
    wire [31:0] inactive_tx_frame_byte_count;
    wire [31:0] wide_tx_frame_byte_count;
    wire [31:0] wide_spec_tx_frame_byte_count;
    wire [31:0] tx_preflight_status_flags;
    wire        tx_dry_run_active;
    wire        tx_qsfp_link_up;
    wire        tx_qsfp_module_present;
    wire        tx_cmac_tx_ready;
    wire        tx_cmac_live_ready;
    wire        tx_qsfp_test_enable;
    wire [31:0] tx_count_packet_status;
    wire [31:0] tx_count_byte_status;
    wire [31:0] tx_cmac_test_packet_count;
    wire [31:0] tx_cmac_test_byte_count;
    wire [511:0] heartbeat_cmac_tdata;
    wire [63:0]  heartbeat_cmac_tkeep;
    wire         heartbeat_cmac_tvalid;
    wire         heartbeat_cmac_tlast;
    wire         heartbeat_cmac_tready;
    wire [511:0] time_live_cmac_tdata;
    wire [63:0]  time_live_cmac_tkeep;
    wire         time_live_cmac_tvalid;
    wire         time_live_cmac_tlast;
    wire         time_live_cmac_tready;
    wire [511:0] time_live_cmac_mux_tdata;
    wire [63:0]  time_live_cmac_mux_tkeep;
    wire         time_live_cmac_mux_tvalid;
    wire         time_live_cmac_mux_tlast;
    wire         time_live_cmac_mux_tready;
    wire [511:0] cmac_mux_axis_tdata;
    wire [63:0]  cmac_mux_axis_tkeep;
    wire         cmac_mux_axis_tvalid;
    wire         cmac_mux_axis_tlast;
    wire         cmac_mux_axis_tready;
    wire [511:0] time_live_ddr_tdata;
    wire [63:0]  time_live_ddr_tkeep;
    wire         time_live_ddr_tvalid;
    wire         time_live_ddr_tlast;
    wire         time_live_ddr_tready;
    wire [31:0] time_ddr_ring_status;
    wire [31:0] time_ddr_ring_occupancy;
    wire [31:0] time_ddr_ring_write_count;
    wire [31:0] time_ddr_ring_read_count;
    wire [31:0] time_ddr_ring_drop_count;
    wire [31:0] time_ddr_ring_error_count;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_status_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_status_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_occupancy_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_occupancy_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_write_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_write_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_read_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_read_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_drop_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_drop_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_error_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] time_ddr_ring_error_count_ctrl;
    wire [511:0] inactive_time_live_cmac_tdata;
    wire [63:0]  inactive_time_live_cmac_tkeep;
    wire         inactive_time_live_cmac_tvalid;
    wire         inactive_time_live_cmac_tlast;
    wire         inactive_time_live_cmac_tready;
    wire [511:0] wide_time_live_cmac_tdata;
    wire [63:0]  wide_time_live_cmac_tkeep;
    wire         wide_time_live_cmac_tvalid;
    wire         wide_time_live_cmac_tlast;
    wire         wide_time_live_cmac_tready;
    wire [511:0] wide_spec_live_cmac_tdata;
    wire [63:0]  wide_spec_live_cmac_tkeep;
    wire         wide_spec_live_cmac_tvalid;
    wire         wide_spec_live_cmac_tlast;
    wire         wide_spec_live_cmac_tready;
    wire         time_live_bridge_s_tready;
    wire         inactive_time_live_bridge_s_tready;
    wire         wide_time_live_bridge_s_tready;
    wire [31:0] time_live_bridge_fifo_level;
    wire [31:0] inactive_time_live_bridge_fifo_level;
    wire [31:0] wide_time_live_bridge_fifo_level;
    wire [31:0] time_live_bridge_input_frames;
    wire [31:0] inactive_time_live_bridge_input_frames;
    wire [31:0] wide_time_live_bridge_input_frames;
    wire [31:0] time_live_bridge_output_frames;
    wire [31:0] inactive_time_live_bridge_output_frames;
    wire [31:0] wide_time_live_bridge_output_frames;
    wire [31:0] time_live_bridge_backpressure_cycles;
    wire [31:0] inactive_time_live_bridge_backpressure_cycles;
    wire [31:0] wide_time_live_bridge_backpressure_cycles;
    wire         time_live_bridge_fifo_full;
    wire         inactive_time_live_bridge_fifo_full;
    wire         wide_time_live_bridge_fifo_full;
    wire         time_live_bridge_fifo_empty;
    wire         inactive_time_live_bridge_fifo_empty;
    wire         wide_time_live_bridge_fifo_empty;
    wire [31:0] tx_cmac_source_mux_status;
    wire [31:0] tx_cmac_source_status;
    wire        time_live_requested_data;
    logic       time_live_requested_cmac;
    wire        time_live_requested_cmac_comb;
    wire        spec_live_requested_data;
    logic       spec_live_requested_cmac;
    wire        spec_live_requested_cmac_comb;
    wire        inactive_bridge_requested_data;
    logic       inactive_bridge_requested_cmac;
    wire        inactive_bridge_requested_cmac_comb;
    wire        time_live_full_rate_data;
    (* ASYNC_REG = "TRUE" *) logic time_live_full_rate_cmac_meta;
    logic       time_live_full_rate_cmac;
    wire        frame_tx_tready;
    wire [63:0] frame_tx_tdata;
    wire [7:0]  frame_tx_tkeep;
    wire        frame_tx_tvalid;
    wire        frame_tx_tlast;
    wire [47:0] tx_qsfp_test_dst_mac;
    wire [31:0] tx_qsfp_test_dst_ip;
    wire [15:0] tx_qsfp_test_src_port;
    wire [15:0] tx_qsfp_test_dst_port;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_link_status_flags_data_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_link_status_flags_data;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_link_status_flags_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_link_status_flags_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_control_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_control_cmac;
    (* ASYNC_REG = "TRUE" *) logic [2:0] science_output_mode_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [2:0] science_output_mode_cmac;
    // Only the crossing is delayed. Keep the exact first-sample release on
    // the ADC side. The input FIFO holds data until the PFB is configured.
    // A low pulse at the CMAC synchronizer would reset the realtime XFFT.
    (* DONT_TOUCH = "TRUE" *) logic spec_enable_adc_reg;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) spec_enable_adc_reg <= 1'b0;
        else spec_enable_adc_reg <= spec_enable;
    end
    (* ASYNC_REG = "TRUE" *) logic spec_enable_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic spec_enable_cmac;
    (* ASYNC_REG = "TRUE" *) logic pfb_enable_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic pfb_enable_cmac;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_taps_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_taps_cmac;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_fft_shift_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] pfb_fft_shift_cmac;
    (* ASYNC_REG = "TRUE" *) logic [3:0]  pfb_coeff_requested_taps_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [3:0]  pfb_coeff_requested_taps_cmac;
    (* ASYNC_REG = "TRUE" *) logic [14:0] pfb_coeff_index_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [14:0] pfb_coeff_index_cmac;
    (* ASYNC_REG = "TRUE" *) logic signed [17:0] pfb_coeff_data_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic signed [17:0] pfb_coeff_data_cmac;
    (* ASYNC_REG = "TRUE" *) logic [31:0] pfb_coeff_id_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] pfb_coeff_id_cmac;
    (* ASYNC_REG = "TRUE" *) logic [47:0] src_mac_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [47:0] src_mac_cmac;
    (* ASYNC_REG = "TRUE" *) logic [31:0] src_ip_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] src_ip_cmac;
    (* ASYNC_REG = "TRUE" *) logic [47:0] tx_qsfp_test_dst_mac_meta;
    (* ASYNC_REG = "TRUE" *) logic [47:0] tx_qsfp_test_dst_mac_cmac;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_qsfp_test_dst_ip_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_qsfp_test_dst_ip_cmac;
    (* ASYNC_REG = "TRUE" *) logic [15:0] tx_qsfp_test_src_port_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] tx_qsfp_test_src_port_cmac;
    (* ASYNC_REG = "TRUE" *) logic [15:0] tx_qsfp_test_dst_port_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] tx_qsfp_test_dst_port_cmac;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_qsfp_test_interval_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_qsfp_test_interval_cmac;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_link_status_flags_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_link_status_flags_cmac;
    (* ASYNC_REG = "TRUE" *) logic [63:0] rfdc_sample_count_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0] rfdc_sample_count_cmac;
    (* ASYNC_REG = "TRUE" *) logic [15:0] ctrl_board_id_cmac_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0] ctrl_board_id_cmac;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_cmac_test_packet_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_cmac_test_packet_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_cmac_test_byte_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0] tx_cmac_test_byte_count_ctrl;

    wire [31:0] spec_packet_count;
    wire [31:0] inactive_spec_packet_count;
    wire [31:0] wide_spec_packet_count;
    wire [31:0] spec_udp_byte_count;
    wire [31:0] inactive_spec_udp_byte_count;
    wire [31:0] wide_spec_udp_byte_count;
    wire [31:0] spec_duplicator_dropped_count;
    wire [31:0] spec_decimator_selected_count;
    wire [31:0] spec_decimator_discarded_count;
    wire [31:0] spec_decimator_dropped_count;
    wire [31:0] spec_seq_no;
    wire [31:0] inactive_spec_seq_no;
    wire [31:0] wide_spec_seq_no;
    wire [63:0] spec_frame_id;
    wire [63:0] inactive_spec_frame_id;
    wire [63:0] wide_spec_sample0;
    wire [63:0] wide_spec_frame_id;
    wire [31:0] spec_chan0;
    wire [31:0] inactive_spec_chan0;
    wire [31:0] wide_spec_chan0;
    wire [31:0] time_packet_count;
    wire [31:0] inactive_time_packet_count;
    wire [31:0] wide_time_packet_count;
    wire [31:0] time_dropped_count;
    wire [31:0] time_duplicator_dropped_count;
    wire [31:0] inactive_time_dropped_count;
    wire [31:0] wide_time_dropped_count;
    wire [31:0] time_udp_byte_count;
    wire [31:0] inactive_time_udp_byte_count;
    wire [31:0] wide_time_udp_byte_count;
    wire [31:0] time_seq_no;
    wire [31:0] inactive_time_seq_no;
    wire [31:0] wide_time_seq_no;
    wire [63:0] time_sample0;
    wire [63:0] inactive_time_sample0;
    wire [63:0] wide_time_sample0;
    wire [63:0] time_frame_id;
    wire [63:0] inactive_time_frame_id;
    wire [63:0] wide_time_frame_id;
    wire [63:0] spec_input_sample0;
    wire [63:0] time_input_sample0;

    (* ASYNC_REG = "TRUE" *) logic [3:0]   fsm_state_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [3:0]   fsm_state_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  status_bits_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  status_bits_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  scheduled_sync_status_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  scheduled_sync_status_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  scheduled_sync_error_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  scheduled_sync_error_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  scheduled_sync_active_generation_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  scheduled_sync_active_generation_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  scheduled_sync_actual_commit_pps_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  scheduled_sync_actual_commit_pps_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  scheduled_sync_actual_epoch_raw_sample0_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  scheduled_sync_actual_epoch_raw_sample0_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  scheduled_sync_actual_first_time_sample0_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  scheduled_sync_actual_first_time_sample0_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  scheduled_sync_actual_first_spec_sample0_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  scheduled_sync_actual_first_spec_sample0_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  monitor_sample_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  monitor_sample_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [255:0] clip_counts_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [255:0] clip_counts_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [255:0] mean_mags_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [255:0] mean_mags_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  spec_packet_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  spec_packet_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  spec_udp_byte_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  spec_udp_byte_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  spec_dropped_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  spec_dropped_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  time_packet_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  time_packet_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  time_udp_byte_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  time_udp_byte_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  time_dropped_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  time_dropped_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  spec_seq_no_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  spec_seq_no_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  time_seq_no_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  time_seq_no_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  time_sample0_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  time_sample0_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  time_frame_id_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  time_frame_id_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  spec_frame_id_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  spec_frame_id_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  spec_chan0_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  spec_chan0_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_status_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_status_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_frame_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_frame_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_overflow_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_overflow_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_data_halt_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_data_halt_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_event_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_event_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_tile_overflow_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_tile_overflow_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_tlast_unexpected_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_tlast_unexpected_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_tlast_missing_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_tlast_missing_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_fft_overflow_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_fft_overflow_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_data_out_halt_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_data_out_halt_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_status_halt_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_xfft_status_halt_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_capture_backpressure_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_capture_backpressure_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_frame_sample0_overflow_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_frame_sample0_overflow_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_input_fifo_level_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_input_fifo_level_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_peak_chan_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_peak_chan_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_peak_power_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_peak_power_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_coeff_status_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_coeff_status_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_coeff_loaded_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_coeff_loaded_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_coeff_active_id_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_coeff_active_id_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_coeff_active_checksum_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_coeff_active_checksum_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_coeff_error_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  pfb_coeff_error_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  rfdc_status_flags_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  rfdc_status_flags_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  rfdc_sample_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [63:0]  rfdc_sample_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  rfdc_dropped_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  rfdc_dropped_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  science_dropped_beat_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  science_dropped_beat_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [15:0]  rfdc_current_valid_mask_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0]  rfdc_current_valid_mask_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [15:0]  rfdc_seen_valid_mask_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [15:0]  rfdc_seen_valid_mask_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_preflight_status_flags_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_preflight_status_flags_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_frame_built_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_frame_built_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_route_dropped_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_route_dropped_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_frame_byte_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_frame_byte_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_route_miss_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_route_miss_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_route_error_count_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_route_error_count_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_cmac_source_status_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  tx_cmac_source_status_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [7:0]   tx_selected_endpoint_id_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [7:0]   tx_selected_endpoint_id_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [5:0]   tx_selected_route_id_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [5:0]   tx_selected_route_id_ctrl;
    (* ASYNC_REG = "TRUE" *) logic         tx_selected_route_is_time_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic         tx_selected_route_is_time_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [TX_SPEC_ROUTES*32-1:0] tx_spec_route_hit_counts_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [TX_SPEC_ROUTES*32-1:0] tx_spec_route_hit_counts_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [255:0] tx_time_route_hit_counts_ctrl_meta;
    (* ASYNC_REG = "TRUE" *) logic [255:0] tx_time_route_hit_counts_ctrl;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  dac_phase_epoch_data_meta;
    (* ASYNC_REG = "TRUE" *) logic [31:0]  dac_phase_epoch_data;
    wire [15:0] udp_epoch_mode;
    wire [15:0] udp_packet_flags;

    assign spec_enable     = streaming && ((mode == MODE_SPEC) || (mode == MODE_DUAL));
    assign time_enable     = streaming && ((mode == MODE_TIME) || (mode == MODE_DUAL));
    assign snapshot_enable = streaming && (mode == MODE_SNAPSHOT);
    assign monitor_enable  = armed;
    assign pps_seen        = pps_seen_latched;
    // Packet v3 uses epoch_mode=2 to state explicitly that word 2 carries
    // the scheduled observation epoch in TAI seconds.
    assign udp_epoch_mode  = scheduled_sync_selected ? 16'd2 :
        ((sync_mode == 2'd0) ? 16'd0 : 16'd1);
    assign tx_qsfp_link_up = tx_link_status_flags_data[0];
    assign tx_qsfp_module_present = tx_link_status_flags_data[12];
    assign tx_cmac_tx_ready = tx_link_status_flags_data[4];
    assign tx_cmac_live_ready =
        tx_link_status_flags_data[0] &&
        tx_link_status_flags_data[2] &&
        tx_link_status_flags_data[3] &&
        tx_link_status_flags_data[4] &&
        !tx_link_status_flags_data[5] &&
        !tx_link_status_flags_data[6] &&
        !tx_link_status_flags_data[1];
    assign tx_dry_run_active =
        tx_control[0] ||
        tx_link_status_flags_data[1] ||
        ((!tx_qsfp_link_up) && !tx_control[4]) ||
        !tx_control[1] ||
        !tx_cmac_tx_ready;
    assign tx_count_packet_status = tx_dry_run_active ? tx_dry_run_packet_count :
                                    ((time_live_requested_data || spec_live_requested_data) ? tx_frame_built_count : tx_cmac_test_packet_count_ctrl);
    assign tx_count_byte_status = tx_dry_run_active ? tx_dry_run_byte_count :
                                  ((time_live_requested_data || spec_live_requested_data) ? tx_frame_byte_count : tx_cmac_test_byte_count_ctrl);
    assign tx_route_forwarded_count = inactive_tx_route_forwarded_count +
                                      (time_live_full_rate_data ? wide_tx_route_forwarded_count : 32'd0) +
                                      (spec_live_requested_data ? wide_spec_tx_route_forwarded_count : 32'd0);
    assign tx_route_dropped_count = inactive_tx_route_dropped_count +
                                    (time_live_full_rate_data ? wide_tx_route_dropped_count : 32'd0) +
                                    (spec_live_requested_data ? wide_spec_tx_route_dropped_count : 32'd0);
    assign tx_route_miss_count = inactive_tx_route_miss_count +
                                 (time_live_full_rate_data ? wide_tx_route_miss_count : 32'd0) +
                                 (spec_live_requested_data ? wide_spec_tx_route_miss_count : 32'd0);
    assign tx_route_error_count = inactive_tx_route_error_count +
                                  (time_live_full_rate_data ? wide_tx_route_error_count : 32'd0) +
                                  (spec_live_requested_data ? wide_spec_tx_route_error_count : 32'd0);
    assign tx_selected_endpoint_id =
        spec_live_requested_data ? wide_spec_tx_selected_endpoint_id :
        (!time_live_full_rate_data ? inactive_tx_selected_endpoint_id : wide_tx_selected_endpoint_id);
    assign tx_selected_route_id =
        spec_live_requested_data ? wide_spec_tx_selected_route_id :
        (!time_live_full_rate_data ? inactive_tx_selected_route_id : wide_tx_selected_route_id);
    assign tx_selected_route_is_time =
        spec_live_requested_data ? wide_spec_tx_selected_route_is_time :
        (!time_live_full_rate_data ? inactive_tx_selected_route_is_time : wide_tx_selected_route_is_time);
    assign tx_spec_route_hit_counts = spec_live_requested_data ? wide_spec_tx_route_hit_counts : inactive_tx_spec_route_hit_counts;
    assign tx_time_route_hit_counts = time_live_full_rate_data ? wide_tx_time_route_hit_counts : inactive_tx_time_route_hit_counts;
    assign tx_frame_built_count = inactive_tx_frame_built_count +
                                  (time_live_full_rate_data ? wide_tx_frame_built_count : 32'd0) +
                                  (spec_live_requested_data ? wide_spec_tx_frame_built_count : 32'd0);
    assign tx_frame_byte_count = inactive_tx_frame_byte_count +
                                 (time_live_full_rate_data ? wide_tx_frame_byte_count : 32'd0) +
                                 (spec_live_requested_data ? wide_spec_tx_frame_byte_count : 32'd0);
    assign spec_packet_count = spec_live_requested_data ? wide_spec_packet_count : inactive_spec_packet_count;
    assign spec_udp_byte_count = spec_live_requested_data ? wide_spec_udp_byte_count : inactive_spec_udp_byte_count;
    assign spec_seq_no = spec_live_requested_data ? wide_spec_seq_no : inactive_spec_seq_no;
    assign spec_frame_id = spec_live_requested_data ? wide_spec_frame_id : inactive_spec_frame_id;
    assign spec_chan0 = spec_live_requested_data ? wide_spec_chan0 : inactive_spec_chan0;
    assign time_packet_count = time_live_full_rate_data ? wide_time_packet_count : inactive_time_packet_count;
    assign time_dropped_count = (time_live_full_rate_data ? wide_time_dropped_count : inactive_time_dropped_count) +
                                time_duplicator_dropped_count;
    assign time_udp_byte_count = time_live_full_rate_data ? wide_time_udp_byte_count : inactive_time_udp_byte_count;
    assign time_seq_no = time_live_full_rate_data ? wide_time_seq_no : inactive_time_seq_no;
    assign time_sample0 = time_live_full_rate_data ? wide_time_sample0 : inactive_time_sample0;
    assign time_frame_id = time_live_full_rate_data ? wide_time_frame_id : inactive_time_frame_id;
    assign time_live_bridge_s_tready = time_live_full_rate_data ? wide_time_live_bridge_s_tready : inactive_time_live_bridge_s_tready;
    assign time_live_bridge_fifo_level = time_live_full_rate_data ? wide_time_live_bridge_fifo_level : inactive_time_live_bridge_fifo_level;
    assign time_live_bridge_input_frames = time_live_full_rate_data ? wide_time_live_bridge_input_frames : inactive_time_live_bridge_input_frames;
    assign time_live_bridge_output_frames = time_live_full_rate_data ? wide_time_live_bridge_output_frames : inactive_time_live_bridge_output_frames;
    assign time_live_bridge_backpressure_cycles = time_live_full_rate_data ? wide_time_live_bridge_backpressure_cycles : inactive_time_live_bridge_backpressure_cycles;
    assign time_live_bridge_fifo_full = time_live_full_rate_data ? wide_time_live_bridge_fifo_full : inactive_time_live_bridge_fifo_full;
    assign time_live_bridge_fifo_empty = time_live_full_rate_data ? wide_time_live_bridge_fifo_empty : inactive_time_live_bridge_fifo_empty;
    assign time_live_cmac_tdata = wide_time_live_cmac_tdata;
    assign time_live_cmac_tkeep = wide_time_live_cmac_tkeep;
    assign time_live_cmac_tvalid = time_live_full_rate_cmac ? wide_time_live_cmac_tvalid : 1'b0;
    assign time_live_cmac_tlast = wide_time_live_cmac_tlast;
    assign wide_time_live_cmac_tready = time_live_full_rate_cmac ? time_live_cmac_tready : 1'b0;

    generate
        if (TIME_DDR_RING_COMPILED) begin : g_time_ddr_ring
            time_axis512_ddr_ring #(
                .AXI_ADDR_W(40),
                .AXI_DATA_W(128),
                .AXI_ID_W(6),
                .AXIS_DATA_W(512),
                .AXIS_KEEP_W(64),
                .FRAME_BEATS(131),
                .DEFAULT_SLOTS(64)
            ) u_time_live_ddr_ring (
                .clk(cmac_tx_clk),
                .rst_n(cmac_local_rst_n[2]),
                .clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac ||
                       time_ddr_ring_clear_pulse_cmac),
                .enable(time_ddr_ring_enable_cmac),
                .base_addr(time_ddr_ring_base_cmac[39:0]),
                .ring_slots_cfg(time_ddr_ring_slots_cmac),
                .s_axis_tdata(time_live_cmac_tdata),
                .s_axis_tkeep(time_live_cmac_tkeep),
                .s_axis_tvalid(time_live_cmac_tvalid),
                .s_axis_tlast(time_live_cmac_tlast),
                .s_axis_tready(time_live_cmac_tready),
                .m_axis_tdata(time_live_ddr_tdata),
                .m_axis_tkeep(time_live_ddr_tkeep),
                .m_axis_tvalid(time_live_ddr_tvalid),
                .m_axis_tlast(time_live_ddr_tlast),
                .m_axis_tready(time_live_ddr_tready),
                .m_axi_awid(m_axi_ddr_awid),
                .m_axi_awaddr(m_axi_ddr_awaddr),
                .m_axi_awlen(m_axi_ddr_awlen),
                .m_axi_awsize(m_axi_ddr_awsize),
                .m_axi_awburst(m_axi_ddr_awburst),
                .m_axi_awlock(m_axi_ddr_awlock),
                .m_axi_awcache(m_axi_ddr_awcache),
                .m_axi_awprot(m_axi_ddr_awprot),
                .m_axi_awqos(m_axi_ddr_awqos),
                .m_axi_awvalid(m_axi_ddr_awvalid),
                .m_axi_awready(m_axi_ddr_awready),
                .m_axi_wdata(m_axi_ddr_wdata),
                .m_axi_wstrb(m_axi_ddr_wstrb),
                .m_axi_wlast(m_axi_ddr_wlast),
                .m_axi_wvalid(m_axi_ddr_wvalid),
                .m_axi_wready(m_axi_ddr_wready),
                .m_axi_bid(m_axi_ddr_bid),
                .m_axi_bresp(m_axi_ddr_bresp),
                .m_axi_bvalid(m_axi_ddr_bvalid),
                .m_axi_bready(m_axi_ddr_bready),
                .m_axi_arid(m_axi_ddr_arid),
                .m_axi_araddr(m_axi_ddr_araddr),
                .m_axi_arlen(m_axi_ddr_arlen),
                .m_axi_arsize(m_axi_ddr_arsize),
                .m_axi_arburst(m_axi_ddr_arburst),
                .m_axi_arlock(m_axi_ddr_arlock),
                .m_axi_arcache(m_axi_ddr_arcache),
                .m_axi_arprot(m_axi_ddr_arprot),
                .m_axi_arqos(m_axi_ddr_arqos),
                .m_axi_arvalid(m_axi_ddr_arvalid),
                .m_axi_arready(m_axi_ddr_arready),
                .m_axi_rid(m_axi_ddr_rid),
                .m_axi_rdata(m_axi_ddr_rdata),
                .m_axi_rresp(m_axi_ddr_rresp),
                .m_axi_rlast(m_axi_ddr_rlast),
                .m_axi_rvalid(m_axi_ddr_rvalid),
                .m_axi_rready(m_axi_ddr_rready),
                .occupancy_frames(time_ddr_ring_occupancy),
                .write_frame_count(time_ddr_ring_write_count),
                .read_frame_count(time_ddr_ring_read_count),
                .drop_frame_count(time_ddr_ring_drop_count),
                .error_count(time_ddr_ring_error_count),
                .status(time_ddr_ring_status)
            );
        end else begin : g_time_ddr_bypass
            assign time_live_ddr_tdata = time_live_cmac_tdata;
            assign time_live_ddr_tkeep = time_live_cmac_tkeep;
            assign time_live_ddr_tvalid = time_live_cmac_tvalid;
            assign time_live_ddr_tlast = time_live_cmac_tlast;
            assign time_live_cmac_tready = time_live_ddr_tready;

            assign m_axi_ddr_awid = 6'd0;
            assign m_axi_ddr_awaddr = 40'd0;
            assign m_axi_ddr_awlen = 8'd0;
            assign m_axi_ddr_awsize = 3'd0;
            assign m_axi_ddr_awburst = 2'd1;
            assign m_axi_ddr_awlock = 1'b0;
            assign m_axi_ddr_awcache = 4'd0;
            assign m_axi_ddr_awprot = 3'd0;
            assign m_axi_ddr_awqos = 4'd0;
            assign m_axi_ddr_awvalid = 1'b0;
            assign m_axi_ddr_wdata = 128'd0;
            assign m_axi_ddr_wstrb = 16'd0;
            assign m_axi_ddr_wlast = 1'b0;
            assign m_axi_ddr_wvalid = 1'b0;
            assign m_axi_ddr_bready = 1'b1;
            assign m_axi_ddr_arid = 6'd0;
            assign m_axi_ddr_araddr = 40'd0;
            assign m_axi_ddr_arlen = 8'd0;
            assign m_axi_ddr_arsize = 3'd0;
            assign m_axi_ddr_arburst = 2'd1;
            assign m_axi_ddr_arlock = 1'b0;
            assign m_axi_ddr_arcache = 4'd0;
            assign m_axi_ddr_arprot = 3'd0;
            assign m_axi_ddr_arqos = 4'd0;
            assign m_axi_ddr_arvalid = 1'b0;
            assign m_axi_ddr_rready = 1'b1;

            assign time_ddr_ring_status = 32'd0;
            assign time_ddr_ring_occupancy = 32'd0;
            assign time_ddr_ring_write_count = 32'd0;
            assign time_ddr_ring_read_count = 32'd0;
            assign time_ddr_ring_drop_count = 32'd0;
            assign time_ddr_ring_error_count = 32'd0;
        end
    endgenerate

    axis512_register_slice #(
        .DATA_W(512),
        .KEEP_W(64),
        .DEPTH(2)
    ) u_time_live_cmac_tx_slice (
        .clk(cmac_tx_clk),
        .rst_n(cmac_local_rst_n[3]),
        .clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .s_axis_tdata(time_live_ddr_tdata),
        .s_axis_tkeep(time_live_ddr_tkeep),
        .s_axis_tvalid(time_live_ddr_tvalid),
        .s_axis_tlast(time_live_ddr_tlast),
        .s_axis_tready(time_live_ddr_tready),
        .m_axis_tdata(time_live_cmac_mux_tdata),
        .m_axis_tkeep(time_live_cmac_mux_tkeep),
        .m_axis_tvalid(time_live_cmac_mux_tvalid),
        .m_axis_tlast(time_live_cmac_mux_tlast),
        .m_axis_tready(time_live_cmac_mux_tready)
    );
    assign tx_preflight_status_flags = {
        14'd0,
        tx_link_status_flags_data[17],
        tx_link_status_flags_data[16],
        tx_link_status_flags_data[15],
        tx_link_status_flags_data[14],
        tx_link_status_flags_data[13],
        tx_qsfp_module_present,
        tx_control[1],
        tx_control[0],
        tx_control[2],
        (tx_route_error_count != 32'd0),
        (tx_route_miss_count != 32'd0),
        tx_link_status_flags_data[6],
        tx_link_status_flags_data[5],
        tx_cmac_tx_ready,
        tx_link_status_flags_data[3],
        tx_link_status_flags_data[2],
        tx_dry_run_active,
        tx_qsfp_link_up
    };
    assign tx_qsfp_test_dst_mac = tx_endpoint_mac_vec[2*48 +: 48];
    assign tx_qsfp_test_dst_ip = tx_endpoint_ip_vec[2*32 +: 32];
    assign tx_qsfp_test_src_port = tx_endpoint_src_port_vec[2*16 +: 16];
    assign tx_qsfp_test_dst_port = tx_endpoint_dst_port_vec[2*16 +: 16];
    assign time_live_requested_data =
        tx_control[1] &&
        !tx_control[0] &&
        tx_control[2] &&
        ((science_output_mode == SCIENCE_MODE_TIME_ONLY) || (science_output_mode == SCIENCE_MODE_TIME_SPEC));
    assign spec_live_requested_data =
        tx_control[1] &&
        !tx_control[0] &&
        tx_control[2] &&
        ((science_output_mode == SCIENCE_MODE_SPEC_ONLY) || (science_output_mode == SCIENCE_MODE_TIME_SPEC));
    assign time_live_requested_cmac_comb =
        tx_control_cmac[1] &&
        !tx_control_cmac[0] &&
        tx_control_cmac[2] &&
        ((science_output_mode_cmac == SCIENCE_MODE_TIME_ONLY) || (science_output_mode_cmac == SCIENCE_MODE_TIME_SPEC));
    assign spec_live_requested_cmac_comb =
        tx_control_cmac[1] &&
        !tx_control_cmac[0] &&
        tx_control_cmac[2] &&
        ((science_output_mode_cmac == SCIENCE_MODE_SPEC_ONLY) || (science_output_mode_cmac == SCIENCE_MODE_TIME_SPEC));
    assign time_live_full_rate_data = time_live_requested_data;
    assign inactive_bridge_requested_data = 1'b0;
    assign inactive_bridge_requested_cmac_comb = 1'b0;

    always_ff @(posedge cmac_tx_clk or negedge cmac_local_rst_n[4]) begin
        if (!cmac_local_rst_n[4]) begin
            time_live_requested_cmac <= 1'b0;
            spec_live_requested_cmac <= 1'b0;
            time_live_full_rate_cmac_meta <= 1'b0;
            time_live_full_rate_cmac <= 1'b0;
            inactive_bridge_requested_cmac <= 1'b0;
        end else begin
            time_live_requested_cmac <= time_live_requested_cmac_comb;
            spec_live_requested_cmac <= spec_live_requested_cmac_comb;
            time_live_full_rate_cmac_meta <= time_live_full_rate_data;
            time_live_full_rate_cmac <= time_live_full_rate_cmac_meta;
            inactive_bridge_requested_cmac <= inactive_bridge_requested_cmac_comb;
        end
    end
    assign tx_qsfp_test_enable = 1'b0;
    assign frame_tx_tready = 1'b0;
    assign m_axis_tx_tdata = 64'd0;
    assign m_axis_tx_tkeep = 8'd0;
    assign m_axis_tx_tvalid = 1'b0;
    assign m_axis_tx_tlast = 1'b0;
    assign tx_cmac_source_status = {
        tx_cmac_source_mux_status[15:0],
        wide_time_live_bridge_fifo_empty,
        wide_time_live_bridge_fifo_full,
        inactive_time_live_bridge_fifo_empty,
        inactive_time_live_bridge_fifo_full,
        inactive_bridge_requested_cmac,
        inactive_bridge_requested_data,
        spec_live_requested_cmac,
        spec_live_requested_data,
        time_live_requested_cmac,
        time_live_requested_data,
        (inactive_time_live_cmac_tready || wide_spec_live_cmac_tready),
        time_live_cmac_mux_tvalid,
        heartbeat_cmac_tvalid,
        tx_qsfp_test_enable,
        tx_cmac_source_mux_status[1:0]
    };
    assign udp_packet_flags = {
        10'd0,
        (time_dropped_count != 32'd0),
        quant_clip_any,
        tx_dry_run_active,
        tx_qsfp_link_up,
        (sync_mode != 2'd0),
        (sync_mode == 2'd0) && pps_seen && ref_lock_in
    };
    assign error_flags     = {31'd0, quant_clip_any};
    assign irq             = (fsm_state == 4'd8);
    assign arm_latched     = arm_latched_sync[1];
    assign soft_epoch_pulse = soft_epoch_toggle_sync[2] ^ soft_epoch_toggle_seen;
    assign stop_pulse      = stop_toggle_sync[2] ^ stop_toggle_seen;
    assign soft_reset_pulse = soft_reset_toggle_sync[2] ^ soft_reset_toggle_seen;
    assign scheduled_sync_prepare_pulse = scheduled_sync_prepare_toggle_sync[3] ^ scheduled_sync_prepare_toggle_seen;
    assign scheduled_sync_arm_pulse = scheduled_sync_arm_toggle_sync[3] ^ scheduled_sync_arm_toggle_seen;
    assign scheduled_sync_abort_pulse = scheduled_sync_abort_toggle_sync[3] ^ scheduled_sync_abort_toggle_seen;
    assign scheduled_sync_clear_status_pulse =
        scheduled_sync_clear_status_toggle_sync[3] ^ scheduled_sync_clear_status_toggle_seen;
    assign pfb_clear_pulse = pfb_clear_toggle_sync[2] ^ pfb_clear_toggle_seen;
    assign tx_clear_pulse = tx_clear_toggle_sync[2] ^ tx_clear_toggle_seen;
    assign tx_clear_pulse_cmac = tx_clear_toggle_cmac_sync[2] ^ tx_clear_toggle_cmac_seen;
    assign pfb_coeff_load_start_pulse_cmac =
        pfb_coeff_load_start_toggle_cmac_sync[2] ^ pfb_coeff_load_start_toggle_cmac_seen;
    assign pfb_coeff_commit_pulse_cmac =
        pfb_coeff_commit_toggle_cmac_sync[2] ^ pfb_coeff_commit_toggle_cmac_seen;
    assign pfb_coeff_abort_pulse_cmac =
        pfb_coeff_abort_toggle_cmac_sync[2] ^ pfb_coeff_abort_toggle_cmac_seen;
    assign pfb_coeff_write_pulse_cmac =
        pfb_coeff_write_toggle_cmac_sync[2] ^ pfb_coeff_write_toggle_cmac_seen;
    assign time_ddr_ring_clear_pulse_cmac =
        time_ddr_ring_clear_toggle_cmac_sync[2] ^ time_ddr_ring_clear_toggle_cmac_seen;
    assign packet_stream_reset_pulse_cmac =
        packet_stream_reset_toggle_cmac_sync[2] ^ packet_stream_reset_toggle_cmac_seen;
    assign mode_change_pulse = (mode != mode_prev);
    // One logical flush owns every stateful science/TX stage.  In particular,
    // ABORT must not leave a partial TIME/SPEC frame behind for the next run.
    assign packet_stream_reset_pulse = epoch_reset_pulse || stop_pulse ||
        soft_reset_pulse || scheduled_sync_abort_pulse || tx_clear_pulse ||
        mode_change_pulse;
    assign rfdc_active_port_mask = rfdc_active_mask;
    assign dac_tone_enable = ctrl_dac_tone_enable;
    assign dac_tone_amplitude = ctrl_dac_tone_amplitude;
    assign dac_tone_phase_step = ctrl_dac_tone_phase_step;
    assign dac_enable_mask = ctrl_dac_enable_mask;
    assign dac_tone_amplitude_vec = ctrl_dac_tone_amplitude_vec;
    assign dac_tone_phase_step_vec = ctrl_dac_tone_phase_step_vec;
    assign dac_tone_phase0_vec = ctrl_dac_tone_phase0_vec;
    assign dac_tone_phase_inject_vec = ctrl_dac_tone_phase_inject_vec;
    assign dac_tone_mode_vec = ctrl_dac_tone_mode_vec;
    assign dac_phase_epoch = ctrl_dac_phase_epoch;
    assign spec_input_sample0 = spec_sample0;
    assign time_input_sample0 = time_sample0_sideband;
    assign time_tready = time_live_full_rate_data ? gain_time_input_ready : inactive_time_tready;
    assign pfb_spec_tready = spec_live_requested_data ? wide_pfb_spec_tready : 1'b0;
    assign spec_decimator_selected_count = spec_tvalid && spec_tready ? 32'd1 : 32'd0;
    assign spec_decimator_discarded_count = 32'd0;
    assign spec_decimator_dropped_count = 32'd0;

    always_ff @(posedge ctrl_clk or negedge ctrl_rst_n) begin
        if (!ctrl_rst_n) begin
            ctrl_soft_epoch_toggle <= 1'b0;
            ctrl_stop_toggle       <= 1'b0;
            ctrl_soft_reset_toggle <= 1'b0;
            ctrl_scheduled_sync_prepare_toggle <= 1'b0;
            ctrl_scheduled_sync_arm_toggle <= 1'b0;
            ctrl_scheduled_sync_abort_toggle <= 1'b0;
            ctrl_scheduled_sync_clear_status_toggle <= 1'b0;
            ctrl_pfb_clear_toggle  <= 1'b0;
            ctrl_tx_clear_toggle   <= 1'b0;
            ctrl_time_ddr_ring_clear_toggle <= 1'b0;
            ctrl_pfb_coeff_load_start_toggle <= 1'b0;
            ctrl_pfb_coeff_commit_toggle <= 1'b0;
            ctrl_pfb_coeff_abort_toggle <= 1'b0;
            ctrl_pfb_coeff_write_toggle <= 1'b0;
        end else begin
            if (ctrl_soft_epoch_pulse) begin
                ctrl_soft_epoch_toggle <= ~ctrl_soft_epoch_toggle;
            end
            if (ctrl_stop_pulse) begin
                ctrl_stop_toggle <= ~ctrl_stop_toggle;
            end
            if (ctrl_soft_reset_pulse) begin
                ctrl_soft_reset_toggle <= ~ctrl_soft_reset_toggle;
            end
            if (ctrl_scheduled_sync_prepare_pulse) begin
                ctrl_scheduled_sync_prepare_toggle <= ~ctrl_scheduled_sync_prepare_toggle;
            end
            if (ctrl_scheduled_sync_arm_pulse) begin
                ctrl_scheduled_sync_arm_toggle <= ~ctrl_scheduled_sync_arm_toggle;
            end
            if (ctrl_scheduled_sync_abort_pulse) begin
                ctrl_scheduled_sync_abort_toggle <= ~ctrl_scheduled_sync_abort_toggle;
            end
            if (ctrl_scheduled_sync_clear_status_pulse) begin
                ctrl_scheduled_sync_clear_status_toggle <= ~ctrl_scheduled_sync_clear_status_toggle;
            end
            if (ctrl_pfb_clear_pulse) begin
                ctrl_pfb_clear_toggle <= ~ctrl_pfb_clear_toggle;
            end
            if (ctrl_tx_clear_pulse) begin
                ctrl_tx_clear_toggle <= ~ctrl_tx_clear_toggle;
            end
            if (ctrl_time_ddr_ring_clear_pulse) begin
                ctrl_time_ddr_ring_clear_toggle <= ~ctrl_time_ddr_ring_clear_toggle;
            end
            if (ctrl_pfb_coeff_load_start_pulse) begin
                ctrl_pfb_coeff_load_start_toggle <= ~ctrl_pfb_coeff_load_start_toggle;
            end
            if (ctrl_pfb_coeff_commit_pulse) begin
                ctrl_pfb_coeff_commit_toggle <= ~ctrl_pfb_coeff_commit_toggle;
            end
            if (ctrl_pfb_coeff_abort_pulse) begin
                ctrl_pfb_coeff_abort_toggle <= ~ctrl_pfb_coeff_abort_toggle;
            end
            if (ctrl_pfb_coeff_write_pulse) begin
                ctrl_pfb_coeff_write_toggle <= ~ctrl_pfb_coeff_write_toggle;
            end
        end
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            board_id_meta          <= 16'd0;
            board_id               <= 16'd0;
            mode_meta              <= MODE_SPEC;
            mode                   <= MODE_SPEC;
            sample_rate_hz_meta    <= 32'd0;
            sample_rate_hz         <= 32'd0;
            quant_mode_meta        <= 16'd0;
            quant_mode             <= 16'd0;
            scale_mode_meta        <= 16'd0;
            scale_mode             <= 16'd0;
            scale_id_meta          <= 32'd0;
            scale_id               <= 32'd0;
            time_payload_nsamp_meta <= 16'd0;
            time_payload_nsamp     <= 16'd0;
            spec_time_count_meta   <= 16'd0;
            spec_time_count        <= 16'd0;
            spec_chan_count_meta   <= 16'd0;
            spec_chan_count        <= 16'd0;
            pfb_enable_sync        <= 2'b00;
            pfb_taps_meta          <= 16'd8;
            pfb_taps               <= 16'd8;
            pfb_fft_shift_meta     <= FFT_ONLY_DEFAULT_SHIFT;
            pfb_fft_shift          <= FFT_ONLY_DEFAULT_SHIFT;
            pfb_chan0_meta         <= 32'd0;
            pfb_chan0              <= 32'd0;
            pfb_chan_count_meta    <= 16'd256;
            pfb_chan_count         <= 16'd256;
            pfb_time_count_meta    <= 16'd1;
            pfb_time_count         <= 16'd1;
            science_sample_rate_mode_meta <= 2'd1;
            science_sample_rate_mode <= 2'd1;
            science_output_mode_meta <= 3'd0;
            science_output_mode <= 3'd0;
            time_live_interval_beats_meta <= 32'd7680;
            time_live_interval_beats <= 32'd7680;
            time_multiflow_enable_meta <= 1'b0;
            time_multiflow_enable <= 1'b0;
            time_multiflow_base_endpoint_meta <= 3'd0;
            time_multiflow_base_endpoint <= 3'd0;
            time_multiflow_count_meta <= 4'd1;
            time_multiflow_count <= 4'd1;
            chan_split_meta        <= 32'd0;
            chan_split             <= 32'd0;
            src_ip_meta            <= 32'd0;
            src_ip                 <= 32'd0;
            src_mac_meta           <= 48'd0;
            src_mac                <= 48'd0;
            tx_control_meta        <= 32'h0000_000d;
            tx_control             <= 32'h0000_000d;
            tx_endpoint_enable_meta <= {TX_ENDPOINTS{1'b1}};
            tx_endpoint_enable     <= {TX_ENDPOINTS{1'b1}};
            tx_endpoint_ip_vec_meta <= {TX_ENDPOINTS{32'h0a00_0110}};
            tx_endpoint_ip_vec     <= {TX_ENDPOINTS{32'h0a00_0110}};
            tx_endpoint_mac_vec_meta <= {TX_ENDPOINTS{48'h08c0_ebd5_95b2}};
            tx_endpoint_mac_vec    <= {TX_ENDPOINTS{48'h08c0_ebd5_95b2}};
            tx_endpoint_src_port_vec_meta <= {TX_ENDPOINTS{16'd4000}};
            tx_endpoint_src_port_vec <= {TX_ENDPOINTS{16'd4000}};
            tx_endpoint_dst_port_vec_meta <= {TX_ENDPOINTS{16'd4300}};
            tx_endpoint_dst_port_vec <= {TX_ENDPOINTS{16'd4300}};
            for (tx_reset_idx = 0; tx_reset_idx < TX_ENDPOINTS; tx_reset_idx = tx_reset_idx + 1) begin
                tx_endpoint_enable_meta[tx_reset_idx] <= 1'b1;
                tx_endpoint_enable[tx_reset_idx] <= 1'b1;
                tx_endpoint_ip_vec_meta[tx_reset_idx*32 +: 32] <= 32'h0a00_0110;
                tx_endpoint_ip_vec[tx_reset_idx*32 +: 32] <= 32'h0a00_0110;
                tx_endpoint_mac_vec_meta[tx_reset_idx*48 +: 48] <= 48'h08c0_ebd5_95b2;
                tx_endpoint_mac_vec[tx_reset_idx*48 +: 48] <= 48'h08c0_ebd5_95b2;
                tx_endpoint_src_port_vec_meta[tx_reset_idx*16 +: 16] <= 16'd4000 + tx_reset_idx;
                tx_endpoint_src_port_vec[tx_reset_idx*16 +: 16] <= 16'd4000 + tx_reset_idx;
                tx_endpoint_dst_port_vec_meta[tx_reset_idx*16 +: 16] <= 16'd4300 + tx_reset_idx;
                tx_endpoint_dst_port_vec[tx_reset_idx*16 +: 16] <= 16'd4300 + tx_reset_idx;
            end
            tx_spec_route_enable_meta <= {TX_SPEC_ROUTES{1'b0}};
            tx_spec_route_enable   <= {TX_SPEC_ROUTES{1'b0}};
            tx_spec_route_chan0_vec_meta <= {TX_SPEC_ROUTES{32'd0}};
            tx_spec_route_chan0_vec <= {TX_SPEC_ROUTES{32'd0}};
            tx_spec_route_chan_count_vec_meta <= {TX_SPEC_ROUTES{16'd0}};
            tx_spec_route_chan_count_vec <= {TX_SPEC_ROUTES{16'd0}};
            tx_spec_route_endpoint_vec_meta <= {TX_SPEC_ROUTES{8'd8}};
            tx_spec_route_endpoint_vec <= {TX_SPEC_ROUTES{8'd8}};
            for (tx_reset_idx = 0; tx_reset_idx < TX_SPEC_ROUTES; tx_reset_idx = tx_reset_idx + 1) begin
                tx_spec_route_enable_meta[tx_reset_idx] <= (tx_reset_idx < 16);
                tx_spec_route_enable[tx_reset_idx] <= (tx_reset_idx < 16);
                tx_spec_route_chan0_vec_meta[tx_reset_idx*32 +: 32] <= (tx_reset_idx < 16) ? (tx_reset_idx * 32'd256) : 32'd0;
                tx_spec_route_chan0_vec[tx_reset_idx*32 +: 32] <= (tx_reset_idx < 16) ? (tx_reset_idx * 32'd256) : 32'd0;
                tx_spec_route_chan_count_vec_meta[tx_reset_idx*16 +: 16] <= (tx_reset_idx < 16) ? 16'd256 : 16'd0;
                tx_spec_route_chan_count_vec[tx_reset_idx*16 +: 16] <= (tx_reset_idx < 16) ? 16'd256 : 16'd0;
                tx_spec_route_endpoint_vec_meta[tx_reset_idx*8 +: 8] <= 8'd8 + tx_reset_idx[7:0];
                tx_spec_route_endpoint_vec[tx_reset_idx*8 +: 8] <= 8'd8 + tx_reset_idx[7:0];
            end
            tx_time_route_enable_meta <= 8'h01;
            tx_time_route_enable   <= 8'h01;
            tx_time_route_input_mask_vec_meta <= 128'd0;
            tx_time_route_input_mask_vec <= 128'd0;
            tx_time_route_endpoint_vec_meta <= {TX_TIME_ROUTES{8'd0}};
            tx_time_route_endpoint_vec <= {TX_TIME_ROUTES{8'd0}};
            rfdc_active_mask_meta  <= 16'hffff;
            rfdc_active_mask       <= 16'hffff;
            sync_mode_meta         <= 2'd0;
            sync_mode              <= 2'd0;
            unix_seconds_meta      <= 64'd0;
            unix_seconds           <= 64'd0;
            scheduled_sync_generation_meta <= 64'd0;
            scheduled_sync_generation <= 64'd0;
            scheduled_sync_target_pps_count_meta <= 64'd0;
            scheduled_sync_target_pps_count <= 64'd0;
            scheduled_sync_epoch_tai_seconds_meta <= 64'd0;
            scheduled_sync_epoch_tai_seconds <= 64'd0;
            scheduled_sync_first_sample0_meta <= 64'd32788;
            scheduled_sync_first_sample0 <= 64'd32788;
            scheduled_sync_observation_tag_meta <= 64'd0;
            scheduled_sync_observation_tag <= 64'd0;
            scheduled_sync_signal_chain_tag_meta <= 32'd0;
            scheduled_sync_signal_chain_tag <= 32'd0;
            scheduled_sync_schedule_tag_meta <= 32'd0;
            scheduled_sync_schedule_tag <= 32'd0;
            mts_result_id_meta <= 32'd0;
            mts_result_id <= 32'd0;
            arm_latched_sync       <= 2'b00;
            soft_epoch_toggle_sync <= 3'b000;
            stop_toggle_sync       <= 3'b000;
            soft_reset_toggle_sync <= 3'b000;
            scheduled_sync_prepare_toggle_sync <= 4'b0000;
            scheduled_sync_arm_toggle_sync <= 4'b0000;
            scheduled_sync_abort_toggle_sync <= 4'b0000;
            scheduled_sync_clear_status_toggle_sync <= 4'b0000;
            pfb_clear_toggle_sync  <= 3'b000;
            tx_clear_toggle_sync   <= 3'b000;
            soft_epoch_toggle_seen <= 1'b0;
            stop_toggle_seen       <= 1'b0;
            soft_reset_toggle_seen <= 1'b0;
            scheduled_sync_prepare_toggle_seen <= 1'b0;
            scheduled_sync_arm_toggle_seen <= 1'b0;
            scheduled_sync_abort_toggle_seen <= 1'b0;
            scheduled_sync_clear_status_toggle_seen <= 1'b0;
            pfb_clear_toggle_seen  <= 1'b0;
            tx_clear_toggle_seen   <= 1'b0;
            packet_stream_reset_toggle_cmac_src <= 1'b0;
            mode_prev              <= MODE_SPEC;
            mode_switch_reset_count <= 32'd0;
            pps_sync               <= 2'b00;
            pps_count_d            <= 1'b0;
            pps_seen_latched       <= 1'b0;
            pps_count              <= 64'd0;
            dac_phase_epoch_data_meta <= 32'd0;
            dac_phase_epoch_data      <= 32'd0;
            tx_link_status_flags_data_meta <= 32'd0;
            tx_link_status_flags_data      <= 32'd0;
        end else begin
            pps_sync                <= {pps_sync[0], pps_in};
            pps_count_d             <= pps_sync[1];
            if (pps_sync[1] && !pps_count_d) begin
                pps_count <= pps_count + 64'd1;
                pps_seen_latched <= 1'b1;
            end
            tx_link_status_flags_data_meta <= tx_link_status_flags;
            tx_link_status_flags_data      <= tx_link_status_flags_data_meta;
            board_id_meta           <= ctrl_board_id;
            board_id                <= board_id_meta;
            mode_meta               <= ctrl_mode;
            mode                    <= mode_meta;
            mode_prev               <= mode;
            if (mode != mode_prev) begin
                mode_switch_reset_count <= mode_switch_reset_count + 32'd1;
            end
            sample_rate_hz_meta     <= ctrl_sample_rate_hz;
            sample_rate_hz          <= sample_rate_hz_meta;
            quant_mode_meta         <= ctrl_quant_mode;
            quant_mode              <= quant_mode_meta;
            scale_mode_meta         <= ctrl_scale_mode;
            scale_mode              <= scale_mode_meta;
            scale_id_meta           <= ctrl_scale_id;
            scale_id                <= scale_id_meta;
            time_payload_nsamp_meta <= ctrl_time_payload_nsamp;
            time_payload_nsamp      <= time_payload_nsamp_meta;
            spec_time_count_meta    <= ctrl_spec_time_count;
            spec_time_count         <= spec_time_count_meta;
            spec_chan_count_meta    <= ctrl_spec_chan_count;
            spec_chan_count         <= spec_chan_count_meta;
            pfb_enable_sync         <= {pfb_enable_sync[0], ctrl_pfb_enable};
            pfb_taps_meta           <= ctrl_pfb_taps;
            pfb_taps                <= pfb_taps_meta;
            pfb_fft_shift_meta      <= ctrl_pfb_fft_shift;
            pfb_fft_shift           <= pfb_fft_shift_meta;
            pfb_chan0_meta          <= ctrl_pfb_chan0;
            pfb_chan0               <= pfb_chan0_meta;
            pfb_chan_count_meta     <= ctrl_pfb_chan_count;
            pfb_chan_count          <= pfb_chan_count_meta;
            pfb_time_count_meta     <= ctrl_pfb_time_count;
            pfb_time_count          <= pfb_time_count_meta;
            science_sample_rate_mode_meta <= ctrl_science_sample_rate_mode_cfg;
            science_sample_rate_mode <= science_sample_rate_mode_meta;
            science_output_mode_meta <= ctrl_science_output_mode_cfg;
            science_output_mode <= science_output_mode_meta;
            time_live_interval_beats_meta <= ctrl_time_live_interval_beats;
            time_live_interval_beats <= time_live_interval_beats_meta;
            time_multiflow_enable_meta <= ctrl_time_multiflow_enable;
            time_multiflow_enable <= time_multiflow_enable_meta;
            time_multiflow_base_endpoint_meta <= ctrl_time_multiflow_base_endpoint;
            time_multiflow_base_endpoint <= time_multiflow_base_endpoint_meta;
            time_multiflow_count_meta <= ctrl_time_multiflow_count;
            time_multiflow_count <= time_multiflow_count_meta;
            chan_split_meta         <= ctrl_chan_split;
            chan_split              <= chan_split_meta;
            src_ip_meta             <= ctrl_src_ip;
            src_ip                  <= src_ip_meta;
            src_mac_meta            <= ctrl_src_mac;
            src_mac                 <= src_mac_meta;
            tx_control_meta         <= ctrl_tx_control;
            tx_control              <= tx_control_meta;
            tx_endpoint_enable_meta <= ctrl_tx_endpoint_enable;
            tx_endpoint_enable      <= tx_endpoint_enable_meta;
            tx_endpoint_ip_vec_meta <= ctrl_tx_endpoint_ip_vec;
            tx_endpoint_ip_vec      <= tx_endpoint_ip_vec_meta;
            tx_endpoint_mac_vec_meta <= ctrl_tx_endpoint_mac_vec;
            tx_endpoint_mac_vec     <= tx_endpoint_mac_vec_meta;
            tx_endpoint_src_port_vec_meta <= ctrl_tx_endpoint_src_port_vec;
            tx_endpoint_src_port_vec <= tx_endpoint_src_port_vec_meta;
            tx_endpoint_dst_port_vec_meta <= ctrl_tx_endpoint_dst_port_vec;
            tx_endpoint_dst_port_vec <= tx_endpoint_dst_port_vec_meta;
            tx_spec_route_enable_meta <= ctrl_tx_spec_route_enable;
            tx_spec_route_enable    <= tx_spec_route_enable_meta;
            tx_spec_route_chan0_vec_meta <= ctrl_tx_spec_route_chan0_vec;
            tx_spec_route_chan0_vec <= tx_spec_route_chan0_vec_meta;
            tx_spec_route_chan_count_vec_meta <= ctrl_tx_spec_route_chan_count_vec;
            tx_spec_route_chan_count_vec <= tx_spec_route_chan_count_vec_meta;
            tx_spec_route_endpoint_vec_meta <= ctrl_tx_spec_route_endpoint_vec;
            tx_spec_route_endpoint_vec <= tx_spec_route_endpoint_vec_meta;
            tx_time_route_enable_meta <= ctrl_tx_time_route_enable;
            tx_time_route_enable    <= tx_time_route_enable_meta;
            tx_time_route_input_mask_vec_meta <= ctrl_tx_time_route_input_mask_vec;
            tx_time_route_input_mask_vec <= tx_time_route_input_mask_vec_meta;
            tx_time_route_endpoint_vec_meta <= ctrl_tx_time_route_endpoint_vec;
            tx_time_route_endpoint_vec <= tx_time_route_endpoint_vec_meta;
            rfdc_active_mask_meta   <= ctrl_rfdc_active_mask;
            rfdc_active_mask        <= rfdc_active_mask_meta;
            sync_mode_meta          <= ctrl_sync_mode;
            sync_mode               <= sync_mode_meta;
            unix_seconds_meta       <= ctrl_unix_seconds;
            unix_seconds            <= unix_seconds_meta;
            scheduled_sync_generation_meta <= ctrl_scheduled_sync_generation;
            scheduled_sync_generation <= scheduled_sync_generation_meta;
            scheduled_sync_target_pps_count_meta <= ctrl_scheduled_sync_target_pps_count;
            scheduled_sync_target_pps_count <= scheduled_sync_target_pps_count_meta;
            scheduled_sync_epoch_tai_seconds_meta <= ctrl_scheduled_sync_epoch_tai_seconds;
            scheduled_sync_epoch_tai_seconds <= scheduled_sync_epoch_tai_seconds_meta;
            scheduled_sync_first_sample0_meta <= ctrl_scheduled_sync_first_sample0;
            scheduled_sync_first_sample0 <= scheduled_sync_first_sample0_meta;
            scheduled_sync_observation_tag_meta <= ctrl_scheduled_sync_observation_tag;
            scheduled_sync_observation_tag <= scheduled_sync_observation_tag_meta;
            scheduled_sync_signal_chain_tag_meta <= ctrl_scheduled_sync_signal_chain_tag;
            scheduled_sync_signal_chain_tag <= scheduled_sync_signal_chain_tag_meta;
            scheduled_sync_schedule_tag_meta <= ctrl_scheduled_sync_schedule_tag;
            scheduled_sync_schedule_tag <= scheduled_sync_schedule_tag_meta;
            mts_result_id_meta <= ctrl_mts_result_id;
            mts_result_id <= mts_result_id_meta;
            arm_latched_sync        <= {arm_latched_sync[0], ctrl_arm_latched};
            soft_epoch_toggle_sync  <= {soft_epoch_toggle_sync[1:0], ctrl_soft_epoch_toggle};
            stop_toggle_sync        <= {stop_toggle_sync[1:0], ctrl_stop_toggle};
            soft_reset_toggle_sync  <= {soft_reset_toggle_sync[1:0], ctrl_soft_reset_toggle};
            scheduled_sync_prepare_toggle_sync <=
                {scheduled_sync_prepare_toggle_sync[2:0], ctrl_scheduled_sync_prepare_toggle};
            scheduled_sync_arm_toggle_sync <=
                {scheduled_sync_arm_toggle_sync[2:0], ctrl_scheduled_sync_arm_toggle};
            scheduled_sync_abort_toggle_sync <=
                {scheduled_sync_abort_toggle_sync[2:0], ctrl_scheduled_sync_abort_toggle};
            scheduled_sync_clear_status_toggle_sync <=
                {scheduled_sync_clear_status_toggle_sync[2:0], ctrl_scheduled_sync_clear_status_toggle};
            pfb_clear_toggle_sync   <= {pfb_clear_toggle_sync[1:0], ctrl_pfb_clear_toggle};
            tx_clear_toggle_sync    <= {tx_clear_toggle_sync[1:0], ctrl_tx_clear_toggle};
            soft_epoch_toggle_seen  <= soft_epoch_toggle_sync[2];
            stop_toggle_seen        <= stop_toggle_sync[2];
            soft_reset_toggle_seen  <= soft_reset_toggle_sync[2];
            scheduled_sync_prepare_toggle_seen <= scheduled_sync_prepare_toggle_sync[3];
            scheduled_sync_arm_toggle_seen <= scheduled_sync_arm_toggle_sync[3];
            scheduled_sync_abort_toggle_seen <= scheduled_sync_abort_toggle_sync[3];
            scheduled_sync_clear_status_toggle_seen <= scheduled_sync_clear_status_toggle_sync[3];
            pfb_clear_toggle_seen   <= pfb_clear_toggle_sync[2];
            tx_clear_toggle_seen    <= tx_clear_toggle_sync[2];
            if (packet_stream_reset_pulse || pfb_clear_pulse) begin
                packet_stream_reset_toggle_cmac_src <= ~packet_stream_reset_toggle_cmac_src;
            end
            dac_phase_epoch_data_meta <= ctrl_dac_phase_epoch;
            dac_phase_epoch_data      <= dac_phase_epoch_data_meta;
        end
    end

    always_ff @(posedge cmac_tx_clk) begin
        if (!cmac_local_rst_n[5]) begin
            src_mac_cmac_meta <= 48'd0;
            src_mac_cmac <= 48'd0;
            src_ip_cmac_meta <= 32'd0;
            src_ip_cmac <= 32'd0;
            tx_qsfp_test_dst_mac_meta <= 48'd0;
            tx_qsfp_test_dst_mac_cmac <= 48'd0;
            tx_qsfp_test_dst_ip_meta <= 32'd0;
            tx_qsfp_test_dst_ip_cmac <= 32'd0;
            tx_qsfp_test_src_port_meta <= 16'd4000;
            tx_qsfp_test_src_port_cmac <= 16'd4000;
            tx_qsfp_test_dst_port_meta <= 16'd4300;
            tx_qsfp_test_dst_port_cmac <= 16'd4300;
            tx_qsfp_test_interval_meta <= 32'd322_266;
            tx_qsfp_test_interval_cmac <= 32'd322_266;
            time_ddr_ring_enable_meta <= 1'b0;
            time_ddr_ring_enable_cmac <= 1'b0;
            time_ddr_ring_base_meta <= 64'h0000_0008_0000_0000;
            time_ddr_ring_base_cmac <= 64'h0000_0008_0000_0000;
            time_ddr_ring_slots_meta <= 16'd64;
            time_ddr_ring_slots_cmac <= 16'd64;
            tx_link_status_flags_cmac_meta <= 32'd0;
            tx_link_status_flags_cmac <= 32'd0;
            tx_control_cmac_meta <= 32'h0000_000d;
            tx_control_cmac <= 32'h0000_000d;
            science_output_mode_cmac_meta <= 3'd0;
            science_output_mode_cmac <= 3'd0;
            spec_enable_cmac_meta <= 1'b0;
            spec_enable_cmac <= 1'b0;
            pfb_enable_cmac_meta <= 1'b0;
            pfb_enable_cmac <= 1'b0;
            pfb_taps_cmac_meta <= 16'd8;
            pfb_taps_cmac <= 16'd8;
            pfb_fft_shift_cmac_meta <= FFT_ONLY_DEFAULT_SHIFT;
            pfb_fft_shift_cmac <= FFT_ONLY_DEFAULT_SHIFT;
            pfb_coeff_requested_taps_cmac_meta <= 4'd8;
            pfb_coeff_requested_taps_cmac <= 4'd8;
            pfb_coeff_index_cmac_meta <= 15'd0;
            pfb_coeff_index_cmac <= 15'd0;
            pfb_coeff_data_cmac_meta <= 18'sd0;
            pfb_coeff_data_cmac <= 18'sd0;
            pfb_coeff_id_cmac_meta <= 32'h34a8_0001;
            pfb_coeff_id_cmac <= 32'h34a8_0001;
            rfdc_sample_count_cmac_meta <= 64'd0;
            rfdc_sample_count_cmac <= 64'd0;
            ctrl_board_id_cmac_meta <= 16'd0;
            ctrl_board_id_cmac <= 16'd0;
            tx_clear_toggle_cmac_sync <= 3'b000;
            tx_clear_toggle_cmac_seen <= 1'b0;
            pfb_coeff_load_start_toggle_cmac_sync <= 3'b000;
            pfb_coeff_load_start_toggle_cmac_seen <= 1'b0;
            pfb_coeff_commit_toggle_cmac_sync <= 3'b000;
            pfb_coeff_commit_toggle_cmac_seen <= 1'b0;
            pfb_coeff_abort_toggle_cmac_sync <= 3'b000;
            pfb_coeff_abort_toggle_cmac_seen <= 1'b0;
            pfb_coeff_write_toggle_cmac_sync <= 3'b000;
            pfb_coeff_write_toggle_cmac_seen <= 1'b0;
            time_ddr_ring_clear_toggle_cmac_sync <= 3'b000;
            time_ddr_ring_clear_toggle_cmac_seen <= 1'b0;
            packet_stream_reset_toggle_cmac_sync <= 3'b000;
            packet_stream_reset_toggle_cmac_seen <= 1'b0;
        end else begin
            src_mac_cmac_meta <= src_mac;
            src_mac_cmac <= src_mac_cmac_meta;
            src_ip_cmac_meta <= src_ip;
            src_ip_cmac <= src_ip_cmac_meta;
            tx_qsfp_test_dst_mac_meta <= tx_qsfp_test_dst_mac;
            tx_qsfp_test_dst_mac_cmac <= tx_qsfp_test_dst_mac_meta;
            tx_qsfp_test_dst_ip_meta <= tx_qsfp_test_dst_ip;
            tx_qsfp_test_dst_ip_cmac <= tx_qsfp_test_dst_ip_meta;
            tx_qsfp_test_src_port_meta <= tx_qsfp_test_src_port;
            tx_qsfp_test_src_port_cmac <= tx_qsfp_test_src_port_meta;
            tx_qsfp_test_dst_port_meta <= tx_qsfp_test_dst_port;
            tx_qsfp_test_dst_port_cmac <= tx_qsfp_test_dst_port_meta;
            tx_qsfp_test_interval_meta <= ctrl_qsfp_test_interval_cycles;
            tx_qsfp_test_interval_cmac <= tx_qsfp_test_interval_meta;
            time_ddr_ring_enable_meta <= ctrl_time_ddr_ring_enable;
            time_ddr_ring_enable_cmac <= time_ddr_ring_enable_meta;
            time_ddr_ring_base_meta <= ctrl_time_ddr_ring_base_addr;
            time_ddr_ring_base_cmac <= time_ddr_ring_base_meta;
            time_ddr_ring_slots_meta <= ctrl_time_ddr_ring_slots;
            time_ddr_ring_slots_cmac <= time_ddr_ring_slots_meta;
            tx_link_status_flags_cmac_meta <= tx_link_status_flags;
            tx_link_status_flags_cmac <= tx_link_status_flags_cmac_meta;
            tx_control_cmac_meta <= tx_control;
            tx_control_cmac <= tx_control_cmac_meta;
            science_output_mode_cmac_meta <= science_output_mode;
            science_output_mode_cmac <= science_output_mode_cmac_meta;
            spec_enable_cmac_meta <= spec_enable_adc_reg;
            spec_enable_cmac <= spec_enable_cmac_meta;
            pfb_enable_cmac_meta <= pfb_enable_sync[1];
            pfb_enable_cmac <= pfb_enable_cmac_meta;
            pfb_taps_cmac_meta <= pfb_taps;
            pfb_taps_cmac <= pfb_taps_cmac_meta;
            pfb_fft_shift_cmac_meta <= pfb_fft_shift;
            pfb_fft_shift_cmac <= pfb_fft_shift_cmac_meta;
            pfb_coeff_requested_taps_cmac_meta <= ctrl_pfb_coeff_requested_taps;
            pfb_coeff_requested_taps_cmac <= pfb_coeff_requested_taps_cmac_meta;
            pfb_coeff_index_cmac_meta <= ctrl_pfb_coeff_index;
            pfb_coeff_index_cmac <= pfb_coeff_index_cmac_meta;
            pfb_coeff_data_cmac_meta <= ctrl_pfb_coeff_data;
            pfb_coeff_data_cmac <= pfb_coeff_data_cmac_meta;
            pfb_coeff_id_cmac_meta <= ctrl_pfb_coeff_id;
            pfb_coeff_id_cmac <= pfb_coeff_id_cmac_meta;
            rfdc_sample_count_cmac_meta <= rfdc_sample_count;
            rfdc_sample_count_cmac <= rfdc_sample_count_cmac_meta;
            ctrl_board_id_cmac_meta <= ctrl_board_id;
            ctrl_board_id_cmac <= ctrl_board_id_cmac_meta;
            tx_clear_toggle_cmac_sync <= {tx_clear_toggle_cmac_sync[1:0], ctrl_tx_clear_toggle};
            tx_clear_toggle_cmac_seen <= tx_clear_toggle_cmac_sync[2];
            pfb_coeff_load_start_toggle_cmac_sync <= {
                pfb_coeff_load_start_toggle_cmac_sync[1:0],
                ctrl_pfb_coeff_load_start_toggle
            };
            pfb_coeff_load_start_toggle_cmac_seen <= pfb_coeff_load_start_toggle_cmac_sync[2];
            pfb_coeff_commit_toggle_cmac_sync <= {
                pfb_coeff_commit_toggle_cmac_sync[1:0],
                ctrl_pfb_coeff_commit_toggle
            };
            pfb_coeff_commit_toggle_cmac_seen <= pfb_coeff_commit_toggle_cmac_sync[2];
            pfb_coeff_abort_toggle_cmac_sync <= {
                pfb_coeff_abort_toggle_cmac_sync[1:0],
                ctrl_pfb_coeff_abort_toggle
            };
            pfb_coeff_abort_toggle_cmac_seen <= pfb_coeff_abort_toggle_cmac_sync[2];
            pfb_coeff_write_toggle_cmac_sync <= {
                pfb_coeff_write_toggle_cmac_sync[1:0],
                ctrl_pfb_coeff_write_toggle
            };
            pfb_coeff_write_toggle_cmac_seen <= pfb_coeff_write_toggle_cmac_sync[2];
            time_ddr_ring_clear_toggle_cmac_sync <= {
                time_ddr_ring_clear_toggle_cmac_sync[1:0],
                ctrl_time_ddr_ring_clear_toggle
            };
            time_ddr_ring_clear_toggle_cmac_seen <= time_ddr_ring_clear_toggle_cmac_sync[2];
            packet_stream_reset_toggle_cmac_sync <= {
                packet_stream_reset_toggle_cmac_sync[1:0],
                packet_stream_reset_toggle_cmac_src
            };
            packet_stream_reset_toggle_cmac_seen <= packet_stream_reset_toggle_cmac_sync[2];
        end
    end

    always_ff @(posedge ctrl_clk or negedge ctrl_rst_n) begin
        if (!ctrl_rst_n) begin
            fsm_state_ctrl_meta             <= 4'd0;
            fsm_state_ctrl                  <= 4'd0;
            status_bits_ctrl_meta           <= 32'd0;
            status_bits_ctrl                <= 32'd0;
            scheduled_sync_status_ctrl_meta         <= 32'd0;
            scheduled_sync_status_ctrl              <= 32'd0;
            scheduled_sync_error_ctrl_meta          <= 32'd0;
            scheduled_sync_error_ctrl               <= 32'd0;
            scheduled_sync_active_generation_ctrl_meta <= 64'd0;
            scheduled_sync_active_generation_ctrl   <= 64'd0;
            scheduled_sync_actual_commit_pps_count_ctrl_meta <= 64'd0;
            scheduled_sync_actual_commit_pps_count_ctrl <= 64'd0;
            scheduled_sync_actual_epoch_raw_sample0_ctrl_meta <= 64'd0;
            scheduled_sync_actual_epoch_raw_sample0_ctrl <= 64'd0;
            scheduled_sync_actual_first_time_sample0_ctrl_meta <= 64'd0;
            scheduled_sync_actual_first_time_sample0_ctrl <= 64'd0;
            scheduled_sync_actual_first_spec_sample0_ctrl_meta <= 64'd0;
            scheduled_sync_actual_first_spec_sample0_ctrl <= 64'd0;
            pps_seen_ctrl_meta              <= 1'b0;
            pps_seen_ctrl                   <= 1'b0;
            ref_lock_ctrl_meta              <= 1'b0;
            ref_lock_ctrl                   <= 1'b0;
            monitor_sample_count_ctrl_meta  <= 32'd0;
            monitor_sample_count_ctrl       <= 32'd0;
            clip_counts_ctrl_meta           <= 256'd0;
            clip_counts_ctrl                <= 256'd0;
            mean_mags_ctrl_meta             <= 256'd0;
            mean_mags_ctrl                  <= 256'd0;
            spec_packet_count_ctrl_meta     <= 32'd0;
            spec_packet_count_ctrl          <= 32'd0;
            spec_udp_byte_count_ctrl_meta   <= 32'd0;
            spec_udp_byte_count_ctrl        <= 32'd0;
            spec_dropped_count_ctrl_meta    <= 32'd0;
            spec_dropped_count_ctrl         <= 32'd0;
            time_packet_count_ctrl_meta     <= 32'd0;
            time_packet_count_ctrl          <= 32'd0;
            time_udp_byte_count_ctrl_meta   <= 32'd0;
            time_udp_byte_count_ctrl        <= 32'd0;
            time_dropped_count_ctrl_meta    <= 32'd0;
            time_dropped_count_ctrl         <= 32'd0;
            spec_seq_no_ctrl_meta           <= 32'd0;
            spec_seq_no_ctrl                <= 32'd0;
            time_seq_no_ctrl_meta           <= 32'd0;
            time_seq_no_ctrl                <= 32'd0;
            time_sample0_ctrl_meta          <= 64'd0;
            time_sample0_ctrl               <= 64'd0;
            time_frame_id_ctrl_meta         <= 64'd0;
            time_frame_id_ctrl              <= 64'd0;
            spec_frame_id_ctrl_meta         <= 64'd0;
            spec_frame_id_ctrl              <= 64'd0;
            spec_chan0_ctrl_meta            <= 32'd0;
            spec_chan0_ctrl                 <= 32'd0;
            pfb_status_ctrl_meta            <= 32'd0;
            pfb_status_ctrl                 <= 32'd0;
            pfb_frame_count_ctrl_meta       <= 32'd0;
            pfb_frame_count_ctrl            <= 32'd0;
            pfb_overflow_count_ctrl_meta    <= 32'd0;
            pfb_overflow_count_ctrl         <= 32'd0;
            pfb_data_halt_count_ctrl_meta   <= 32'd0;
            pfb_data_halt_count_ctrl        <= 32'd0;
            pfb_xfft_event_count_ctrl_meta  <= 32'd0;
            pfb_xfft_event_count_ctrl       <= 32'd0;
            pfb_tile_overflow_count_ctrl_meta <= 32'd0;
            pfb_tile_overflow_count_ctrl      <= 32'd0;
            pfb_xfft_tlast_unexpected_count_ctrl_meta <= 32'd0;
            pfb_xfft_tlast_unexpected_count_ctrl      <= 32'd0;
            pfb_xfft_tlast_missing_count_ctrl_meta <= 32'd0;
            pfb_xfft_tlast_missing_count_ctrl      <= 32'd0;
            pfb_xfft_fft_overflow_count_ctrl_meta <= 32'd0;
            pfb_xfft_fft_overflow_count_ctrl      <= 32'd0;
            pfb_xfft_data_out_halt_count_ctrl_meta <= 32'd0;
            pfb_xfft_data_out_halt_count_ctrl      <= 32'd0;
            pfb_xfft_status_halt_count_ctrl_meta <= 32'd0;
            pfb_xfft_status_halt_count_ctrl      <= 32'd0;
            pfb_capture_backpressure_count_ctrl_meta <= 32'd0;
            pfb_capture_backpressure_count_ctrl      <= 32'd0;
            pfb_frame_sample0_overflow_count_ctrl_meta <= 32'd0;
            pfb_frame_sample0_overflow_count_ctrl      <= 32'd0;
            pfb_input_fifo_level_ctrl_meta  <= 32'd0;
            pfb_input_fifo_level_ctrl       <= 32'd0;
            pfb_peak_chan_ctrl_meta         <= 32'd0;
            pfb_peak_chan_ctrl              <= 32'd0;
            pfb_peak_power_ctrl_meta        <= 32'd0;
            pfb_peak_power_ctrl             <= 32'd0;
            pfb_coeff_status_ctrl_meta      <= 32'd0;
            pfb_coeff_status_ctrl           <= 32'd0;
            pfb_coeff_loaded_count_ctrl_meta <= 32'd0;
            pfb_coeff_loaded_count_ctrl      <= 32'd0;
            pfb_coeff_active_id_ctrl_meta   <= 32'd0;
            pfb_coeff_active_id_ctrl        <= 32'd0;
            pfb_coeff_active_checksum_ctrl_meta <= 32'd0;
            pfb_coeff_active_checksum_ctrl      <= 32'd0;
            pfb_coeff_error_count_ctrl_meta <= 32'd0;
            pfb_coeff_error_count_ctrl      <= 32'd0;
            rfdc_status_flags_ctrl_meta     <= 32'd0;
            rfdc_status_flags_ctrl          <= 32'd0;
            rfdc_sample_count_ctrl_meta     <= 64'd0;
            rfdc_sample_count_ctrl          <= 64'd0;
            rfdc_dropped_count_ctrl_meta    <= 32'd0;
            rfdc_dropped_count_ctrl         <= 32'd0;
            science_dropped_beat_count_ctrl_meta <= 32'd0;
            science_dropped_beat_count_ctrl      <= 32'd0;
            rfdc_current_valid_mask_ctrl_meta <= 16'd0;
            rfdc_current_valid_mask_ctrl      <= 16'd0;
            rfdc_seen_valid_mask_ctrl_meta    <= 16'd0;
            rfdc_seen_valid_mask_ctrl         <= 16'd0;
            tx_preflight_status_flags_ctrl_meta <= 32'd0;
            tx_preflight_status_flags_ctrl      <= 32'd0;
            tx_frame_built_count_ctrl_meta      <= 32'd0;
            tx_frame_built_count_ctrl           <= 32'd0;
            tx_route_dropped_count_ctrl_meta    <= 32'd0;
            tx_route_dropped_count_ctrl         <= 32'd0;
            tx_frame_byte_count_ctrl_meta       <= 32'd0;
            tx_frame_byte_count_ctrl            <= 32'd0;
            tx_route_miss_count_ctrl_meta       <= 32'd0;
            tx_route_miss_count_ctrl            <= 32'd0;
            tx_route_error_count_ctrl_meta      <= 32'd0;
            tx_route_error_count_ctrl           <= 32'd0;
            tx_cmac_source_status_ctrl_meta     <= 32'd0;
            tx_cmac_source_status_ctrl          <= 32'd0;
            tx_cmac_test_packet_count_ctrl_meta <= 32'd0;
            tx_cmac_test_packet_count_ctrl      <= 32'd0;
            tx_cmac_test_byte_count_ctrl_meta   <= 32'd0;
            tx_cmac_test_byte_count_ctrl        <= 32'd0;
            tx_link_status_flags_ctrl_meta      <= 32'd0;
            tx_link_status_flags_ctrl           <= 32'd0;
            tx_selected_endpoint_id_ctrl_meta   <= 8'd0;
            tx_selected_endpoint_id_ctrl        <= 8'd0;
            tx_selected_route_id_ctrl_meta      <= 6'd0;
            tx_selected_route_id_ctrl           <= 6'd0;
            tx_selected_route_is_time_ctrl_meta <= 1'b0;
            tx_selected_route_is_time_ctrl      <= 1'b0;
            tx_spec_route_hit_counts_ctrl_meta  <= {TX_SPEC_ROUTES*32{1'b0}};
            tx_spec_route_hit_counts_ctrl       <= {TX_SPEC_ROUTES*32{1'b0}};
            tx_time_route_hit_counts_ctrl_meta  <= 256'd0;
            tx_time_route_hit_counts_ctrl       <= 256'd0;
            time_ddr_ring_status_ctrl_meta      <= 32'd0;
            time_ddr_ring_status_ctrl           <= 32'd0;
            time_ddr_ring_occupancy_ctrl_meta   <= 32'd0;
            time_ddr_ring_occupancy_ctrl        <= 32'd0;
            time_ddr_ring_write_count_ctrl_meta <= 32'd0;
            time_ddr_ring_write_count_ctrl      <= 32'd0;
            time_ddr_ring_read_count_ctrl_meta  <= 32'd0;
            time_ddr_ring_read_count_ctrl       <= 32'd0;
            time_ddr_ring_drop_count_ctrl_meta  <= 32'd0;
            time_ddr_ring_drop_count_ctrl       <= 32'd0;
            time_ddr_ring_error_count_ctrl_meta <= 32'd0;
            time_ddr_ring_error_count_ctrl      <= 32'd0;
        end else begin
            fsm_state_ctrl_meta             <= fsm_state;
            fsm_state_ctrl                  <= fsm_state_ctrl_meta;
            status_bits_ctrl_meta           <= {27'd0, waiting_for_epoch, sync_mode, streaming, armed};
            status_bits_ctrl                <= status_bits_ctrl_meta;
            scheduled_sync_status_ctrl_meta         <= scheduled_sync_status;
            scheduled_sync_status_ctrl              <= scheduled_sync_status_ctrl_meta;
            scheduled_sync_error_ctrl_meta          <= scheduled_sync_error;
            scheduled_sync_error_ctrl               <= scheduled_sync_error_ctrl_meta;
            scheduled_sync_active_generation_ctrl_meta <= scheduled_sync_active_generation;
            scheduled_sync_active_generation_ctrl   <= scheduled_sync_active_generation_ctrl_meta;
            scheduled_sync_actual_commit_pps_count_ctrl_meta <= scheduled_sync_actual_commit_pps_count;
            scheduled_sync_actual_commit_pps_count_ctrl <= scheduled_sync_actual_commit_pps_count_ctrl_meta;
            scheduled_sync_actual_epoch_raw_sample0_ctrl_meta <= scheduled_sync_actual_epoch_raw_sample0;
            scheduled_sync_actual_epoch_raw_sample0_ctrl <= scheduled_sync_actual_epoch_raw_sample0_ctrl_meta;
            scheduled_sync_actual_first_time_sample0_ctrl_meta <= scheduled_sync_actual_first_time_sample0;
            scheduled_sync_actual_first_time_sample0_ctrl <= scheduled_sync_actual_first_time_sample0_ctrl_meta;
            scheduled_sync_actual_first_spec_sample0_ctrl_meta <= scheduled_sync_actual_first_spec_sample0;
            scheduled_sync_actual_first_spec_sample0_ctrl <= scheduled_sync_actual_first_spec_sample0_ctrl_meta;
            pps_seen_ctrl_meta              <= pps_seen;
            pps_seen_ctrl                   <= pps_seen_ctrl_meta;
            ref_lock_ctrl_meta              <= ref_lock_in;
            ref_lock_ctrl                   <= ref_lock_ctrl_meta;
            monitor_sample_count_ctrl_meta  <= monitor_sample_count;
            monitor_sample_count_ctrl       <= monitor_sample_count_ctrl_meta;
            clip_counts_ctrl_meta           <= clip_counts;
            clip_counts_ctrl                <= clip_counts_ctrl_meta;
            mean_mags_ctrl_meta             <= mean_mags;
            mean_mags_ctrl                  <= mean_mags_ctrl_meta;
            spec_packet_count_ctrl_meta     <= spec_packet_count;
            spec_packet_count_ctrl          <= spec_packet_count_ctrl_meta;
            spec_udp_byte_count_ctrl_meta   <= spec_udp_byte_count;
            spec_udp_byte_count_ctrl        <= spec_udp_byte_count_ctrl_meta;
            spec_dropped_count_ctrl_meta    <= spec_duplicator_dropped_count;
            spec_dropped_count_ctrl         <= spec_dropped_count_ctrl_meta;
            time_packet_count_ctrl_meta     <= time_packet_count;
            time_packet_count_ctrl          <= time_packet_count_ctrl_meta;
            time_udp_byte_count_ctrl_meta   <= time_udp_byte_count;
            time_udp_byte_count_ctrl        <= time_udp_byte_count_ctrl_meta;
            time_dropped_count_ctrl_meta    <= time_dropped_count;
            time_dropped_count_ctrl         <= time_dropped_count_ctrl_meta;
            spec_seq_no_ctrl_meta           <= spec_seq_no;
            spec_seq_no_ctrl                <= spec_seq_no_ctrl_meta;
            time_seq_no_ctrl_meta           <= time_seq_no;
            time_seq_no_ctrl                <= time_seq_no_ctrl_meta;
            time_sample0_ctrl_meta          <= time_sample0;
            time_sample0_ctrl               <= time_sample0_ctrl_meta;
            time_frame_id_ctrl_meta         <= time_frame_id;
            time_frame_id_ctrl              <= time_frame_id_ctrl_meta;
            spec_frame_id_ctrl_meta         <= spec_frame_id;
            spec_frame_id_ctrl              <= spec_frame_id_ctrl_meta;
            spec_chan0_ctrl_meta            <= spec_chan0;
            spec_chan0_ctrl                 <= spec_chan0_ctrl_meta;
            pfb_status_ctrl_meta            <= pfb_status;
            pfb_status_ctrl                 <= pfb_status_ctrl_meta;
            pfb_frame_count_ctrl_meta       <= pfb_frame_count;
            pfb_frame_count_ctrl            <= pfb_frame_count_ctrl_meta;
            pfb_overflow_count_ctrl_meta    <= pfb_overflow_count;
            pfb_overflow_count_ctrl         <= pfb_overflow_count_ctrl_meta;
            pfb_data_halt_count_ctrl_meta   <= pfb_data_halt_count;
            pfb_data_halt_count_ctrl        <= pfb_data_halt_count_ctrl_meta;
            pfb_xfft_event_count_ctrl_meta  <= pfb_xfft_event_count;
            pfb_xfft_event_count_ctrl       <= pfb_xfft_event_count_ctrl_meta;
            pfb_tile_overflow_count_ctrl_meta <= pfb_tile_overflow_count;
            pfb_tile_overflow_count_ctrl      <= pfb_tile_overflow_count_ctrl_meta;
            pfb_xfft_tlast_unexpected_count_ctrl_meta <= pfb_xfft_tlast_unexpected_count;
            pfb_xfft_tlast_unexpected_count_ctrl      <= pfb_xfft_tlast_unexpected_count_ctrl_meta;
            pfb_xfft_tlast_missing_count_ctrl_meta <= pfb_xfft_tlast_missing_count;
            pfb_xfft_tlast_missing_count_ctrl      <= pfb_xfft_tlast_missing_count_ctrl_meta;
            pfb_xfft_fft_overflow_count_ctrl_meta <= pfb_xfft_fft_overflow_count;
            pfb_xfft_fft_overflow_count_ctrl      <= pfb_xfft_fft_overflow_count_ctrl_meta;
            pfb_xfft_data_out_halt_count_ctrl_meta <= pfb_xfft_data_out_halt_count;
            pfb_xfft_data_out_halt_count_ctrl      <= pfb_xfft_data_out_halt_count_ctrl_meta;
            pfb_xfft_status_halt_count_ctrl_meta <= pfb_xfft_status_halt_count;
            pfb_xfft_status_halt_count_ctrl      <= pfb_xfft_status_halt_count_ctrl_meta;
            pfb_capture_backpressure_count_ctrl_meta <= pfb_capture_backpressure_count;
            pfb_capture_backpressure_count_ctrl      <= pfb_capture_backpressure_count_ctrl_meta;
            pfb_frame_sample0_overflow_count_ctrl_meta <= pfb_frame_sample0_overflow_count;
            pfb_frame_sample0_overflow_count_ctrl      <= pfb_frame_sample0_overflow_count_ctrl_meta;
            pfb_input_fifo_level_ctrl_meta  <= pfb_input_fifo_level;
            pfb_input_fifo_level_ctrl       <= pfb_input_fifo_level_ctrl_meta;
            pfb_peak_chan_ctrl_meta         <= pfb_peak_chan;
            pfb_peak_chan_ctrl              <= pfb_peak_chan_ctrl_meta;
            pfb_peak_power_ctrl_meta        <= pfb_peak_power;
            pfb_peak_power_ctrl             <= pfb_peak_power_ctrl_meta;
            pfb_coeff_status_ctrl_meta      <= pfb_coeff_status;
            pfb_coeff_status_ctrl           <= pfb_coeff_status_ctrl_meta;
            pfb_coeff_loaded_count_ctrl_meta <= pfb_coeff_loaded_count;
            pfb_coeff_loaded_count_ctrl      <= pfb_coeff_loaded_count_ctrl_meta;
            pfb_coeff_active_id_ctrl_meta   <= pfb_coeff_active_id;
            pfb_coeff_active_id_ctrl        <= pfb_coeff_active_id_ctrl_meta;
            pfb_coeff_active_checksum_ctrl_meta <= pfb_coeff_active_checksum;
            pfb_coeff_active_checksum_ctrl      <= pfb_coeff_active_checksum_ctrl_meta;
            pfb_coeff_error_count_ctrl_meta <= pfb_coeff_error_count;
            pfb_coeff_error_count_ctrl      <= pfb_coeff_error_count_ctrl_meta;
            rfdc_status_flags_ctrl_meta     <= rfdc_status_flags;
            rfdc_status_flags_ctrl          <= rfdc_status_flags_ctrl_meta;
            rfdc_sample_count_ctrl_meta     <= rfdc_sample_count;
            rfdc_sample_count_ctrl          <= rfdc_sample_count_ctrl_meta;
            rfdc_dropped_count_ctrl_meta    <= rfdc_dropped_count;
            rfdc_dropped_count_ctrl         <= rfdc_dropped_count_ctrl_meta;
            science_dropped_beat_count_ctrl_meta <= science_dropped_beat_count;
            science_dropped_beat_count_ctrl      <= science_dropped_beat_count_ctrl_meta;
            rfdc_current_valid_mask_ctrl_meta <= rfdc_current_valid_mask;
            rfdc_current_valid_mask_ctrl      <= rfdc_current_valid_mask_ctrl_meta;
            rfdc_seen_valid_mask_ctrl_meta    <= rfdc_seen_valid_mask;
            rfdc_seen_valid_mask_ctrl         <= rfdc_seen_valid_mask_ctrl_meta;
            tx_preflight_status_flags_ctrl_meta <= tx_preflight_status_flags;
            tx_preflight_status_flags_ctrl      <= tx_preflight_status_flags_ctrl_meta;
            tx_frame_built_count_ctrl_meta      <= tx_frame_built_count;
            tx_frame_built_count_ctrl           <= tx_frame_built_count_ctrl_meta;
            tx_route_dropped_count_ctrl_meta    <= tx_route_dropped_count;
            tx_route_dropped_count_ctrl         <= tx_route_dropped_count_ctrl_meta;
            tx_frame_byte_count_ctrl_meta       <= tx_frame_byte_count;
            tx_frame_byte_count_ctrl            <= tx_frame_byte_count_ctrl_meta;
            tx_route_miss_count_ctrl_meta       <= tx_route_miss_count;
            tx_route_miss_count_ctrl            <= tx_route_miss_count_ctrl_meta;
            tx_route_error_count_ctrl_meta      <= tx_route_error_count;
            tx_route_error_count_ctrl           <= tx_route_error_count_ctrl_meta;
            tx_cmac_source_status_ctrl_meta     <= tx_cmac_source_status;
            tx_cmac_source_status_ctrl          <= tx_cmac_source_status_ctrl_meta;
            tx_cmac_test_packet_count_ctrl_meta <= tx_cmac_test_packet_count;
            tx_cmac_test_packet_count_ctrl      <= tx_cmac_test_packet_count_ctrl_meta;
            tx_cmac_test_byte_count_ctrl_meta   <= tx_cmac_test_byte_count;
            tx_cmac_test_byte_count_ctrl        <= tx_cmac_test_byte_count_ctrl_meta;
            tx_link_status_flags_ctrl_meta      <= tx_link_status_flags;
            tx_link_status_flags_ctrl           <= tx_link_status_flags_ctrl_meta;
            tx_selected_endpoint_id_ctrl_meta   <= tx_selected_endpoint_id;
            tx_selected_endpoint_id_ctrl        <= tx_selected_endpoint_id_ctrl_meta;
            tx_selected_route_id_ctrl_meta      <= tx_selected_route_id;
            tx_selected_route_id_ctrl           <= tx_selected_route_id_ctrl_meta;
            tx_selected_route_is_time_ctrl_meta <= tx_selected_route_is_time;
            tx_selected_route_is_time_ctrl      <= tx_selected_route_is_time_ctrl_meta;
            tx_spec_route_hit_counts_ctrl_meta  <= tx_spec_route_hit_counts;
            tx_spec_route_hit_counts_ctrl       <= tx_spec_route_hit_counts_ctrl_meta;
            tx_time_route_hit_counts_ctrl_meta  <= tx_time_route_hit_counts;
            tx_time_route_hit_counts_ctrl       <= tx_time_route_hit_counts_ctrl_meta;
            time_ddr_ring_status_ctrl_meta      <= time_ddr_ring_status;
            time_ddr_ring_status_ctrl           <= time_ddr_ring_status_ctrl_meta;
            time_ddr_ring_occupancy_ctrl_meta   <= time_ddr_ring_occupancy;
            time_ddr_ring_occupancy_ctrl        <= time_ddr_ring_occupancy_ctrl_meta;
            time_ddr_ring_write_count_ctrl_meta <= time_ddr_ring_write_count;
            time_ddr_ring_write_count_ctrl      <= time_ddr_ring_write_count_ctrl_meta;
            time_ddr_ring_read_count_ctrl_meta  <= time_ddr_ring_read_count;
            time_ddr_ring_read_count_ctrl       <= time_ddr_ring_read_count_ctrl_meta;
            time_ddr_ring_drop_count_ctrl_meta  <= time_ddr_ring_drop_count;
            time_ddr_ring_drop_count_ctrl       <= time_ddr_ring_drop_count_ctrl_meta;
            time_ddr_ring_error_count_ctrl_meta <= time_ddr_ring_error_count;
            time_ddr_ring_error_count_ctrl      <= time_ddr_ring_error_count_ctrl_meta;
        end
    end

    assign fsm_state = scheduled_sync_selected ? scheduled_sync_state : direct_fsm_state;
    assign armed = scheduled_sync_selected ? scheduled_sync_armed : direct_armed;
    assign streaming = scheduled_sync_selected ?
        ((scheduled_sync_streaming || scheduled_sync_release_stream_now) &&
         ref_lock_in && rfdc_ready_in && rfdc_status_flags[6]) : direct_streaming;
    assign waiting_for_epoch = scheduled_sync_selected ?
        scheduled_sync_waiting_for_epoch : direct_waiting_for_epoch;
    assign epoch_reset_pulse = scheduled_sync_selected ?
        scheduled_sync_epoch_reset_pulse : direct_epoch_reset_pulse;

    sync_fsm u_sync_fsm (
        .clk(clk),
        .rst_n(rst_n),
        .arm_req(arm_latched),
        .stop_req(stop_pulse),
        .soft_epoch_req(soft_epoch_pulse),
        .soft_reset_req(soft_reset_pulse),
        .sync_mode(sync_mode),
        .ref_locked(ref_lock_in),
        .rfdc_ready(rfdc_ready_in),
        .pps_in(pps_sync[1]),
        // A terminal science fault must enter ERROR, not STOPPING: ARM may
        // still be latched and would otherwise start another epoch by itself.
        .sync_error(science_stop_sync[1]),
        .state(direct_fsm_state),
        .armed(direct_armed),
        .streaming(direct_streaming),
        .waiting_for_epoch(direct_waiting_for_epoch),
        .epoch_reset_pulse(direct_epoch_reset_pulse)
    );

    station_sync_scheduler #(
        .MIN_LEAD_PPS(2)
    ) u_station_sync_scheduler (
        .clk(clk),
        .rst_n(rst_n),
        .prepare_pulse(scheduled_sync_prepare_pulse),
        .arm_pulse(scheduled_sync_arm_pulse),
        .abort_pulse(scheduled_sync_abort_pulse),
        .clear_status_pulse(scheduled_sync_clear_status_pulse),
        .stop_pulse(stop_pulse || science_stop_sync[1]),
        .soft_reset_pulse(soft_reset_pulse),
        .schedule_generation(scheduled_sync_generation),
        .schedule_target_pps_count(scheduled_sync_target_pps_count),
        .schedule_epoch_tai_seconds(scheduled_sync_epoch_tai_seconds),
        .schedule_first_sample0(scheduled_sync_first_sample0),
        .schedule_observation_tag(scheduled_sync_observation_tag),
        .schedule_signal_chain_tag(scheduled_sync_signal_chain_tag),
        .schedule_tag(scheduled_sync_schedule_tag),
        .schedule_mts_result_id(mts_result_id),
        .pps_in(pps_sync[1]),
        .pps_count(pps_count),
        .pps_recent(rfdc_status_flags[6]),
        .ref_locked(ref_lock_in),
        .rfdc_ready(rfdc_ready_in),
        .science_sample_rate_mode(science_sample_rate_mode),
        .science_aa100_active(science_aa100_active),
        .adc_valid(s_axis_adc_tvalid && s_axis_adc_tready),
        .adc_raw_sample0(s_axis_adc_sample0),
        .adc_observation_sample0(observation_adc_sample0),
        .science_valid(science_tvalid),
        .science_ready(science_tready),
        .science_sample0(science_sample0),
        .time_packet_event(time_enable && time_tvalid && time_tready),
        .time_packet_sample0(time_input_sample0),
        .spec_packet_event(spec_enable && pfb_spec_tvalid && pfb_spec_tready),
        .spec_packet_sample0(pfb_spec_sample0),
        .selected(scheduled_sync_selected),
        .armed(scheduled_sync_armed),
        .streaming(scheduled_sync_streaming),
        .release_stream_now(scheduled_sync_release_stream_now),
        .waiting_for_epoch(scheduled_sync_waiting_for_epoch),
        .epoch_reset_pulse(scheduled_sync_epoch_reset_pulse),
        .epoch_valid(scheduled_sync_epoch_valid),
        .state(scheduled_sync_state),
        .status_flags(scheduled_sync_status),
        .error_code(scheduled_sync_error),
        .active_generation(scheduled_sync_active_generation),
        .active_target_pps_count(scheduled_sync_active_target_pps_count),
        .active_epoch_tai_seconds(scheduled_sync_active_epoch_tai_seconds),
        .active_first_sample0(scheduled_sync_active_first_sample0),
        .active_observation_tag(scheduled_sync_active_observation_tag),
        .active_signal_chain_tag(scheduled_sync_active_signal_chain_tag),
        .active_schedule_tag(scheduled_sync_active_schedule_tag),
        .active_mts_result_id(scheduled_sync_active_mts_result_id),
        .actual_commit_pps_count(scheduled_sync_actual_commit_pps_count),
        .actual_epoch_raw_sample0(scheduled_sync_actual_epoch_raw_sample0),
        .actual_first_time_sample0(scheduled_sync_actual_first_time_sample0),
        .actual_first_spec_sample0(scheduled_sync_actual_first_spec_sample0)
    );

    science_rate_selector #(
        .NINPUT(8),
        .SUBSAMPLES_PER_BEAT(4),
        .SAMPLE_W(32),
        .USER_W(32),
        .SAMPLE0_W(64)
    ) u_science_rate_selector (
        .clk(clk),
        .rst_n(rst_n),
        .clear(packet_stream_reset_pulse || pfb_clear_pulse),
        .sample_rate_mode(science_sample_rate_mode),
        .align_pair_phase(tracking_armed),
        .pair_phase(tracking_reference[2]),
        .s_axis_tdata(s_axis_adc_tdata),
        .s_axis_tuser(s_axis_adc_tuser),
        .s_axis_sample0(observation_adc_sample0),
        .s_axis_tvalid(s_axis_adc_tvalid),
        .s_axis_tlast(s_axis_adc_tlast),
        .s_axis_tready(s_axis_adc_tready),
        .m_axis_tdata(science_tdata),
        .m_axis_tuser(science_tuser),
        .m_axis_sample0(science_sample0),
        .m_axis_tvalid(science_tvalid),
        .m_axis_tlast(science_tlast),
        .m_axis_tready(science_tready),
        .aa100_active(science_aa100_active),
        .aa100_primed(science_aa100_primed),
        .aa100_coeff_version(science_aa100_coeff_version),
        .output_beat_count(science_output_beat_count),
        .dropped_beat_count(science_dropped_beat_count)
    );

    monitor_counters u_monitor_counters (
        .clk(clk),
        .rst_n(rst_n),
        .clear(packet_stream_reset_pulse),
        .sample_valid(s_axis_adc_tvalid && s_axis_adc_tready),
        .sample_tdata(s_axis_adc_tdata[255:0]),
        .sample_count(monitor_sample_count),
        .clip_counts(clip_counts),
        .mean_mags(mean_mags)
    );


    multi_preview_observer u_multi_preview_observer (
        .clk(clk),
        .rst_n(rst_n),
        .ctrl_clk(ctrl_clk),
        .ctrl_rst_n(ctrl_rst_n),
        .streaming(streaming),
        .input_mask(ctrl_preview_input_mask),
        .s_axis_adc_tdata0(s_axis_preview_tdata0),
        .s_axis_adc_tdata1(s_axis_preview_tdata1),
        .s_axis_adc_tdata2(s_axis_preview_tdata2),
        .s_axis_adc_tdata3(s_axis_preview_tdata3),
        .s_axis_adc_sample0(s_axis_preview_sample0),
        .s_axis_adc_tvalid(s_axis_preview_tvalid),
        .ctrl_capture_start_pulse(ctrl_preview_capture_start_pulse),
        .ctrl_capture_clear_pulse(ctrl_preview_capture_clear_pulse),
        .ctrl_rd_input(ctrl_preview_rd_input),
        .ctrl_rd_addr(ctrl_preview_rd_addr),
        .ctrl_rd_data(preview_rd_data_ctrl),
        .ctrl_busy(preview_busy_ctrl),
        .ctrl_done(preview_done_ctrl),
        .ctrl_error(preview_error_ctrl),
        .ctrl_capture_count(preview_capture_count_ctrl),
        .ctrl_sample0(preview_sample0_ctrl)
    );



    adc_gain_cdc u_time_gain_cdc (
        .clk(clk), .rst_n(rst_n), .request(gain_request), .bank(gain_time_bank),
        .snapshot_request(gain_snapshot_request), .clip_counts(time_clip_counts),
        .ack(gain_ack[0]), .snapshot_ack(gain_snapshot_ack[0]),
        .active_gain(time_gain_active), .snapshot_counts(gain_time_counts)
    );
    adc_gain_cdc u_spec_gain_cdc (
        .clk(cmac_tx_clk), .rst_n(cmac_local_rst_n[6]), .request(gain_request), .bank(gain_spec_bank),
        .snapshot_request(gain_snapshot_request), .clip_counts(spec_clip_counts),
        .ack(gain_ack[1]), .snapshot_ack(gain_snapshot_ack[1]),
        .active_gain(spec_gain_active), .snapshot_counts(gain_spec_counts)
    );
    adc_time_gain #(.DATA_W(SCIENCE_DATA_W)) u_time_gain (
        .clk(clk), .rst_n(rst_n), .clear(packet_stream_reset_pulse || tx_clear_pulse),
        .gain(time_gain_active), .s_data(time_tdata), .s_sample0(time_input_sample0),
        .s_valid(time_tvalid && time_live_full_rate_data), .s_ready(gain_time_input_ready),
        .m_data(gained_time_data), .m_sample0(gained_time_sample0),
        .m_valid(gained_time_valid), .m_ready(wide_time_tready), .clip_counts(time_clip_counts)
    );

    axis_stream_duplicator #(
        .DATA_W(SCIENCE_DATA_W),
        .USER_W(32),
        .SAMPLE0_W(64)
    ) u_axis_stream_duplicator (
        .clk(clk),
        .rst_n(rst_n),
        .spec_enable(spec_enable),
        .time_enable(time_enable),
        .snapshot_enable(snapshot_enable),
        .monitor_enable(monitor_enable),
        .spec_drop_when_full(1'b0),
        .time_drop_when_full(1'b0),
        .snapshot_drop_when_full(1'b1),
        .monitor_drop_when_full(1'b1),
        .s_axis_tdata(science_tdata),
        .s_axis_tuser(science_tuser),
        .s_axis_sample0(science_sample0),
        .s_axis_tvalid(science_tvalid),
        .s_axis_tlast(science_tlast),
        .s_axis_tready(science_tready),
        .m_spec_tdata(spec_tdata),
        .m_spec_tuser(spec_tuser),
        .m_spec_sample0(spec_sample0),
        .m_spec_tvalid(spec_tvalid),
        .m_spec_tlast(spec_tlast),
        .m_spec_tready(spec_tready),
        .m_time_tdata(time_tdata),
        .m_time_tuser(time_tuser),
        .m_time_sample0(time_sample0_sideband),
        .m_time_tvalid(time_tvalid),
        .m_time_tlast(time_tlast),
        .m_time_tready(time_tready),
        .m_snapshot_tdata(snapshot_tdata),
        .m_snapshot_tuser(snapshot_tuser),
        .m_snapshot_sample0(snapshot_sample0),
        .m_snapshot_tvalid(snapshot_tvalid),
        .m_snapshot_tlast(snapshot_tlast),
        .m_snapshot_tready(snapshot_tready),
        .m_monitor_tdata(monitor_tdata),
        .m_monitor_tuser(monitor_tuser),
        .m_monitor_sample0(monitor_sample0),
        .m_monitor_tvalid(monitor_tvalid),
        .m_monitor_tlast(monitor_tlast),
        .m_monitor_tready(monitor_tready),
        .dropped_spec_count(spec_duplicator_dropped_count),
        .dropped_time_count(time_duplicator_dropped_count),
        .dropped_snapshot_count(),
        .dropped_monitor_count()
    );

    feng_time_integrity #(.STAGE(0)) u_adc_integrity(
        .clk(clk),.rst_n(rst_n),.clear(packet_stream_reset_pulse || pfb_clear_pulse),
        .new_observation(integrity_new_observation),.enable(spec_enable && spec_live_requested_data),
        .accept(s_axis_adc_tvalid && s_axis_adc_tready),.sample0(s_axis_adc_sample0),.stride(16'd4),
        .external_fault((s_axis_adc_tvalid && !s_axis_adc_tready) ||
            science_dropped_beat_count!=correction_drop_previous),
        .detail({rfdc_active_port_mask,rfdc_current_valid_mask}),.model_id(tracking_id),
        .receive_session_id(receiver_context[0+:64]),.sync_generation(scheduled_sync_active_generation),
        .invalid(integrity_adc_invalid),.fault(integrity_adc_fault),.record(integrity_adc_record));

    // ADC backpressure or rate-selector loss is terminal, including
    // fixed correction mode. Preserve the fault through STOP until a new epoch.
    always_ff @(posedge clk or negedge rst_n)
        if(!rst_n) begin correction_receive_fault<=0;correction_drop_previous<=0;end
        else begin
            correction_drop_previous<=science_dropped_beat_count;
            if(packet_stream_reset_pulse || pfb_clear_pulse)correction_drop_previous<=0;
            if(epoch_reset_pulse || soft_reset_pulse)correction_receive_fault<=0;
            else if(spec_enable && spec_live_requested_data && !packet_stream_reset_pulse && !pfb_clear_pulse &&
                    ((s_axis_adc_tvalid && !s_axis_adc_tready) || science_dropped_beat_count!=correction_drop_previous))
                correction_receive_fault<=1;
        end
    assign qualified_delayed_extra={provenance_extra[CORRECTION_EXTRA_W-1:256],
        correction_receive_fault || integrity_adc_invalid ?
            ((provenance_extra[255:224]&~32'd1)|32'd64) : provenance_extra[255:224],
        provenance_extra[223:0]};

    requantizer #(
        .DATA_W(SCIENCE_DATA_W),
        .LANE_W(16)
    ) u_requantizer (
        .in_tdata(spec_tdata),
        .in_tvalid(spec_tvalid),
        .quant_mode(quant_mode),
        .out_tdata(quant_spec_tdata),
        .clip_any(quant_clip_any)
    );

    // Keep each protocol range explicit. The v6 provenance occupies its own
    // 512-bit range above the unchanged legacy correction description.
    assign pfb_spec_cmac_sideband[0+:64]=pfb_spec_cmac_sample0;
    assign pfb_spec_cmac_sideband[64+:32]=pfb_packet_chan0;
    assign pfb_spec_cmac_sideband[96+:16]=pfb_packet_chan_count;
    assign pfb_spec_cmac_sideband[112+:16]=pfb_packet_time_count;
    assign pfb_spec_cmac_sideband[128+:16]=16'd8;
    assign pfb_spec_cmac_sideband[144+:16]=pfb_fft_shift_cmac;
    // Word 10 uses the existing live status slice of the output CDC.
    // Keep cumulative bit 3 and XFFT config debug on the control path only.
    assign pfb_spec_cmac_sideband[160+:32]=
        {3'd0,pfb_quality,2'd0,pfb_status[8],pfb_status[7] && pfb_quality[17],
         pfb_status[6:4],pfb_quality[17],pfb_status[2:0]};
    assign pfb_spec_cmac_sideband[192+:512]=corrected_spec_extra[511:0];
    assign pfb_spec_cmac_sideband[704+:512]=corrected_spec_extra[1855:1344];
    assign pfb_spec_sample0 = pfb_spec_sideband[0 +: 64];
    assign pfb_packet_chan0_data = pfb_spec_sideband[64 +: 32];
    assign pfb_packet_chan_count_data = pfb_spec_sideband[96 +: 16];
    assign pfb_packet_time_count_data = pfb_spec_sideband[112 +: 16];
    assign pfb_taps_data = pfb_spec_sideband[128 +: 16];
    assign pfb_fft_shift_data = pfb_spec_sideband[144 +: 16];
    assign pfb_status_data = pfb_spec_sideband[160 +: 32];

    axis_correction_descriptor_fifo #(.DEPTH(4096),.COUNT_W(13),.DESC_DEPTH(64),.SIDE_W(CORRECTION_SIDE_W)) u_spec_feng_input_cdc (
        .s_clk(clk),
        .s_rst_n(rst_n),
        .s_clear(packet_stream_reset_pulse || pfb_clear_pulse),
        .s_axis_tdata(delayed_spec_data),
        .s_axis_tside({qualified_delayed_extra,delayed_spec_sample0}),
        .s_axis_tvalid(delayed_spec_valid),
        .s_axis_tready(delayed_spec_ready),
        .m_clk(cmac_tx_clk),
        .m_rst_n(cmac_local_rst_n[7]),
        .m_clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .m_axis_tdata(spec_feng_cdc_tdata),
        .m_axis_tside({spec_feng_cdc_extra,spec_feng_cdc_sample0}),
        .m_axis_tvalid(spec_feng_cdc_tvalid),
        .m_axis_tready(spec_feng_cdc_tready),
        .wr_level_words(spec_feng_cmac_wr_level_words),
        .rd_level_words(spec_feng_cmac_rd_level_words),
        .fifo_full(spec_feng_cmac_fifo_full),
        .fifo_empty(spec_feng_cmac_fifo_empty)
    );

    axis512_register_slice #(
        .DATA_W(SCIENCE_DATA_W + CORRECTION_SIDE_W),
        .KEEP_W(8),
        .DEPTH(2),
        .COUNT_W(2)
    ) u_spec_feng_input_slice (
        .clk(cmac_tx_clk),
        .rst_n(cmac_local_rst_n[8]),
        .clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .s_axis_tdata({spec_feng_cdc_extra,spec_feng_cdc_sample0,spec_feng_cdc_tdata}),
        .s_axis_tkeep(8'hff),
        .s_axis_tvalid(spec_feng_cdc_tvalid),
        .s_axis_tlast(1'b0),
        .s_axis_tready(spec_feng_cdc_tready),
        .m_axis_tdata({spec_feng_cmac_extra,spec_feng_cmac_sample0,spec_feng_cmac_tdata}),
        .m_axis_tkeep(),
        .m_axis_tvalid(spec_feng_cmac_tvalid),
        .m_axis_tlast(),
        .m_axis_tready(spec_feng_cmac_tready)
    );
    assign spec_tready = spec_live_requested_data ? spec_feng_input_cdc_ready : 1'b1;
    feng_time_integrity #(.STAGE(3)) u_cdc_integrity(
        .clk(cmac_tx_clk),.rst_n(cmac_tx_rst_n),
        .clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .new_observation(integrity_new_observation_cmac),.enable(spec_enable_cmac),
        .accept(spec_feng_cmac_tvalid && spec_feng_cmac_tready),.sample0(spec_feng_cmac_sample0),
        .stride(integrity_rate_cmac==1 ? 16'd8 : 16'd4),.external_fault(1'b0),
        .detail(spec_feng_cmac_rd_level_words),.model_id(spec_feng_cmac_extra[63:0]),
        .receive_session_id(spec_feng_cmac_extra[1344+:64]),.sync_generation(64'd0),
        .invalid(integrity_cdc_invalid),.fault(integrity_cdc_fault),.record(integrity_cdc_record));
    assign integrity_cmac_extra={spec_feng_cmac_extra[CORRECTION_EXTRA_W-1:256],
        integrity_cdc_invalid ? ((spec_feng_cmac_extra[255:224]&~32'd1)|32'd64) :
            spec_feng_cmac_extra[255:224],spec_feng_cmac_extra[223:0]};


    always_ff @(posedge clk or negedge rst_n)
        if (!rst_n) begin correction_rate_meta<=1; correction_rate_mode<=1; end
        else begin correction_rate_meta<=science_sample_rate_mode; correction_rate_mode<=correction_rate_meta; end
    feng_correction_registers u_correction_registers (
        .clk(ctrl_clk), .rst_n(ctrl_rst_n),
        .wr_en(correction_wr_en), .wr_addr(correction_wr_addr),
        .wr_data(correction_wr_data), .wr_strb(correction_wr_strb),
        .rd_addr(correction_rd_addr), .rd_data(correction_rd_data),
        .request(correction_request), .delay_bank(correction_delay_bank),
        .model_id(correction_id), .model_tag(correction_tag), .config_crc(correction_crc),
        .coeff_write(correction_coeff_write), .coeff_bank(correction_coeff_bank),
        .coeff_index(correction_coeff_index), .coeff_data(correction_coeff_data),
        .ack(correction_ack), .effective_sample0(correction_effective), .clip_counts(correction_held_counts),
        .snapshot_request(correction_snapshot_request), .snapshot_ack(correction_snapshot_ack)
    );
    feng_correction_snapshot u_correction_snapshot (
        .clk(cmac_tx_clk), .rst_n(cmac_local_rst_n[10]), .request(correction_snapshot_request),
        .live_counts(correction_clip_counts), .held_counts(correction_held_counts), .ack(correction_snapshot_ack)
    );
    wire [511:0] spec_clips;
    wire [223:0] aggregation_stats;
    wire [33:0] spec_quant;
    wire [1:0] ctrl_format;
    independent_control_plane u_independent_control_plane (
        .aggregation_stats(aggregation_stats),.spec_clips(spec_clips),.spec_quant(spec_quant),.ctrl_format(ctrl_format),
        .spec_busy(armed || tracking_armed || tracking_active || waiting_for_epoch),
        .ctrl_clk(ctrl_clk),.ctrl_rst_n(ctrl_rst_n),
        .wr_en(tracking_wr_en || independent_wr_en),
        .wr_addr(tracking_wr_en ? {8'he6,tracking_wr_addr} : independent_wr_addr),
        .wr_data(tracking_wr_en ? tracking_wr_data : independent_wr_data),
        .wr_strb(tracking_wr_en ? tracking_wr_strb : independent_wr_strb),
        .rd_addr(independent_rd_addr),.rd_data(tracking_rd_data),
        .adc_clk(clk),.adc_rst_n(rst_n),.adc_sample0(s_axis_adc_sample0),
        .pps_in(pps_in),.reference_locked(ref_lock_in && rfdc_ready_in),.pps_time_valid(independent_pps_time_valid),
        .receiver_loopback(receiver_loopback),.receiver_time_valid(receiver_time_valid),.receiver_running(streaming),
        .receiver_context(receiver_context),.receiver_context_valid(receiver_context_valid),
        .source_query_sample0(delayed_spec_sample0),.source_query_epoch(delayed_spec_extra[447:384]),
        .source_query_mapping(delayed_spec_extra[1408+:64]),.source_query_identity(source_query_identity),.source_query_found(source_query_found),
        .receiver_rd_addr(tracking_read_addr),.receiver_rd_data(tracking_read_data),
        .source_clk(source_model_clk),.source_rd_addr(source_model_rd_addr),.source_rd_data(source_model_rd_data),
        .receiver_consumed_gray(tracking_consumed_gray),.source_consumed_gray(source_consumed_gray),
        .receiver_published_gray(receiver_published_gray),.source_published_gray(science_published_gray),
        .receiver_arm(receiver_arm_toggle),.receiver_cancel(receiver_cancel_toggle),.receiver_reset(receiver_reset_toggle),
        .source_arm(science_arm_toggle),.source_cancel(science_cancel_toggle),.source_reset(science_reset_toggle),
        .receiver_active(tracking_active),.receiver_expired(tracking_expired),.receiver_time_invalid(tracking_time_invalid),
        .source_active(source_active),.source_expired(source_expired),.source_time_invalid(source_time_invalid || source_status_fault),
        .receiver_first_reference(tracking_target_origin),.source_first_reference()
    );
    science_model_reader #(.SOURCE_BANK(0),.WORD_COUNT(80)) u_science_reader (
        .clk(clk),.rst_n(rst_n),.reset_toggle(receiver_reset_toggle),
        .published_gray(receiver_published_gray),.consumed_gray(tracking_consumed_gray),
        .rd_addr(tracking_read_addr),.rd_data(tracking_read_data),.take(tracking_take),.pending(tracking_pending),
        .plan_tag(next_tracking_tag),.segment_id(next_tracking_id),.reference_offset(next_tracking_ref),.until_offset(next_tracking_until),
        .source_epoch(next_source_epoch),.source_model_id(next_source_id),.config_crc(next_tracking_crc),.sample_rate_msps(next_tracking_rate),
        .delay_q48(next_tracking_delay),.delay_rate_q48(next_tracking_delay_rate),.phase_u64(next_tracking_phase),.phase_rate_i64(next_tracking_phase_rate)
    );
    science_f_model #(.ABSOLUTE_TIME(1)) u_science_model (
        .clk(clk),.rst_n(rst_n),.arm_toggle(receiver_arm_toggle),
        .cancel_toggle(receiver_cancel_toggle),.reset_toggle(receiver_reset_toggle),
        .time_valid(tracking_time_sync[2]),.target_origin_sample0(tracking_target_origin),
        .frame_accept(tracking_frame_accept),.frame_sample0(tracking_frame_sample0),.pending(tracking_pending),
        .next_tag(next_tracking_tag),.next_id(next_tracking_id),.next_ref(next_tracking_ref),.next_until(next_tracking_until),
        .next_epoch(next_source_epoch),.next_source_id(next_source_id),.next_crc(next_tracking_crc),.next_rate(next_tracking_rate),
        .next_delay(next_tracking_delay),.next_delay_rate(next_tracking_delay_rate),.next_phase(next_tracking_phase),.next_phase_rate(next_tracking_phase_rate),
        .take(tracking_take),.armed(tracking_armed),.active(tracking_active),.expired(tracking_expired),.time_invalid(tracking_time_invalid),
        .origin_sample0(tracking_origin),.model_id(tracking_id),.model_tag(tracking_tag),.source_epoch(tracking_source_epoch),
        .source_model_id(tracking_source_id),.reference_sample0(tracking_reference),.valid_until_sample0(tracking_until),
        .model_ready(tracking_ready),.config_crc(tracking_crc),.delay_q16(tracking_delay),.phase_u64(tracking_phase),.coarse_changed(tracking_coarse_changed)
    );
    wire [1023:0] correction_ingress_data;
    wire [63:0] correction_ingress_sample0, correction_ingress_reference;
    wire correction_ingress_valid, correction_ingress_ready;
    wire aligned_ingress_valid, aligned_ingress_ready;
    wire correction_stream_clear=packet_stream_reset_pulse || pfb_clear_pulse || !spec_enable;
    feng_correction_ingress u_correction_ingress (
        .clk(clk),.rst_n(rst_n),
        .clear(correction_stream_clear),
        .sample_rate_mode(correction_rate_mode),
        .s_data(quant_spec_tdata),.s_sample0(spec_input_sample0),
        .s_valid(spec_tvalid && spec_live_requested_data && spec_enable),.s_ready(spec_feng_input_cdc_ready),
        .m_data(correction_ingress_data),.m_sample0(correction_ingress_sample0),
        .m_reference_sample0(correction_ingress_reference),
        .m_valid(correction_ingress_valid),.m_ready(correction_ingress_ready)
    );
    feng_spec_start_grid u_spec_start_grid (
        .clk(clk),.rst_n(rst_n),.clear(correction_stream_clear),
        .model_armed(tracking_armed),.rate160(correction_rate_mode==1),
        .reference_tick(tracking_reference),.sample0(correction_ingress_sample0),
        .s_valid(correction_ingress_valid && spec_enable),.s_ready(correction_ingress_ready),
        .m_valid(aligned_ingress_valid),.m_ready(aligned_ingress_ready)
    );
    feng_coarse_delay #(.PREPARED_REFERENCE(1),.EXTRA_W(CORRECTION_EXTRA_W),.STATIC_METADATA(1)) u_correction_delay (
        .integrity_new_observation(integrity_new_observation),.integrity_record(integrity_coarse_record),
        .clk(clk), .rst_n(rst_n),
        .clear(correction_stream_clear),
        .dynamic_selected(tracking_selected),.dynamic_valid(tracking_ready),.dynamic_extra(tracking_extra),.static_extra(static_extra),
        .static_source_epoch(receiver_loopback ? receiver_context[384+:64] : 64'd0),
        .frame_accept(tracking_frame_accept),.frame_sample0(tracking_frame_sample0),
        .request(correction_request), .cfg_delay(tracking_armed || tracking_active ? tracking_delay : correction_delay_bank),
        .cfg_id(correction_id), .cfg_tag(correction_tag), .cfg_crc(correction_crc),
        .sample_rate_mode(correction_rate_mode), .s_data(correction_ingress_data),
        .s_sample0(correction_ingress_sample0), .s_reference_sample0(correction_ingress_reference),
        .s_valid(aligned_ingress_valid),
        .s_ready(aligned_ingress_ready), .m_data(delayed_spec_data),
        .m_sample0(delayed_spec_sample0), .m_extra(delayed_spec_extra),
        .m_valid(delayed_spec_valid), .m_ready(delayed_spec_ready)
    );
    pfb_channelizer #(
        .EXTRA_W(CORRECTION_EXTRA_W),.DATA_W(SCIENCE_DATA_W),
        .NINPUT(8),
        .NCHAN(4096)
    ) u_pfb_channelizer (
        .clk(cmac_tx_clk),
        .rst_n(cmac_local_rst_n[15]),
        .enable(spec_enable_cmac && pfb_enable_cmac),
        .clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .cfg_taps(16'd8),
        .cfg_fft_shift(pfb_fft_shift_cmac),
        .cfg_gain(spec_gain_active), .gain_clip_counts(spec_clip_counts),
        .cfg_chan0(32'd0),
        .cfg_chan_count(16'd256),
        .cfg_time_count(16'd1),
        .coeff_load_start(pfb_coeff_load_start_pulse_cmac),
        .coeff_commit(pfb_coeff_commit_pulse_cmac),
        .coeff_abort(pfb_coeff_abort_pulse_cmac),
        .coeff_write(pfb_coeff_write_pulse_cmac),
        .coeff_requested_taps(pfb_coeff_requested_taps_cmac),
        .coeff_index(pfb_coeff_index_cmac),
        .coeff_data(pfb_coeff_data_cmac),
        .coeff_id(pfb_coeff_id_cmac),
        .coeff_status(pfb_coeff_status),
        .coeff_loaded_count(pfb_coeff_loaded_count),
        .coeff_active_id(pfb_coeff_active_id),
        .coeff_active_checksum(pfb_coeff_active_checksum),
        .coeff_error_count(pfb_coeff_error_count),
        .s_axis_extra(integrity_cmac_extra), .m_axis_extra(corrected_spec_extra),
        .integrity_new_observation(integrity_new_observation_cmac),
        .integrity_frame_stride(integrity_rate_cmac==1 ? 16'd8192 : 16'd4096),
        .integrity_fft_record(integrity_fft_record),.integrity_pack_record(integrity_pack_record),
        .correction_cfg_clk(ctrl_clk), .correction_coeff_write(correction_coeff_write),
        .correction_coeff_bank(correction_coeff_bank), .correction_coeff_index(correction_coeff_index),
        .correction_coeff_data(correction_coeff_data), .correction_request(correction_request),
        .correction_id(correction_id), .correction_ack(correction_ack),
        .correction_effective_sample0(correction_effective), .correction_clip_counts(correction_clip_counts),
        .s_axis_tdata(spec_feng_cmac_tdata),
        .s_axis_sample0(spec_feng_cmac_sample0),
        .s_axis_tvalid(spec_feng_cmac_tvalid),
        .s_axis_tready(spec_feng_cmac_tready),
        .m_axis_tdata(pfb_spec_cmac_tdata),
        .m_axis_sample0(pfb_spec_cmac_sample0),
        .m_axis_tvalid(pfb_spec_cmac_tvalid),
        .m_axis_tready(pfb_spec_cmac_tready),
        .status(pfb_status),.m_axis_quality(pfb_quality),
        .frame_count(pfb_frame_count),
        .overflow_count(pfb_overflow_count),
        .data_halt_count(pfb_data_halt_count),
        .xfft_event_count(pfb_xfft_event_count),
        .tile_overflow_count(pfb_tile_overflow_count),
        .xfft_tlast_unexpected_count(pfb_xfft_tlast_unexpected_count),
        .xfft_tlast_missing_count(pfb_xfft_tlast_missing_count),
        .xfft_fft_overflow_count(pfb_xfft_fft_overflow_count),
        .xfft_data_out_halt_count(pfb_xfft_data_out_halt_count),
        .xfft_status_halt_count(pfb_xfft_status_halt_count),
        .capture_backpressure_count(pfb_capture_backpressure_count),
        .frame_sample0_overflow_count(pfb_frame_sample0_overflow_count),
        .input_fifo_level(pfb_input_fifo_level),
        .output_fifo_level(pfb_spec_cmac_to_data_wr_level_words),
        .peak_chan(pfb_peak_chan),
        .peak_power(pfb_peak_power),
        .packet_chan0(pfb_packet_chan0),
        .packet_chan_count(pfb_packet_chan_count),
        .packet_time_count(pfb_packet_time_count)
    );

    // Observe the exact two FIFO interfaces in their own clock domains.
    // No stop, reset, permission or data path depends on these records.
    feng_spec_fifo_integrity #(.STAGE(6)) u_spec_fifo_write_integrity(
        .clk(cmac_tx_clk),.rst_n(cmac_local_rst_n[16]),
        .clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .new_observation(integrity_new_observation_cmac),.half_rate(integrity_rate_cmac==2'd1),
        .valid(pfb_spec_cmac_tvalid),.ready(pfb_spec_cmac_tready),
        .sample0(pfb_spec_cmac_sideband[0+:64]),.chan0(pfb_spec_cmac_sideband[64+:32]),
        .model_id(pfb_spec_cmac_sideband[192+:64]),.receive_session_id(pfb_spec_cmac_sideband[704+:64]),
        .sync_generation(64'd0),.record(integrity_fifo_write_record));
    feng_spec_fifo_integrity #(.STAGE(7)) u_spec_fifo_read_integrity(
        .clk(clk),.rst_n(rst_n),.clear(packet_stream_reset_pulse || pfb_clear_pulse),
        .new_observation(integrity_new_observation),.half_rate(science_sample_rate_mode==2'd1),
        .valid(pfb_spec_tvalid),.ready(pfb_spec_tready),
        .sample0(pfb_spec_sideband[0+:64]),.chan0(pfb_spec_sideband[64+:32]),
        .model_id(pfb_spec_sideband[192+:64]),.receive_session_id(pfb_spec_sideband[704+:64]),
        .sync_generation(scheduled_sync_selected ? scheduled_sync_active_generation : 64'd0),
        .record(integrity_fifo_read_record));

    axis_spec_descriptor_fifo #(.DEPTH(4096),.COUNT_W(13),.DESC_DEPTH(64),.SIDE_W(SPEC_SIDE_W)) u_spec_feng_output_cdc (
        .s_clk(cmac_tx_clk),
        .s_rst_n(cmac_local_rst_n[16]),
        .s_clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .s_axis_tdata(pfb_spec_cmac_tdata),
        .s_axis_tside(pfb_spec_cmac_sideband),
        .s_axis_tvalid(pfb_spec_cmac_tvalid),
        .s_axis_tready(pfb_spec_cmac_tready),
        .m_clk(clk),
        .m_rst_n(rst_n),
        .m_clear(packet_stream_reset_pulse || pfb_clear_pulse),
        .m_axis_tdata(pfb_spec_tdata),
        .m_axis_tside(pfb_spec_sideband),
        .m_axis_tvalid(pfb_spec_tvalid),
        .m_axis_tready(pfb_spec_tready),
        .wr_level_words(pfb_spec_cmac_to_data_wr_level_words),
        .rd_level_words(pfb_spec_cmac_to_data_rd_level_words),
        .fifo_full(pfb_spec_cmac_to_data_fifo_full),
        .fifo_empty(pfb_spec_cmac_to_data_fifo_empty)
    );

    assign spec_product_status_flags = {
        pfb_status_data[31:11],
        (pfb_taps_data == 16'd8) && pfb_status_data[5] && !pfb_status_data[8],
        science_aa100_active && (science_sample_rate_mode == 2'd1),
        pfb_status_data[8],
        pfb_status_data[7:0]
    };

    assign inactive_pfb_spec_tready = 1'b0;
    assign spec_axis_tdata = 64'd0;
    assign spec_axis_tkeep = 8'd0;
    assign spec_axis_tvalid = 1'b0;
    assign spec_axis_tlast = 1'b0;
    assign inactive_spec_packet_count = 32'd0;
    assign inactive_spec_udp_byte_count = 32'd0;
    assign inactive_spec_seq_no = 32'd0;
    assign inactive_spec_frame_id = 64'd0;
    assign inactive_spec_chan0 = 32'd0;

    spec_udp_cmac512 #(
        .DATA_W(SCIENCE_DATA_W),
        .N_ENDPOINTS(TX_ENDPOINTS),
        .N_SPEC_ROUTES(TX_SPEC_ROUTES),
        .DATA_FIFO_DEPTH(1024),
        .DATA_COUNT_W(11),
        .TOKEN_FIFO_DEPTH(64),
        .TOKEN_COUNT_W(7)
    ) u_spec_udp_cmac512 (
        .spec_quant(spec_quant),.aggregation_stats(aggregation_stats),.spec_clips(spec_clips),
        .integrity_new_observation(integrity_new_observation),.integrity_record(integrity_packet_record),
        .correction_extra(pfb_spec_sideband[192+:512]),.independent_extra(pfb_spec_sideband[704+:512]),
        .s_clk(clk),
        .s_rst_n(rst_n),
        .s_clear(packet_stream_reset_pulse || tx_clear_pulse),
        .enable(spec_enable && spec_live_requested_data),
        .drop_on_route_miss(tx_control[3]),
        .board_id(board_id),
        .global_input0({board_id[12:0], 3'b000}),
        .epoch_mode(udp_epoch_mode),
        .packet_flags(udp_packet_flags),
        .unix_seconds(scheduled_sync_selected ? scheduled_sync_active_epoch_tai_seconds : unix_seconds),
        .pps_count(scheduled_sync_selected ? scheduled_sync_actual_commit_pps_count : pps_count),
        .sync_generation(scheduled_sync_selected ? scheduled_sync_active_generation : 64'd0),
        .sync_observation_tag(scheduled_sync_active_observation_tag),
        .sync_metadata({scheduled_sync_active_signal_chain_tag, scheduled_sync_active_schedule_tag}),
        .sync_status({scheduled_sync_active_mts_result_id, scheduled_sync_status}),
        .quant_mode(quant_mode),
        .scale_mode(scale_mode),
        .scale_id(scale_id),
        .spec_chan0(pfb_packet_chan0_data),
        .spec_chan_count(pfb_packet_chan_count_data),
        .spec_time_count(pfb_packet_time_count_data),
        .spec_nchan(16'd4096),
        .spec_taps(pfb_taps_data),
        .spec_fft_shift(pfb_fft_shift_data),
        .spec_sample_rate_hz(sample_rate_hz),
        .spec_status_flags(spec_product_status_flags),
        .chan_split(chan_split),
        .src_mac(src_mac),
        .src_ip(src_ip),
        .endpoint_enable(tx_endpoint_enable),
        .endpoint_ip_vec(tx_endpoint_ip_vec),
        .endpoint_mac_vec(tx_endpoint_mac_vec),
        .endpoint_src_port_vec(tx_endpoint_src_port_vec),
        .endpoint_dst_port_vec(tx_endpoint_dst_port_vec),
        .spec_route_enable(tx_spec_route_enable),
        .spec_route_chan0_vec(tx_spec_route_chan0_vec),
        .spec_route_chan_count_vec(tx_spec_route_chan_count_vec),
        .spec_route_endpoint_vec(tx_spec_route_endpoint_vec),
        .s_axis_tdata(pfb_spec_tdata),
        .s_axis_sample0(pfb_spec_sample0),
        .s_axis_tvalid(pfb_spec_tvalid && spec_live_requested_data),
        .s_axis_tready(wide_pfb_spec_tready),
        .m_clk(cmac_tx_clk),
        .m_rst_n(cmac_local_rst_n[17]),
        .m_clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .m_axis_tdata(wide_spec_live_cmac_tdata),
        .m_axis_tkeep(wide_spec_live_cmac_tkeep),
        .m_axis_tvalid(wide_spec_live_cmac_tvalid),
        .m_axis_tlast(wide_spec_live_cmac_tlast),
        .m_axis_tready(wide_spec_live_cmac_tready),
        .packet_count(wide_spec_packet_count),
        .udp_byte_count(wide_spec_udp_byte_count),
        .frame_built_count(wide_spec_tx_frame_built_count),
        .frame_byte_count(wide_spec_tx_frame_byte_count),
        .frame_dropped_count(wide_spec_tx_route_dropped_count),
        .route_miss_count(wide_spec_tx_route_miss_count),
        .route_error_count(wide_spec_tx_route_error_count),
        .seq_no_debug(wide_spec_seq_no),
        .sample0_debug(wide_spec_sample0),
        .frame_id_debug(wide_spec_frame_id),
        .chan0_debug(wide_spec_chan0),
        .selected_endpoint_id(wide_spec_tx_selected_endpoint_id),
        .selected_route_id(wide_spec_tx_selected_route_id),
        .selected_route_is_time(wide_spec_tx_selected_route_is_time),
        .spec_route_hit_count_vec(wide_spec_tx_route_hit_counts),
        .fifo_level_words(),
        .output_frame_count(),
        .backpressure_cycles(),
        .fifo_full(),
        .fifo_empty()
    );
    assign wide_spec_tx_route_forwarded_count = wide_spec_tx_frame_built_count;

    assign inactive_time_tready = 1'b0;
    assign time_axis_tdata = 64'd0;
    assign time_axis_tkeep = 8'd0;
    assign time_axis_tvalid = 1'b0;
    assign time_axis_tlast = 1'b0;
    assign inactive_time_packet_count = 32'd0;
    assign inactive_time_dropped_count = 32'd0;
    assign inactive_time_udp_byte_count = 32'd0;
    assign inactive_time_seq_no = 32'd0;
    assign inactive_time_sample0 = 64'd0;
    assign inactive_time_frame_id = 64'd0;

    time_udp_cmac512 #(
        .DATA_W(SCIENCE_DATA_W),
        .N_ENDPOINTS(TX_ENDPOINTS),
        .N_TIME_ROUTES(TX_TIME_ROUTES),
        .DATA_FIFO_DEPTH(256),
        .DATA_COUNT_W(9),
        .TOKEN_FIFO_DEPTH(16),
        .TOKEN_COUNT_W(5)
    ) u_time_udp_cmac512 (
        .s_clk(clk),
        .s_rst_n(rst_n),
        .s_clear(packet_stream_reset_pulse || tx_clear_pulse),
        .enable(time_enable && time_live_full_rate_data),
        .drop_on_route_miss(tx_control[3]),
        .board_id(board_id),
        .global_input0({board_id[12:0], 3'b000}),
        .epoch_mode(udp_epoch_mode),
        .packet_flags(udp_packet_flags),
        .unix_seconds(scheduled_sync_selected ? scheduled_sync_active_epoch_tai_seconds : unix_seconds),
        .pps_count(scheduled_sync_selected ? scheduled_sync_actual_commit_pps_count : pps_count),
        .sync_generation(scheduled_sync_selected ? scheduled_sync_active_generation : 64'd0),
        .sync_observation_tag(scheduled_sync_active_observation_tag),
        .sync_metadata({scheduled_sync_active_signal_chain_tag, scheduled_sync_active_schedule_tag}),
        .sync_status({scheduled_sync_active_mts_result_id, scheduled_sync_status}),
        .quant_mode(quant_mode),
        .scale_id(scale_id),
        .src_mac(src_mac),
        .src_ip(src_ip),
        .time_input_mask({8'd0, rfdc_active_mask[7:0]}),
        .endpoint_enable(tx_endpoint_enable),
        .endpoint_ip_vec(tx_endpoint_ip_vec),
        .endpoint_mac_vec(tx_endpoint_mac_vec),
        .endpoint_src_port_vec(tx_endpoint_src_port_vec),
        .endpoint_dst_port_vec(tx_endpoint_dst_port_vec),
        .time_route_enable(tx_time_route_enable),
        .time_route_input_mask_vec(tx_time_route_input_mask_vec),
        .time_route_endpoint_vec(tx_time_route_endpoint_vec),
        .time_multiflow_enable(time_multiflow_enable),
        .time_multiflow_base_endpoint(time_multiflow_base_endpoint),
        .time_multiflow_count(time_multiflow_count),
        .s_axis_tdata(gained_time_data),
        .s_axis_sample0(gained_time_sample0),
        .s_axis_tvalid(gained_time_valid),
        .s_axis_tready(wide_time_tready),
        .m_clk(cmac_tx_clk),
        .m_rst_n(cmac_local_rst_n[18]),
        .m_clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .m_axis_tdata(wide_time_live_cmac_tdata),
        .m_axis_tkeep(wide_time_live_cmac_tkeep),
        .m_axis_tvalid(wide_time_live_cmac_tvalid),
        .m_axis_tlast(wide_time_live_cmac_tlast),
        .m_axis_tready(wide_time_live_cmac_tready),
        .packet_count(wide_time_packet_count),
        .udp_byte_count(wide_time_udp_byte_count),
        .frame_built_count(wide_tx_frame_built_count),
        .frame_byte_count(wide_tx_frame_byte_count),
        .frame_dropped_count(wide_tx_route_dropped_count),
        .route_miss_count(wide_tx_route_miss_count),
        .route_error_count(wide_tx_route_error_count),
        .seq_no_debug(wide_time_seq_no),
        .sample0_debug(wide_time_sample0),
        .frame_id_debug(wide_time_frame_id),
        .selected_endpoint_id(wide_tx_selected_endpoint_id),
        .selected_route_id(wide_tx_selected_route_id),
        .selected_route_is_time(wide_tx_selected_route_is_time),
        .time_route_hit_count_vec(wide_tx_time_route_hit_counts),
        .fifo_level_words(wide_time_live_bridge_fifo_level),
        .output_frame_count(wide_time_live_bridge_output_frames),
        .backpressure_cycles(wide_time_live_bridge_backpressure_cycles),
        .fifo_full(wide_time_live_bridge_fifo_full),
        .fifo_empty(wide_time_live_bridge_fifo_empty)
    );
    assign wide_tx_route_forwarded_count = wide_tx_frame_built_count;
    assign wide_time_dropped_count = wide_tx_route_dropped_count;
    assign wide_time_live_bridge_input_frames = wide_tx_frame_built_count;
    assign wide_time_live_bridge_s_tready = wide_time_tready;

    assign snapshot_tready = 1'b1;
    assign monitor_tready  = 1'b1;

    assign spec_axis_tready = 1'b0;
    assign time_axis_tready = 1'b0;
    assign arb_tx_tdata = 64'd0;
    assign arb_tx_tkeep = 8'd0;
    assign arb_tx_tvalid = 1'b0;
    assign arb_tx_tlast = 1'b0;
    assign arb_tx_tready = 1'b0;
    assign tx_fifo_level_words = 32'd0;
    assign tx_fifo_high_water_words = 32'd0;
    assign tx_fifo_backpressure_cycles = 32'd0;
    assign internal_tx_tdata = 64'd0;
    assign internal_tx_tkeep = 8'd0;
    assign internal_tx_tvalid = 1'b0;
    assign internal_tx_tlast = 1'b0;
    assign internal_tx_tready = 1'b0;
    assign routed_tx_tdata = 64'd0;
    assign routed_tx_tkeep = 8'd0;
    assign routed_tx_tvalid = 1'b0;
    assign routed_tx_tlast = 1'b0;
    assign routed_tx_tready = 1'b0;
    assign routed_dst_mac = 48'd0;
    assign routed_dst_ip = 32'd0;
    assign routed_src_udp_port = 16'd0;
    assign routed_dst_udp_port = 16'd0;
    assign routed_t510_payload_bytes = 32'd0;
    assign routed_stream_type = 16'd0;
    assign routed_endpoint_id = 8'd0;
    assign routed_route_id = 6'd0;
    assign routed_route_is_time = 1'b0;
    assign inactive_tx_route_forwarded_count = 32'd0;
    assign inactive_tx_route_dropped_count = 32'd0;
    assign inactive_tx_route_miss_count = 32'd0;
    assign inactive_tx_route_error_count = 32'd0;
    assign inactive_tx_selected_endpoint_id = 8'd0;
    assign inactive_tx_selected_route_id = 6'd0;
    assign inactive_tx_selected_route_is_time = 1'b0;
    assign inactive_tx_spec_route_hit_counts = {TX_SPEC_ROUTES*32{1'b0}};
    assign inactive_tx_time_route_hit_counts = 256'd0;
    assign frame_tx_tdata = 64'd0;
    assign frame_tx_tkeep = 8'd0;
    assign frame_tx_tvalid = 1'b0;
    assign frame_tx_tlast = 1'b0;
    assign inactive_tx_frame_built_count = 32'd0;
    assign inactive_tx_frame_byte_count = 32'd0;
    assign inactive_time_live_cmac_tdata = 512'd0;
    assign inactive_time_live_cmac_tkeep = 64'd0;
    assign inactive_time_live_cmac_tvalid = 1'b0;
    assign inactive_time_live_cmac_tlast = 1'b0;
    assign inactive_time_live_cmac_tready = 1'b0;
    assign inactive_time_live_bridge_s_tready = 1'b0;
    assign inactive_time_live_bridge_fifo_level = 32'd0;
    assign inactive_time_live_bridge_input_frames = 32'd0;
    assign inactive_time_live_bridge_output_frames = 32'd0;
    assign inactive_time_live_bridge_backpressure_cycles = 32'd0;
    assign inactive_time_live_bridge_fifo_full = 1'b0;
    assign inactive_time_live_bridge_fifo_empty = 1'b0;

    assign heartbeat_cmac_tdata = 512'd0;
    assign heartbeat_cmac_tkeep = 64'd0;
    assign heartbeat_cmac_tvalid = 1'b0;
    assign heartbeat_cmac_tlast = 1'b0;
    assign tx_cmac_test_packet_count = 32'd0;
    assign tx_cmac_test_byte_count = 32'd0;

    cmac_tx_source_mux u_cmac_tx_source_mux (
        .clk(cmac_tx_clk),
        .rst_n(cmac_local_rst_n[19]),
        .clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .select_time_live(time_live_full_rate_cmac),
        .select_spec_live(spec_live_requested_cmac),
        .heartbeat_tdata(heartbeat_cmac_tdata),
        .heartbeat_tkeep(heartbeat_cmac_tkeep),
        .heartbeat_tvalid(heartbeat_cmac_tvalid),
        .heartbeat_tlast(heartbeat_cmac_tlast),
        .heartbeat_tready(heartbeat_cmac_tready),
        .time_tdata(time_live_cmac_mux_tdata),
        .time_tkeep(time_live_cmac_mux_tkeep),
        .time_tvalid(time_live_cmac_mux_tvalid),
        .time_tlast(time_live_cmac_mux_tlast),
        .time_tready(time_live_cmac_mux_tready),
        .spec_tdata(wide_spec_live_cmac_tdata),
        .spec_tkeep(wide_spec_live_cmac_tkeep),
        .spec_tvalid(wide_spec_live_cmac_tvalid),
        .spec_tlast(wide_spec_live_cmac_tlast),
        .spec_tready(wide_spec_live_cmac_tready),
        .m_axis_tdata(cmac_mux_axis_tdata),
        .m_axis_tkeep(cmac_mux_axis_tkeep),
        .m_axis_tvalid(cmac_mux_axis_tvalid),
        .m_axis_tlast(cmac_mux_axis_tlast),
        .m_axis_tready(cmac_mux_axis_tready),
        .status(tx_cmac_source_mux_status)
    );

    axis512_register_slice #(
        .DATA_W(512),
        .KEEP_W(64),
        .DEPTH(2)
    ) u_cmac_tx_output_slice (
        .clk(cmac_tx_clk),
        .rst_n(cmac_local_rst_n[20]),
        .clear(tx_clear_pulse_cmac || packet_stream_reset_pulse_cmac),
        .s_axis_tdata(cmac_mux_axis_tdata),
        .s_axis_tkeep(cmac_mux_axis_tkeep),
        .s_axis_tvalid(cmac_mux_axis_tvalid),
        .s_axis_tlast(cmac_mux_axis_tlast),
        .s_axis_tready(cmac_mux_axis_tready),
        .m_axis_tdata(cmac_tx_axis_tdata),
        .m_axis_tkeep(cmac_tx_axis_tkeep),
        .m_axis_tvalid(cmac_tx_axis_tvalid),
        .m_axis_tlast(cmac_tx_axis_tlast),
        .m_axis_tready(cmac_tx_axis_tready)
    );


    feng_ctrl_axi #(
        .NINPUT(8),
        .N_TX_ENDPOINTS(TX_ENDPOINTS),
        .N_SPEC_ROUTES(TX_SPEC_ROUTES),
        .N_TIME_ROUTES(TX_TIME_ROUTES)
    ) u_feng_ctrl_axi (
        .correction_wr_en(correction_wr_en), .correction_wr_addr(correction_wr_addr),
        .correction_wr_data(correction_wr_data), .correction_wr_strb(correction_wr_strb),
        .correction_rd_addr(correction_rd_addr), .correction_rd_data(correction_rd_data),
        .tracking_wr_en(tracking_wr_en), .tracking_wr_addr(tracking_wr_addr), .tracking_wr_data(tracking_wr_data),
        .tracking_wr_strb(tracking_wr_strb), .tracking_rd_addr(tracking_rd_addr), .tracking_rd_data(tracking_rd_data),
        .independent_wr_en(independent_wr_en),.independent_wr_addr(independent_wr_addr),
        .independent_wr_data(independent_wr_data),.independent_wr_strb(independent_wr_strb),
        .independent_rd_addr(independent_rd_addr),.independent_rd_data(independent_read_data),
        .source_wr_en(source_wr_en), .source_wr_addr(source_wr_addr), .source_wr_data(source_wr_data),
        .source_wr_strb(source_wr_strb), .source_rd_addr(source_rd_addr), .source_rd_data(source_rd_data),
        .capture_wr_en(capture_wr_en), .capture_wr_addr(capture_wr_addr), .capture_wr_data(capture_wr_data),
        .capture_wr_strb(capture_wr_strb), .capture_rd_addr(capture_rd_addr), .capture_rd_data(capture_rd_data),
        .gain_time_bank(gain_time_bank), .gain_spec_bank(gain_spec_bank),
        .gain_request(gain_request), .gain_snapshot_request(gain_snapshot_request),
        .gain_ack(gain_ack), .gain_snapshot_ack(gain_snapshot_ack),
        .gain_time_counts(gain_time_counts), .gain_spec_counts(gain_spec_counts),
        .s_axi_aclk(ctrl_clk),
        .s_axi_aresetn(ctrl_rst_n),
        .s_axi_awaddr(s_axi_awaddr),
        .s_axi_awvalid(s_axi_awvalid),
        .s_axi_awready(s_axi_awready),
        .s_axi_wdata(s_axi_wdata),
        .s_axi_wstrb(s_axi_wstrb),
        .s_axi_wvalid(s_axi_wvalid),
        .s_axi_wready(s_axi_wready),
        .s_axi_bresp(s_axi_bresp),
        .s_axi_bvalid(s_axi_bvalid),
        .s_axi_bready(s_axi_bready),
        .s_axi_araddr(s_axi_araddr),
        .s_axi_arvalid(s_axi_arvalid),
        .s_axi_arready(s_axi_arready),
        .s_axi_rdata(s_axi_rdata),
        .s_axi_rresp(s_axi_rresp),
        .s_axi_rvalid(s_axi_rvalid),
        .s_axi_rready(s_axi_rready),
        .fsm_state(fsm_state_ctrl),
        .streaming(status_bits_ctrl[1]),
        .armed(status_bits_ctrl[0]),
        .active_sync_mode(status_bits_ctrl[3:2]),
        .waiting_for_epoch(status_bits_ctrl[4]),
        .pps_seen(pps_seen_ctrl),
        .pps_count(pps_count),
        .ref_locked(ref_lock_ctrl),
        .error_flags(error_flags),
        .scheduled_sync_status(scheduled_sync_status_ctrl),
        .scheduled_sync_error(scheduled_sync_error_ctrl),
        .scheduled_sync_active_generation(scheduled_sync_active_generation_ctrl),
        .scheduled_sync_actual_commit_pps_count(scheduled_sync_actual_commit_pps_count_ctrl),
        .scheduled_sync_actual_epoch_raw_sample0(scheduled_sync_actual_epoch_raw_sample0_ctrl),
        .scheduled_sync_actual_first_time_sample0(scheduled_sync_actual_first_time_sample0_ctrl),
        .scheduled_sync_actual_first_spec_sample0(scheduled_sync_actual_first_spec_sample0_ctrl),
        .monitor_sample_count(monitor_sample_count_ctrl),
        .clip_counts(clip_counts_ctrl),
        .mean_mags(mean_mags_ctrl),
        .spec_packet_count(spec_packet_count_ctrl),
        .spec_udp_byte_count(spec_udp_byte_count_ctrl),
        .time_packet_count(time_packet_count_ctrl),
        .time_udp_byte_count(time_udp_byte_count_ctrl),
        .time_dropped_count(time_dropped_count_ctrl),
        .spec_dropped_count(spec_dropped_count_ctrl),
        .spec_seq_no(spec_seq_no_ctrl),
        .time_seq_no(time_seq_no_ctrl),
        .time_sample0(time_sample0_ctrl),
        .time_frame_id(time_frame_id_ctrl),
        .spec_frame_id(spec_frame_id_ctrl),
        .spec_chan0(spec_chan0_ctrl),
        .rfdc_status_flags(rfdc_status_flags_ctrl),
        .rfdc_sample_count(rfdc_sample_count_ctrl),
        .rfdc_dropped_count(rfdc_dropped_count_ctrl),
        .rfdc_current_valid_mask(rfdc_current_valid_mask_ctrl),
        .rfdc_seen_valid_mask(rfdc_seen_valid_mask_ctrl),
        .science_dropped_beat_count(science_dropped_beat_count_ctrl),
        .tx_link_status_flags(tx_link_status_flags_ctrl),
        .tx_dry_run_packet_count(tx_count_packet_status),
        .tx_dry_run_byte_count(tx_count_byte_status),
        .tx_fifo_level_words(tx_fifo_level_words),
        .tx_fifo_high_water_words(tx_fifo_high_water_words),
        .tx_fifo_backpressure_cycles(tx_fifo_backpressure_cycles),
        .tx_preflight_status_flags(tx_preflight_status_flags_ctrl),
        .tx_frame_built_count(tx_frame_built_count_ctrl),
        .tx_frame_sent_count(tx_count_packet_status),
        .tx_frame_dropped_count(tx_route_dropped_count_ctrl),
        .tx_frame_byte_count(tx_frame_byte_count_ctrl),
        .tx_route_miss_count(tx_route_miss_count_ctrl),
        .tx_route_error_count(tx_route_error_count_ctrl),
        .tx_cmac_source_status(tx_cmac_source_status_ctrl),
        .tx_selected_endpoint_id(tx_selected_endpoint_id_ctrl),
        .tx_selected_route_id(tx_selected_route_id_ctrl),
        .tx_selected_route_is_time(tx_selected_route_is_time_ctrl),
        .time_ddr_ring_status(time_ddr_ring_status_ctrl),
        .time_ddr_ring_occupancy(time_ddr_ring_occupancy_ctrl),
        .time_ddr_ring_write_count(time_ddr_ring_write_count_ctrl),
        .time_ddr_ring_read_count(time_ddr_ring_read_count_ctrl),
        .time_ddr_ring_drop_count(time_ddr_ring_drop_count_ctrl),
        .time_ddr_ring_error_count(time_ddr_ring_error_count_ctrl),
        .tx_spec_route_hit_counts(tx_spec_route_hit_counts_ctrl),
        .tx_time_route_hit_counts(tx_time_route_hit_counts_ctrl),
        .pfb_status(pfb_status_ctrl),
        .pfb_frame_count(pfb_frame_count_ctrl),
        .pfb_overflow_count(pfb_overflow_count_ctrl),
        .pfb_data_halt_count(pfb_data_halt_count_ctrl),
        .pfb_xfft_event_count(pfb_xfft_event_count_ctrl),
        .pfb_tile_overflow_count(pfb_tile_overflow_count_ctrl),
        .pfb_xfft_tlast_unexpected_count(pfb_xfft_tlast_unexpected_count_ctrl),
        .pfb_xfft_tlast_missing_count(pfb_xfft_tlast_missing_count_ctrl),
        .pfb_xfft_fft_overflow_count(pfb_xfft_fft_overflow_count_ctrl),
        .pfb_xfft_data_out_halt_count(pfb_xfft_data_out_halt_count_ctrl),
        .pfb_xfft_status_halt_count(pfb_xfft_status_halt_count_ctrl),
        .pfb_capture_backpressure_count(pfb_capture_backpressure_count_ctrl),
        .pfb_frame_sample0_overflow_count(pfb_frame_sample0_overflow_count_ctrl),
        .pfb_input_fifo_level(pfb_input_fifo_level_ctrl),
        .pfb_peak_chan(pfb_peak_chan_ctrl),
        .pfb_peak_power(pfb_peak_power_ctrl),
        .pfb_coeff_status(pfb_coeff_status_ctrl),
        .pfb_coeff_loaded_count(pfb_coeff_loaded_count_ctrl),
        .pfb_coeff_active_id(pfb_coeff_active_id_ctrl),
        .pfb_coeff_active_checksum(pfb_coeff_active_checksum_ctrl),
        .pfb_coeff_error_count(pfb_coeff_error_count_ctrl),
        .science_aa100_active(science_aa100_active),
        .science_aa100_primed(science_aa100_primed),
        .science_aa100_coeff_version(science_aa100_coeff_version),
        .preview_busy(preview_busy_ctrl),
        .preview_done(preview_done_ctrl),
        .preview_error(preview_error_ctrl),
        .preview_capture_count(preview_capture_count_ctrl),
        .preview_sample0(preview_sample0_ctrl),
        .preview_rd_data(preview_rd_data_ctrl),
        .board_id(ctrl_board_id),
        .mode(ctrl_mode),
        .arm_latched(ctrl_arm_latched),
        .soft_epoch_pulse(ctrl_soft_epoch_pulse),
        .stop_pulse(ctrl_stop_pulse),
        .soft_reset_pulse(ctrl_soft_reset_pulse),
        .scheduled_sync_prepare_pulse(ctrl_scheduled_sync_prepare_pulse),
        .scheduled_sync_arm_pulse(ctrl_scheduled_sync_arm_pulse),
        .scheduled_sync_abort_pulse(ctrl_scheduled_sync_abort_pulse),
        .scheduled_sync_clear_status_pulse(ctrl_scheduled_sync_clear_status_pulse),
        .scheduled_sync_generation(ctrl_scheduled_sync_generation),
        .scheduled_sync_target_pps_count(ctrl_scheduled_sync_target_pps_count),
        .scheduled_sync_epoch_tai_seconds(ctrl_scheduled_sync_epoch_tai_seconds),
        .scheduled_sync_first_sample0(ctrl_scheduled_sync_first_sample0),
        .scheduled_sync_observation_tag(ctrl_scheduled_sync_observation_tag),
        .scheduled_sync_signal_chain_tag(ctrl_scheduled_sync_signal_chain_tag),
        .scheduled_sync_schedule_tag(ctrl_scheduled_sync_schedule_tag),
        .mts_result_id(ctrl_mts_result_id),
        .sync_mode(ctrl_sync_mode),
        .clock_ref(ctrl_clock_ref),
        .sample_rate_hz(ctrl_sample_rate_hz),
        .spec_format(ctrl_format),.quant_mode(ctrl_quant_mode),
        .scale_mode(ctrl_scale_mode),
        .scale_id(ctrl_scale_id),
        .time_payload_nsamp(ctrl_time_payload_nsamp),
        .spec_time_count(ctrl_spec_time_count),
        .spec_chan_count(ctrl_spec_chan_count),
        .pfb_enable(ctrl_pfb_enable),
        .pfb_clear_pulse(ctrl_pfb_clear_pulse),
        .pfb_taps(ctrl_pfb_taps),
        .pfb_fft_shift(ctrl_pfb_fft_shift),
        .pfb_chan0(ctrl_pfb_chan0),
        .pfb_chan_count(ctrl_pfb_chan_count),
        .pfb_time_count(ctrl_pfb_time_count),
        .pfb_coeff_load_start_pulse(ctrl_pfb_coeff_load_start_pulse),
        .pfb_coeff_commit_pulse(ctrl_pfb_coeff_commit_pulse),
        .pfb_coeff_abort_pulse(ctrl_pfb_coeff_abort_pulse),
        .pfb_coeff_write_pulse(ctrl_pfb_coeff_write_pulse),
        .pfb_coeff_requested_taps(ctrl_pfb_coeff_requested_taps),
        .pfb_coeff_index(ctrl_pfb_coeff_index),
        .pfb_coeff_data(ctrl_pfb_coeff_data),
        .pfb_coeff_id(ctrl_pfb_coeff_id),
        .chan_split(ctrl_chan_split),
        .src_ip(ctrl_src_ip),
        .dgx_a_ip(ctrl_dgx_a_ip),
        .dgx_b_ip(ctrl_dgx_b_ip),
        .time_dst_ip(ctrl_time_dst_ip),
        .src_mac(ctrl_src_mac),
        .dgx_a_mac(ctrl_dgx_a_mac),
        .dgx_b_mac(ctrl_dgx_b_mac),
        .src_udp_port(ctrl_src_udp_port),
        .dgx_a_udp_port(ctrl_dgx_a_udp_port),
        .dgx_b_udp_port(ctrl_dgx_b_udp_port),
        .time_udp_port(ctrl_time_udp_port),
        .tx_control(ctrl_tx_control),
        .tx_clear_pulse(ctrl_tx_clear_pulse),
        .tx_endpoint_enable(ctrl_tx_endpoint_enable),
        .tx_endpoint_ip_vec(ctrl_tx_endpoint_ip_vec),
        .tx_endpoint_mac_vec(ctrl_tx_endpoint_mac_vec),
        .tx_endpoint_src_port_vec(ctrl_tx_endpoint_src_port_vec),
        .tx_endpoint_dst_port_vec(ctrl_tx_endpoint_dst_port_vec),
        .qsfp_test_interval_cycles(ctrl_qsfp_test_interval_cycles),
        .tx_spec_route_enable(ctrl_tx_spec_route_enable),
        .tx_spec_route_chan0_vec(ctrl_tx_spec_route_chan0_vec),
        .tx_spec_route_chan_count_vec(ctrl_tx_spec_route_chan_count_vec),
        .tx_spec_route_endpoint_vec(ctrl_tx_spec_route_endpoint_vec),
        .tx_time_route_enable(ctrl_tx_time_route_enable),
        .tx_time_route_input_mask_vec(ctrl_tx_time_route_input_mask_vec),
        .tx_time_route_endpoint_vec(ctrl_tx_time_route_endpoint_vec),
        .rfdc_active_mask(ctrl_rfdc_active_mask),
        .dac_tone_enable(ctrl_dac_tone_enable),
        .dac_tone_amplitude(ctrl_dac_tone_amplitude),
        .dac_tone_phase_step(ctrl_dac_tone_phase_step),
        .dac_enable_mask(ctrl_dac_enable_mask),
        .dac_tone_amplitude_vec(ctrl_dac_tone_amplitude_vec),
        .dac_tone_phase_step_vec(ctrl_dac_tone_phase_step_vec),
        .dac_tone_phase0_vec(ctrl_dac_tone_phase0_vec),
        .dac_tone_phase_inject_vec(ctrl_dac_tone_phase_inject_vec),
        .dac_tone_mode_vec(ctrl_dac_tone_mode_vec),
        .dac_phase_epoch(ctrl_dac_phase_epoch),
        .preview_capture_start_pulse(ctrl_preview_capture_start_pulse),
        .preview_capture_clear_pulse(ctrl_preview_capture_clear_pulse),
        .preview_input_mask(ctrl_preview_input_mask),
        .preview_rd_input(ctrl_preview_rd_input),
        .preview_rd_addr(ctrl_preview_rd_addr),
        .unix_seconds(ctrl_unix_seconds),
        .time_live_interval_beats(ctrl_time_live_interval_beats),
        .time_ddr_ring_enable(ctrl_time_ddr_ring_enable),
        .time_ddr_ring_clear_pulse(ctrl_time_ddr_ring_clear_pulse),
        .time_ddr_ring_base_addr(ctrl_time_ddr_ring_base_addr),
        .time_ddr_ring_slots(ctrl_time_ddr_ring_slots),
        .time_multiflow_enable(ctrl_time_multiflow_enable),
        .time_multiflow_base_endpoint(ctrl_time_multiflow_base_endpoint),
        .time_multiflow_count(ctrl_time_multiflow_count),
        .science_sample_rate_mode_cfg(ctrl_science_sample_rate_mode_cfg),
        .science_output_mode_cfg(ctrl_science_output_mode_cfg)
    );

endmodule
