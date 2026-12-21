`default_nettype none

module spec_udp_cmac512 #(
    parameter integer DATA_W             = 1024,
    parameter integer N_ENDPOINTS        = 72,
    parameter integer N_SPEC_ROUTES      = 64,
    parameter integer DATA_FIFO_DEPTH    = 256,
    parameter integer DATA_COUNT_W       = 9,
    parameter integer TOKEN_FIFO_DEPTH   = 16,
    parameter integer TOKEN_COUNT_W      = 5
) (
    input wire [511:0] correction_extra,
    input wire [511:0] independent_extra,
    input  wire                         s_clk,
    input  wire                         s_rst_n,
    input  wire                         s_clear,
    input wire integrity_new_observation,
    output wire [511:0] integrity_record,
    output wire [223:0] aggregation_stats,
    input  wire                         enable,
    input  wire                         drop_on_route_miss,
    input  wire [15:0]                  board_id,
    input  wire [15:0]                  global_input0,
    input  wire [15:0]                  epoch_mode,
    input  wire [15:0]                  packet_flags,
    input  wire [63:0]                  unix_seconds,
    input  wire [63:0]                  pps_count,
    input  wire [63:0]                  sync_generation,
    input  wire [63:0]                  sync_observation_tag,
    input  wire [63:0]                  sync_metadata,
    input  wire [63:0]                  sync_status,
    input wire [33:0] spec_quant,
    output wire [511:0] spec_clips,
    input  wire [15:0]                  quant_mode,
    input  wire [15:0]                  scale_mode,
    input  wire [31:0]                  scale_id,
    input  wire [31:0]                  spec_chan0,
    input  wire [15:0]                  spec_chan_count,
    input  wire [15:0]                  spec_time_count,
    input  wire [15:0]                  spec_nchan,
    input  wire [15:0]                  spec_taps,
    input  wire [15:0]                  spec_fft_shift,
    input  wire [31:0]                  spec_sample_rate_hz,
    input  wire [31:0]                  spec_status_flags,
    input  wire [31:0]                  chan_split,
    input  wire [47:0]                  src_mac,
    input  wire [31:0]                  src_ip,
    input  wire [N_ENDPOINTS-1:0]       endpoint_enable,
    input  wire [N_ENDPOINTS*32-1:0]    endpoint_ip_vec,
    input  wire [N_ENDPOINTS*48-1:0]    endpoint_mac_vec,
    input  wire [N_ENDPOINTS*16-1:0]    endpoint_src_port_vec,
    input  wire [N_ENDPOINTS*16-1:0]    endpoint_dst_port_vec,
    input  wire [N_SPEC_ROUTES-1:0]     spec_route_enable,
    input  wire [N_SPEC_ROUTES*32-1:0]  spec_route_chan0_vec,
    input  wire [N_SPEC_ROUTES*16-1:0]  spec_route_chan_count_vec,
    input  wire [N_SPEC_ROUTES*8-1:0]   spec_route_endpoint_vec,
    input  wire [DATA_W-1:0]            s_axis_tdata,
    input  wire [63:0]                  s_axis_sample0,
    input  wire                         s_axis_tvalid,
    output logic                        s_axis_tready,

    input  wire                         m_clk,
    input  wire                         m_rst_n,
    input  wire                         m_clear,
    output wire [511:0]                 m_axis_tdata,
    output wire [63:0]                  m_axis_tkeep,
    output wire                         m_axis_tvalid,
    output wire                         m_axis_tlast,
    input  wire                         m_axis_tready,

    output logic [31:0]                 packet_count,
    output logic [31:0]                 udp_byte_count,
    output logic [31:0]                 frame_built_count,
    output logic [31:0]                 frame_byte_count,
    output logic [31:0]                 frame_dropped_count,
    output logic [31:0]                 route_miss_count,
    output logic [31:0]                 route_error_count,
    output logic [31:0]                 seq_no_debug,
    output logic [63:0]                 sample0_debug,
    output logic [63:0]                 frame_id_debug,
    output logic [31:0]                 chan0_debug,
    output logic [7:0]                  selected_endpoint_id,
    output logic [5:0]                  selected_route_id,
    output logic                        selected_route_is_time,
    output logic [N_SPEC_ROUTES*32-1:0] spec_route_hit_count_vec,
    output wire [31:0]                  fifo_level_words,
    output logic [31:0]                 output_frame_count,
    output logic [31:0]                 backpressure_cycles,
    output wire                         fifo_full,
    output wire                         fifo_empty
);

    localparam integer PAYLOAD_BEATS       = 64;
    localparam integer PAYLOAD_BYTES       = 8192;
    localparam integer T510_HEADER_BYTES   = 256;
    localparam integer UDP_PAYLOAD_BYTES   = T510_HEADER_BYTES + PAYLOAD_BYTES;
    localparam integer UDP_HEADER_BYTES    = 8;
    localparam integer IPV4_HEADER_BYTES   = 20;
    localparam integer ETH_HEADER_BYTES    = 14;
    localparam integer ETH_UDP_PAYLOAD_OFF = ETH_HEADER_BYTES + IPV4_HEADER_BYTES + UDP_HEADER_BYTES;
    localparam integer SAMPLE_PAYLOAD_OFF  = ETH_UDP_PAYLOAD_OFF + T510_HEADER_BYTES;
    localparam integer UDP_LEN_BYTES       = UDP_HEADER_BYTES + UDP_PAYLOAD_BYTES;
    localparam integer IPV4_TOTAL_BYTES    = IPV4_HEADER_BYTES + UDP_LEN_BYTES;
    localparam integer FRAME_BYTES         = ETH_HEADER_BYTES + IPV4_TOTAL_BYTES;
    localparam integer FRAME_BEATS         = (FRAME_BYTES + 63) / 64;
    localparam integer FRAME_TAIL_BYTES    = FRAME_BYTES - ((FRAME_BEATS - 1) * 64);
    localparam integer FIRST_PAYLOAD_BEAT  = SAMPLE_PAYLOAD_OFF / 64;
    localparam integer BEAT_SELECT_W       = FIRST_PAYLOAD_BEAT + 3;
    localparam integer PREFIX_BITS = (SAMPLE_PAYLOAD_OFF % 64) * 8;
    localparam integer PAYLOAD_A_BITS = 512 - PREFIX_BITS;
    localparam [15:0] PAYLOAD_BEATS16      = PAYLOAD_BEATS;
    localparam [15:0] T510_HEADER_BYTES16  = T510_HEADER_BYTES;
    localparam [31:0] PAYLOAD_BYTES32      = PAYLOAD_BYTES;
    localparam [31:0] UDP_PAYLOAD_BYTES32  = UDP_PAYLOAD_BYTES;
    localparam [31:0] FRAME_BYTES32        = FRAME_BYTES;
    localparam [15:0] UDP_LEN16            = UDP_LEN_BYTES;
    localparam [15:0] IPV4_TOTAL16         = IPV4_TOTAL_BYTES;
    localparam integer N_ENDPOINTS_I       = N_ENDPOINTS;
    localparam [7:0]  PAYLOAD_LAST_PREFETCH_BASE = PAYLOAD_BEATS - 2;
    localparam [31:0] T510_MAGIC           = 32'h5435_3130;
    localparam [15:0] STREAM_SPEC          = 16'd0;
    localparam [15:0] PRODUCT_FENGINE_IQ16 = 16'hf101;
    localparam [15:0] LOCAL_NINPUT         = 16'd8;
    localparam integer TOKEN_W             = 2112;

    localparam integer TOK_SAMPLE0_LSB     = 0;
    localparam integer TOK_UNIX_LSB        = 64;
    localparam integer TOK_PPS_LSB         = 128;
    localparam integer TOK_FRAME_ID_LSB    = 192;
    localparam integer TOK_SEQ_LSB         = 256;
    localparam integer TOK_CHAN0_LSB       = 288;
    localparam integer TOK_CHAN_COUNT_LSB  = 320;
    localparam integer TOK_TIME_COUNT_LSB  = 336;
    localparam integer TOK_BOARD_LSB       = 352;
    localparam integer TOK_EPOCH_LSB       = 368;
    localparam integer TOK_FLAGS_LSB       = 384;
    localparam integer TOK_QUANT_LSB       = 400;
    localparam integer TOK_SCALE_ID_LSB    = 416;
    localparam integer TOK_NCHAN_LSB       = 448;
    localparam integer TOK_TAPS_LSB        = 464;
    localparam integer TOK_FFT_SHIFT_LSB   = 480;
    localparam integer TOK_SCALE_MODE_LSB  = 496;
    localparam integer TOK_STATUS_LSB      = 512;
    localparam integer TOK_SAMPLE_RATE_LSB = 544;
    localparam integer TOK_CHAN_SPLIT_LSB  = 576;
    localparam integer TOK_SRC_MAC_LSB     = 608;
    localparam integer TOK_SRC_IP_LSB      = 656;
    localparam integer TOK_DST_MAC_LSB     = 688;
    localparam integer TOK_DST_IP_LSB      = 736;
    localparam integer TOK_SRC_PORT_LSB    = 768;
    localparam integer TOK_DST_PORT_LSB    = 784;
    localparam integer TOK_ENDPOINT_LSB    = 800;
    localparam integer TOK_ROUTE_LSB       = 808;
    localparam integer TOK_SYNC_GENERATION_LSB = 832;
    localparam integer TOK_SYNC_OBSERVATION_LSB = 896;
    localparam integer TOK_SYNC_METADATA_LSB = 960;
    localparam integer TOK_SYNC_STATUS_LSB = 1024;

    localparam [1:0] S_IDLE    = 2'd0;
    localparam [1:0] S_CAPTURE = 2'd1;
    localparam [1:0] S_DROP    = 2'd2;

    localparam [2:0] M_IDLE  = 3'd0;
    localparam [2:0] M_SUM   = 3'd1;
    localparam [2:0] M_FOLD  = 3'd2;
    localparam [2:0] M_LOAD1 = 3'd3;
    localparam [2:0] M_SEND  = 3'd4;

    logic [1:0]  s_state;
    logic [15:0] capture_idx;
    logic [15:0] drop_remaining;
    logic [31:0] seq_no;
    logic [63:0] frame_id;
    logic [63:0] packet_sample0;
    logic [31:0] packet_chan0;
    logic [15:0] packet_chan_count;
    logic [15:0] packet_time_count;
    logic [N_SPEC_ROUTES*32-1:0] spec_hit_counts;

    logic [5:0]  route_id_comb;
    logic [7:0]  endpoint_id_comb;
    logic        route_found_comb;
    logic        route_endpoint_enabled_comb;
    logic [31:0] packet_chan_end_comb;
    logic [31:0] route_chan_end_comb;
    logic [511:0] packet_correction;
    logic [511:0] packet_independent;
    logic [47:0] selected_dst_mac_comb;
    logic [31:0] selected_dst_ip_comb;
    logic [15:0] selected_src_port_comb;
    logic [15:0] selected_dst_port_comb;
    logic [5:0]  route_id_reg;
    logic [7:0]  endpoint_id_reg;
    logic        route_miss_reg;
    logic        route_error_reg;
    logic        drop_counted;
    logic [47:0] selected_dst_mac_reg;
    logic [31:0] selected_dst_ip_reg;
    logic [15:0] selected_src_port_reg;
    logic [15:0] selected_dst_port_reg;

    wire         s_fire = s_axis_tvalid && s_axis_tready;
    wire         final_capture_beat = (capture_idx + 16'd1) >= PAYLOAD_BEATS16;
    wire         route_ok_comb = route_endpoint_enabled_comb;
    wire         route_miss_comb = !route_found_comb;
    wire         route_error_comb = route_found_comb && !route_endpoint_enabled_comb;
    wire         route_stage_ready;
    logic [3:0] input_block;
    logic [1:0] input_slot;

    wire packet_time_mismatch=s_axis_sample0!=packet_sample0;
    wire packet_identity_mismatch=
        {correction_extra[511:256],correction_extra[223:0]}!=
            {packet_correction[511:256],packet_correction[223:0]} ||
        (independent_extra!=packet_independent);
    wire packet_channel_mismatch=spec_chan0!=packet_chan0 ||
        spec_chan_count!=packet_chan_count || spec_time_count!=packet_time_count;
    wire packet_integrity_event=s_fire && !s_clear && enable && s_state==S_CAPTURE &&
        (packet_time_mismatch || packet_identity_mismatch || packet_channel_mismatch);
    wire packet_integrity_fault;
    feng_integrity_latch #(.STAGE(2)) u_packet_integrity(
        .clk(s_clk),.rst_n(s_rst_n),.new_observation(integrity_new_observation),
        .event_valid(packet_integrity_event),
        .cause(packet_time_mismatch ? 8'd1 : packet_identity_mismatch ? 8'd6 : 8'd7),
        .previous_time(packet_sample0),.expected_time(packet_sample0),.actual_time(s_axis_sample0),
        .detail({packet_chan0[15:0],capture_idx}),.model_id(packet_correction[63:0]),
        .receive_session_id(packet_independent[63:0]),
        .sync_generation(sync_generation),.fault(packet_integrity_fault),.record(integrity_record));

    wire         fifo_rst;
    wire wr_permission,rd_permission;
    (* ASYNC_REG = "TRUE" *) logic [2:0] m_rst_sync;
    logic [1:0]  m_clear_sync;
    (* max_fanout = 64 *) logic m_reset;
    wire         data_wr_rst_busy;
    wire         data_rd_rst_busy;
    wire [DATA_COUNT_W-1:0] data_wr_data_count;
    wire [DATA_COUNT_W-1:0] data_rd_data_count;
    wire [DATA_W-1:0] data_fifo_dout;
    logic        data_wr_en;
    (* keep = "true", max_fanout = 64 *) logic data_rd_en = 1'b0;
    wire         data_fifo_full;
    wire         data_fifo_empty;

    wire         token_wr_rst_busy;
    wire         token_rd_rst_busy;
    wire [TOKEN_COUNT_W-1:0] token_wr_data_count;
    wire [TOKEN_COUNT_W-1:0] token_rd_data_count;
    wire [TOKEN_W-1:0] token_fifo_dout;
    logic [2111:0] token_din;
    logic        token_wr_en;
    logic        token_rd_en;
    wire         token_fifo_full;
    wire         token_fifo_empty;

    logic [2:0]  m_state;
    wire [TOKEN_W-1:0] token_reg,token_stage;
    logic [DATA_W-1:0] data_prefetch;
    logic              data_prefetch_valid;
    logic              data_prefetch_pop;
    logic              payload_sel;
    logic [PAYLOAD_A_BITS-1:0]      payload_a0;
    logic [PAYLOAD_A_BITS-1:0]      payload_a1;
    logic [511:0]      payload_b0;
    logic [511:0]      payload_b1;
    logic [PREFIX_BITS-1:0]      payload_c0;
    logic [PREFIX_BITS-1:0]      payload_c1;
    wire [DATA_W-1:0] payload0,payload1;
    assign payload_a0=payload_seg_a(payload0);assign payload_b0=payload_seg_b(payload0);assign payload_c0=payload_seg_c(payload0);
    assign payload_a1=payload_seg_a(payload1);assign payload_b1=payload_seg_b(payload1);assign payload_c1=payload_seg_c(payload1);
    logic [7:0]  payload_base_idx;
    logic [7:0]  m_out_beat;
    logic [BEAT_SELECT_W-1:0] beat_select;
    logic [511:0] out_tdata;
    logic [63:0]  out_tkeep;
    logic         out_tvalid;
    logic         out_tlast;
    logic [31:0]  token_ip_sum;
    logic [15:0]  token_ip_checksum;
    logic [511:0] hdr_beat0_reg;
    logic [511:0] hdr_beat1_reg;
    logic [511:0] hdr_beat2_reg;
    logic [511:0] hdr_beat3_prefix_reg;
    logic [511:0] hdr_beat4_prefix_reg;
    logic [511:0] next_out_tdata;
    wire          out_axis_tready;
    wire          m_fire = out_tvalid && out_axis_tready;
    wire          out_ready = !out_tvalid || out_axis_tready;
    wire          m_send_active = (m_state == M_SEND);
    // Unused descriptor bits 816..825 carry clip mask and compression mode.
    wire [1:0] fmt = spec_quant[33:32];
    wire compress = |fmt;
    function automatic [15:0] extension_size(input [TOKEN_W-1:0] t);
        extension_size=t[825] ? 384 : t[824] ? 128 : 0;
    endfunction
    logic [7:0] last_index, prefetch_limit;
    always_ff @(posedge m_clk) if(m_state==M_SUM) begin
        last_index<=token_stage[825] ? 138 : token_stage[824] ? 134 : FRAME_BEATS-1;
        prefetch_limit<=token_stage[825] ? 65 : token_stage[824] ? 63 : PAYLOAD_LAST_PREFETCH_BASE;
    end
    wire data_nearly_full;
    wire          m_send_last = (m_out_beat == last_index);
    wire          m_shift_after = m_send_active && !m_send_last && should_shift_after(m_out_beat);
    wire          m_shift_needs_prefetch = m_shift_after && (payload_base_idx < prefetch_limit);
    wire          m_load_beat = m_send_active && out_ready && (!m_shift_needs_prefetch || data_prefetch_valid);
    wire          data_rd_request =
        !data_rd_en &&
        (!data_prefetch_valid || data_prefetch_pop) &&
        !data_fifo_empty &&
        rd_permission;

    always_ff @(posedge m_clk or negedge m_rst_n) begin
        if (!m_rst_n) begin
            m_rst_sync <= 3'b111;
            m_clear_sync <= 2'b11;
            m_reset <= 1'b1;
        end else begin
            m_rst_sync <= {m_rst_sync[1:0], 1'b0};
            m_clear_sync <= {m_clear_sync[0], m_clear};
            m_reset <= m_rst_sync[2] || m_clear_sync[1] || m_clear_sync[0] || !rd_permission;
        end
    end

    axis_fifo_reset_permission #(.BANKS(2)) u_reset_permission(
        .wr_clk(s_clk),.rd_clk(m_clk),.request(!s_rst_n || !m_rst_n || s_clear || m_clear),
        .wr_rst_busy({data_wr_rst_busy,token_wr_rst_busy}),
        .rd_rst_busy({data_rd_rst_busy,token_rd_rst_busy}),
        .fifo_rst(fifo_rst),.wr_enabled(wr_permission),.rd_enabled(rd_permission));
    assign fifo_full = data_fifo_full || token_fifo_full;
    assign fifo_empty = (!data_prefetch_valid && data_fifo_empty) || token_fifo_empty;
    assign fifo_level_words = {{(32-DATA_COUNT_W){1'b0}}, data_rd_data_count} + {31'd0, data_prefetch_valid};
    assign route_stage_ready = wr_permission &&
                               !data_fifo_full && !data_nearly_full &&
                               !token_fifo_full;

    function automatic [31:0] endpoint_ip(input [7:0] idx);
        begin
            endpoint_ip = endpoint_ip_vec[idx*32 +: 32];
        end
    endfunction

    function automatic [47:0] endpoint_mac(input [7:0] idx);
        begin
            endpoint_mac = endpoint_mac_vec[idx*48 +: 48];
        end
    endfunction

    function automatic [15:0] endpoint_src_port(input [7:0] idx);
        begin
            endpoint_src_port = endpoint_src_port_vec[idx*16 +: 16];
        end
    endfunction

    function automatic [15:0] endpoint_dst_port(input [7:0] idx);
        begin
            endpoint_dst_port = endpoint_dst_port_vec[idx*16 +: 16];
        end
    endfunction

    function automatic [31:0] spec_route_chan0(input integer idx);
        begin
            spec_route_chan0 = spec_route_chan0_vec[idx*32 +: 32];
        end
    endfunction

    function automatic [15:0] spec_route_chan_count(input integer idx);
        begin
            spec_route_chan_count = spec_route_chan_count_vec[idx*16 +: 16];
        end
    endfunction

    function automatic [7:0] spec_route_endpoint(input integer idx);
        begin
            spec_route_endpoint = spec_route_endpoint_vec[idx*8 +: 8];
        end
    endfunction

    always_comb begin
        route_found_comb = 1'b0;
        route_id_comb = 6'd0;
        endpoint_id_comb = 8'd0;
        route_endpoint_enabled_comb = 1'b0;
        packet_chan_end_comb = spec_chan0 + {16'd0, spec_chan_count};
        route_chan_end_comb = 32'd0;
        route_id_comb = {2'd0, spec_chan0[11:8]};
        if ((N_SPEC_ROUTES >= 16) &&
            (spec_chan_count == 16'd256) &&
            (spec_time_count == 16'd1) &&
            (spec_chan0[7:0] == 8'd0) &&
            (spec_chan0[31:12] == 20'd0) &&
            spec_route_enable[spec_chan0[11:8]] &&
            (spec_route_chan0(spec_chan0[11:8]) == spec_chan0) &&
            (spec_route_chan_count(spec_chan0[11:8]) == 16'd256)) begin
            route_found_comb = 1'b1;
            endpoint_id_comb = spec_route_endpoint(spec_chan0[11:8]);
            route_chan_end_comb = spec_chan0 + 32'd256;
        end
        if (route_found_comb) begin
            route_endpoint_enabled_comb = ({24'd0, endpoint_id_comb} < N_ENDPOINTS_I) &&
                                          endpoint_enable[endpoint_id_comb];
        end else if (!drop_on_route_miss && endpoint_enable[0]) begin
            endpoint_id_comb = 8'd0;
            route_endpoint_enabled_comb = 1'b1;
        end
        if ({24'd0, endpoint_id_comb} < N_ENDPOINTS_I) begin
            selected_dst_mac_comb = endpoint_mac(endpoint_id_comb);
            selected_dst_ip_comb = endpoint_ip(endpoint_id_comb);
            selected_src_port_comb = endpoint_src_port(endpoint_id_comb);
            selected_dst_port_comb = endpoint_dst_port(endpoint_id_comb);
        end else begin
            selected_dst_mac_comb = 48'd0;
            selected_dst_ip_comb = 32'd0;
            selected_src_port_comb = 16'd0;
            selected_dst_port_comb = 16'd0;
        end
    end

    // prog_full reserves ten words for the four pipeline cycles. Complete
    // packets are 64 input beats apart, so only one descriptor can be pending.
    wire [1023:0] compressed_word;
    wire emit_word, finish_packet;
    wire [7:0] clip_mask;
    logic [TOKEN_W-1:0] pending_token;
    always_ff @(posedge s_clk) if(token_wr_en) pending_token<=token_din[TOKEN_W-1:0];
    spec_quant_pack packer(s_clk,!wr_permission || s_clear || fifo_rst,
        !s_rst_n || integrity_new_observation, data_wr_en && compress, token_wr_en && compress,
        fmt[1],spec_quant[31:0],s_axis_tdata,compressed_word,emit_word,finish_packet,clip_mask,spec_clips);
    wire [TOKEN_W-1:0] compressed_token={pending_token[TOKEN_W-1:824],
        compress ? clip_mask : 8'd0,pending_token[815:0]};

    // Two complete 16-block groups. Reserve the next bank at input TLAST,
    // publish only after the last compressed word and clip mask arrive.
    (* ram_style="ultra" *) logic [1023:0] spectra [0:2047];
    (* ram_style="block" *) logic [2111:0] bases [0:31];
    (* ram_style="block" *) logic [1023:0] extensions [0:127];
    logic [1:0] occupied;
    logic bank, reader, reserved_bank, fault;
    logic [3:0] block_in, block_out;
    logic [1:0] slot;
    logic [4:0] offset_in;
    logic [6:0] position;
    logic [9:0] cooldown;
    logic reading;
    logic [63:0] expected_sample;
    logic [2111:0] group_identity, base_read;
    wire [2111:0] ct = 2112'(compressed_token);
    wire [1:0] extra = fmt==2 ? 3 : 1;
    wire [5:0] offset = fmt==2 ? {slot,offset_in[3:0]} : {slot[0],offset_in};
    wire end_group = finish_packet && block_in==15 && slot==extra;
    wire [63:0] stride = spec_sample_rate_hz==160000000 ? 8192 : 4096;
    wire group_bad = finish_packet && (
        ct[288+:32]!={20'd0,block_in,8'd0} ||
        ((block_in!=0 || slot!=0) && (
        ct[63:0]!=expected_sample ||
        ct[1600+:320]!=group_identity[1600+:320] ||
        ct[832+:192]!=group_identity[832+:192] ||
        ct[1056+:32]!=group_identity[1056+:32] ||
        ct[416+:32]!=group_identity[416+:32] ||
        ct[544+:32]!=group_identity[544+:32] || ct[825:824]!=group_identity[825:824] ||
        ct[352+:16]!=group_identity[352+:16])));
    wire agg_clear = !s_rst_n || !wr_permission || s_clear || fifo_rst;
    wire launch = !reading && cooldown==0 && occupied[reader] &&
        data_wr_data_count<=DATA_FIFO_DEPTH-72 && !token_fifo_full && wr_permission;
    wire [6:0] data_pos = position-extra;
    wire is_desc = position<extra;
    wire final_read = reading && data_pos==63;
    logic [1023:0] ram_q,ram_pipe,desc_q,desc_pipe;
    logic [1:0] desc_sel,valid_pipe,end_pipe;
    wire [1023:0] agg_data = desc_sel[1] ? desc_pipe : ram_pipe;
    wire agg_write = valid_pipe[1] && !agg_clear;
    wire agg_commit = end_pipe[1] && agg_write;
    // IQ16 data bypasses aggregation. Pass its metadata through the same
    // synchronous RAM as T0 to avoid a 2112-bit mux at the CDC write port.
    // One cycle to store pending_token, one to read, one to publish.
    // Token credit is reserved on the last input beat. The next packet
    // cannot use that credit for another 64 accepted input beats.
    logic [2:0] direct_pipe;
    always_ff @(posedge s_clk)
        if(agg_clear) direct_pipe<=0;
        else direct_pipe<={direct_pipe[1:0],token_wr_en && !compress};
    wire [2111:0] outgoing = {base_read[2111:288],seq_no,frame_id,base_read[191:0]};
    wire commit_packet = agg_commit || (direct_pipe[2] && !agg_clear);
    wire [5:0] commit_route = outgoing[808+:6];
    wire [63:0] dyn1=t510_word_from_token(compressed_token,1);
    wire [63:0] dyn15=t510_word_from_token(compressed_token,15);
    wire [1023:0] descriptor={
        t510_word_from_token(compressed_token,31),t510_word_from_token(compressed_token,30),
        t510_word_from_token(compressed_token,29),t510_word_from_token(compressed_token,23),
        t510_word_from_token(compressed_token,22),t510_word_from_token(compressed_token,21),
        t510_word_from_token(compressed_token,20),t510_word_from_token(compressed_token,19),
        t510_word_from_token(compressed_token,18),t510_word_from_token(compressed_token,17),
        t510_word_from_token(compressed_token,16),t510_word_from_token(compressed_token,11),
        t510_word_from_token(compressed_token,10),t510_word_from_token(compressed_token,3),
        t510_word_from_token(compressed_token,2),dyn15[31:0],dyn1[31:0]};
    always_ff @(posedge s_clk) begin
        if(emit_word && !agg_clear && !occupied[bank])
            spectra[{bank,block_in,offset}]<=compressed_word;
        ram_q<=spectra[{reader,block_out,data_pos[5:0]}];
        ram_pipe<=ram_q;
        // For direct packets bank, reader and both indices remain zero.
        if(!agg_clear && (direct_pipe[0] || (finish_packet && slot==0)))
            bases[{bank,block_in}]<=ct;
        if(launch || direct_pipe[1])
            base_read<=bases[{reader,block_out}];
        if(finish_packet && !agg_clear && slot!=0)
            extensions[{bank,block_in,slot}]<=descriptor;
        desc_q<=extensions[{reader,block_out,position[1:0]+2'd1}];
        desc_pipe<=desc_q;
    end
    logic [31:0] packets_total, spectra_total, stopped, discarded, clears, errors_total;
    logic [1:0] peak;
    wire [1:0] used={1'b0,occupied[0]}+occupied[1];
    logic clearing;
    // Include a complete group still traversing the quantizer at STOP.
    logic [5:0] pending_blocks;
    wire group_accepted = compress && token_wr_en && input_block==15 && input_slot==extra;
    assign aggregation_stats={errors_total,clears,discarded,stopped,spectra_total,packets_total,
        27'd0,fault,peak,used};
    always_ff @(posedge s_clk) begin
        clearing<=agg_clear;
        if(!s_rst_n || integrity_new_observation) begin
            packets_total<=0;spectra_total<=0;stopped<=0;discarded<=0;clears<=0;peak<=0;errors_total<=0;
        end else if(agg_clear) begin
            if(!clearing) begin
                stopped<={21'd0,(s_state==S_CAPTURE || input_block!=0),4'd0,input_block, input_slot};
                discarded<=pending_blocks+(|direct_pipe);
                clears<=clears+1;
            end
        end else begin
            if(used>peak) peak<=used;
            if(commit_packet) packets_total<=packets_total+1;
            if(token_wr_en && input_block==15) spectra_total<=spectra_total+1;
            if(!fault && group_bad) errors_total<=errors_total+1;
        end
    end
    always_ff @(posedge s_clk) begin
        if(agg_clear) begin
            pending_blocks<=0;
            occupied<=0; bank<=0;reader<=0;reserved_bank<=0;fault<=0;
            block_in<=0;slot<=0;offset_in<=0;block_out<=0;position<=0;
            input_block<=0;input_slot<=0;
            reading<=0;cooldown<=0;valid_pipe<=0;end_pipe<=0;desc_sel<=0;
        end else begin
            pending_blocks<=pending_blocks+(group_accepted ? 6'd16 : 6'd0)-agg_commit;
            if(token_wr_en) begin
                input_block<=input_block+1;
                if(input_block==15 && compress) begin
                    input_slot<=input_slot+1;
                    if(input_slot==extra) begin
                        input_slot<=0;
                        reserved_bank<=!reserved_bank;
                    end
                end
            end
            if(emit_word) offset_in<=offset_in+1;
            if(finish_packet) begin
                offset_in<=0;
                block_in<=block_in+1;
                expected_sample<=ct[63:0]+(block_in==15 ? stride : 0);
                if(block_in==0 && slot==0) group_identity<=ct;
                if(block_in==15) slot<=slot+1;
                if(group_bad) fault<=1;
                if(end_group) begin
                    slot<=0;
                    occupied[bank]<=!group_bad && !fault;
                    bank<=!bank;
                end
            end
            valid_pipe<={valid_pipe[0],reading};
            end_pipe<={end_pipe[0],final_read};
            desc_sel<={desc_sel[0],is_desc};
            if(cooldown!=0) cooldown<=cooldown-1;
            if(launch) begin
                reading<=1;
                position<=0;
                cooldown<=((spec_sample_rate_hz==160000000 ? 10'd128 : 10'd64)<<fmt)-1;
            end
            if(reading) position<=position+1;
            if(final_read) reading<=0;
            if(agg_commit) begin
                block_out<=block_out+1;
                if(block_out==15) begin
                    occupied[reader]<=0;
                    reader<=!reader;
                end
            end
        end
    end
    always_comb begin
        token_din = {TOKEN_W{1'b0}};
        token_din[1088+:512] = packet_correction;
        token_din[1600+:512] = packet_independent;
        token_din[1312+:32] = packet_integrity_fault || packet_integrity_event ?
            ((packet_correction[255:224] | correction_extra[255:224])&~32'd1)|32'd64 :
            packet_correction[255:224] | correction_extra[255:224];
        token_din[TOK_SAMPLE0_LSB +: 64] = packet_sample0;
        token_din[TOK_UNIX_LSB +: 64] = unix_seconds;
        token_din[TOK_PPS_LSB +: 64] = pps_count;
        token_din[TOK_FRAME_ID_LSB +: 64] = frame_id;
        token_din[TOK_SEQ_LSB +: 32] = seq_no;
        token_din[TOK_CHAN0_LSB +: 32] = packet_chan0;
        token_din[TOK_CHAN_COUNT_LSB +: 16] = packet_chan_count;
        token_din[TOK_TIME_COUNT_LSB +: 16] = compress ? (16'd1<<fmt) : packet_time_count;
        token_din[TOK_BOARD_LSB +: 16] = board_id;
        token_din[TOK_EPOCH_LSB +: 16] = epoch_mode;
        token_din[TOK_FLAGS_LSB +: 16] = packet_flags;
        token_din[TOK_QUANT_LSB +: 16] = compress ? {14'd0,fmt} : quant_mode;
        token_din[825:824] = fmt;
        token_din[TOK_SCALE_ID_LSB +: 32] = compress ? spec_quant[31:0] : scale_id;
        token_din[TOK_NCHAN_LSB +: 16] = spec_nchan;
        token_din[TOK_TAPS_LSB +: 16] = spec_taps;
        token_din[TOK_FFT_SHIFT_LSB +: 16] = spec_fft_shift;
        token_din[TOK_SCALE_MODE_LSB +: 16] = compress ? 16'h0101 : scale_mode;
        token_din[TOK_STATUS_LSB +: 32] = spec_status_flags;
        token_din[TOK_SAMPLE_RATE_LSB +: 32] = spec_sample_rate_hz;
        token_din[TOK_CHAN_SPLIT_LSB +: 32] = chan_split;
        token_din[TOK_SRC_MAC_LSB +: 48] = src_mac;
        token_din[TOK_SRC_IP_LSB +: 32] = src_ip;
        token_din[TOK_DST_MAC_LSB +: 48] = selected_dst_mac_reg;
        token_din[TOK_DST_IP_LSB +: 32] = selected_dst_ip_reg;
        token_din[TOK_SRC_PORT_LSB +: 16] = selected_src_port_reg;
        token_din[TOK_DST_PORT_LSB +: 16] = selected_dst_port_reg;
        token_din[TOK_ENDPOINT_LSB +: 8] = endpoint_id_reg;
        token_din[TOK_ROUTE_LSB +: 6] = route_id_reg;
        token_din[TOK_SYNC_GENERATION_LSB +: 64] = sync_generation;
        token_din[TOK_SYNC_OBSERVATION_LSB +: 64] = sync_observation_tag;
        token_din[TOK_SYNC_METADATA_LSB +: 64] = sync_metadata;
        token_din[TOK_SYNC_STATUS_LSB +: 64] = sync_status;
    end

    always_comb begin
        s_axis_tready = 1'b0;
        case (s_state)
            S_IDLE: begin
                if (enable) begin
                    if (route_ok_comb) begin
                        s_axis_tready = route_stage_ready;
                    end else begin
                        s_axis_tready = drop_on_route_miss;
                    end
                end
            end
            S_CAPTURE: begin
                s_axis_tready = enable &&
                                wr_permission &&
                                !data_fifo_full && !data_nearly_full &&
                                (!final_capture_beat || !token_fifo_full);
            end
            S_DROP: begin
                s_axis_tready = enable;
            end
            default: begin
            end
        endcase
        if(!wr_permission || (compress && (occupied[reserved_bank] || fault)))s_axis_tready=1'b0;
    end

    always_comb begin
        data_wr_en = s_fire && ((s_state == S_CAPTURE) ||
                               ((s_state == S_IDLE) && route_ok_comb));
        token_wr_en = data_wr_en && final_capture_beat;
    end

    always_ff @(posedge s_clk or negedge s_rst_n) begin
        if (!s_rst_n) begin
            s_state <= S_IDLE;
            capture_idx <= 16'd0;
            drop_remaining <= 16'd0;
            seq_no <= 32'd0;
            frame_id <= 64'd0;
            packet_sample0 <= 64'd0;
            packet_correction <= 256'd0;
            packet_independent <= 512'd0;
            packet_chan0 <= 32'd0;
            packet_chan_count <= 16'd0;
            packet_time_count <= 16'd0;
            packet_count <= 32'd0;
            udp_byte_count <= 32'd0;
            frame_built_count <= 32'd0;
            frame_byte_count <= 32'd0;
            frame_dropped_count <= 32'd0;
            route_miss_count <= 32'd0;
            route_error_count <= 32'd0;
            seq_no_debug <= 32'd0;
            sample0_debug <= 64'd0;
            frame_id_debug <= 64'd0;
            chan0_debug <= 32'd0;
            selected_endpoint_id <= 8'd0;
            selected_route_id <= 6'd0;
            selected_route_is_time <= 1'b0;
            route_id_reg <= 6'd0;
            endpoint_id_reg <= 8'd0;
            route_miss_reg <= 1'b0;
            route_error_reg <= 1'b0;
            drop_counted <= 1'b0;
            selected_dst_mac_reg <= 48'd0;
            selected_dst_ip_reg <= 32'd0;
            selected_src_port_reg <= 16'd0;
            selected_dst_port_reg <= 16'd0;
            spec_hit_counts <= {N_SPEC_ROUTES*32{1'b0}};
            backpressure_cycles <= 32'd0;
        end else if (s_clear || fifo_rst) begin
            s_state <= S_IDLE;
            capture_idx <= 16'd0;
            drop_remaining <= 16'd0;
            seq_no <= 32'd0;
            frame_id <= 64'd0;
            packet_sample0 <= 64'd0;
            packet_correction <= 256'd0;
            packet_independent <= 512'd0;
            packet_chan0 <= 32'd0;
            packet_chan_count <= 16'd0;
            packet_time_count <= 16'd0;
            packet_count <= 32'd0;
            udp_byte_count <= 32'd0;
            frame_built_count <= 32'd0;
            frame_byte_count <= 32'd0;
            frame_dropped_count <= 32'd0;
            route_miss_count <= 32'd0;
            route_error_count <= 32'd0;
            seq_no_debug <= 32'd0;
            sample0_debug <= 64'd0;
            frame_id_debug <= 64'd0;
            chan0_debug <= 32'd0;
            selected_endpoint_id <= 8'd0;
            selected_route_id <= 6'd0;
            selected_route_is_time <= 1'b0;
            route_id_reg <= 6'd0;
            endpoint_id_reg <= 8'd0;
            route_miss_reg <= 1'b0;
            route_error_reg <= 1'b0;
            drop_counted <= 1'b0;
            selected_dst_mac_reg <= 48'd0;
            selected_dst_ip_reg <= 32'd0;
            selected_src_port_reg <= 16'd0;
            selected_dst_port_reg <= 16'd0;
            spec_hit_counts <= {N_SPEC_ROUTES*32{1'b0}};
            backpressure_cycles <= 32'd0;
        end else begin
            if(commit_packet) begin
                packet_count<=packet_count+1;
                udp_byte_count <= udp_byte_count + UDP_PAYLOAD_BYTES32 + extension_size(outgoing[TOKEN_W-1:0]);
                frame_built_count <= frame_built_count + 32'd1;
                frame_byte_count <= frame_byte_count + FRAME_BYTES32 + extension_size(outgoing[TOKEN_W-1:0]);
                spec_hit_counts[commit_route*32 +: 32] <= spec_hit_counts[commit_route*32 +: 32] + 32'd1;
                seq_no <= seq_no + 32'd1;
                frame_id <= frame_id + 64'd1;
                seq_no_debug <= seq_no + 32'd1;
                frame_id_debug <= frame_id + 64'd1;
            end
            if (s_axis_tvalid && !s_axis_tready) begin
                backpressure_cycles <= backpressure_cycles + 32'd1;
            end
            if (s_fire) begin
                case (s_state)
                    S_IDLE: begin
                        route_id_reg <= route_id_comb;
                        endpoint_id_reg <= endpoint_id_comb;
                        route_miss_reg <= route_miss_comb;
                        route_error_reg <= route_error_comb;
                        selected_dst_mac_reg <= selected_dst_mac_comb;
                        selected_dst_ip_reg <= selected_dst_ip_comb;
                        selected_src_port_reg <= selected_src_port_comb;
                        selected_dst_port_reg <= selected_dst_port_comb;
                        packet_chan0 <= spec_chan0;
                        packet_chan_count <= spec_chan_count;
                        packet_time_count <= spec_time_count;
                        packet_sample0 <= s_axis_sample0;
                        packet_correction <= correction_extra;
                        packet_independent <= independent_extra;
                        sample0_debug <= s_axis_sample0;
                        chan0_debug <= spec_chan0;
                        if (route_ok_comb) begin

                            selected_endpoint_id <= endpoint_id_comb;
                            selected_route_id <= route_id_comb;
                            selected_route_is_time <= 1'b0;
                            capture_idx <= 16'd1;
                            s_state <= S_CAPTURE;
                        end else begin
                            drop_remaining <= PAYLOAD_BEATS16 - 16'd1;
                            drop_counted <= 1'b0;
                            s_state <= S_DROP;
                        end
                    end
                    S_CAPTURE: begin
                        packet_correction[255:224] <= packet_correction[255:224] | correction_extra[255:224] |
                            ((packet_independent!=independent_extra) ? 32'd64 : 32'd0);
                        if (final_capture_beat) begin
                            capture_idx <= 16'd0;
                            s_state <= S_IDLE;
                        end else begin
                            capture_idx <= capture_idx + 16'd1;
                        end
                    end
                    S_DROP: begin
                        if (!drop_counted) begin
                            if (route_miss_reg) begin
                                route_miss_count <= route_miss_count + 32'd1;
                            end
                            if (route_error_reg) begin
                                route_error_count <= route_error_count + 32'd1;
                            end
                            frame_dropped_count <= frame_dropped_count + 32'd1;
                            drop_counted <= 1'b1;
                        end
                        if (drop_remaining <= 16'd1) begin
                            drop_remaining <= 16'd0;
                            s_state <= S_IDLE;
                        end else begin
                            drop_remaining <= drop_remaining - 16'd1;
                        end
                    end
                    default: begin
                        s_state <= S_IDLE;
                    end
                endcase
            end
        end
    end

    assign spec_route_hit_count_vec = spec_hit_counts;

    function automatic [63:0] token_sample0(input [TOKEN_W-1:0] token);
        token_sample0 = token[TOK_SAMPLE0_LSB +: 64];
    endfunction
    function automatic [63:0] token_unix(input [TOKEN_W-1:0] token);
        token_unix = token[TOK_UNIX_LSB +: 64];
    endfunction
    function automatic [63:0] token_pps(input [TOKEN_W-1:0] token);
        token_pps = token[TOK_PPS_LSB +: 64];
    endfunction
    function automatic [63:0] token_frame_id(input [TOKEN_W-1:0] token);
        token_frame_id = token[TOK_FRAME_ID_LSB +: 64];
    endfunction
    function automatic [31:0] token_seq(input [TOKEN_W-1:0] token);
        token_seq = token[TOK_SEQ_LSB +: 32];
    endfunction
    function automatic [15:0] token_time_count(input [TOKEN_W-1:0] token);
        token_time_count = token[TOK_TIME_COUNT_LSB +: 16];
    endfunction
    function automatic [31:0] token_chan0(input [TOKEN_W-1:0] token);
        token_chan0 = token[TOK_CHAN0_LSB +: 32];
    endfunction
    function automatic [15:0] token_chan_count(input [TOKEN_W-1:0] token);
        token_chan_count = token[TOK_CHAN_COUNT_LSB +: 16];
    endfunction
    function automatic [15:0] token_board(input [TOKEN_W-1:0] token);
        token_board = token[TOK_BOARD_LSB +: 16];
    endfunction
    function automatic [15:0] token_epoch(input [TOKEN_W-1:0] token);
        token_epoch = token[TOK_EPOCH_LSB +: 16];
    endfunction
    function automatic [15:0] token_flags(input [TOKEN_W-1:0] token);
        token_flags = token[TOK_FLAGS_LSB +: 16];
    endfunction
    function automatic [15:0] token_quant(input [TOKEN_W-1:0] token);
        token_quant = token[TOK_QUANT_LSB +: 16];
    endfunction
    function automatic [31:0] token_scale_id(input [TOKEN_W-1:0] token);
        token_scale_id = token[TOK_SCALE_ID_LSB +: 32];
    endfunction
    function automatic [15:0] token_nchan(input [TOKEN_W-1:0] token);
        token_nchan = token[TOK_NCHAN_LSB +: 16];
    endfunction
    function automatic [15:0] token_taps(input [TOKEN_W-1:0] token);
        token_taps = token[TOK_TAPS_LSB +: 16];
    endfunction
    function automatic [15:0] token_fft_shift(input [TOKEN_W-1:0] token);
        token_fft_shift = token[TOK_FFT_SHIFT_LSB +: 16];
    endfunction
    function automatic [15:0] token_scale_mode(input [TOKEN_W-1:0] token);
        token_scale_mode = token[TOK_SCALE_MODE_LSB +: 16];
    endfunction
    function automatic [31:0] token_status(input [TOKEN_W-1:0] token);
        token_status = token[TOK_STATUS_LSB +: 32];
    endfunction
    function automatic [31:0] token_sample_rate(input [TOKEN_W-1:0] token);
        token_sample_rate = token[TOK_SAMPLE_RATE_LSB +: 32];
    endfunction
    function automatic [31:0] token_chan_split(input [TOKEN_W-1:0] token);
        token_chan_split = token[TOK_CHAN_SPLIT_LSB +: 32];
    endfunction
    function automatic [47:0] token_src_mac(input [TOKEN_W-1:0] token);
        token_src_mac = token[TOK_SRC_MAC_LSB +: 48];
    endfunction
    function automatic [31:0] token_src_ip(input [TOKEN_W-1:0] token);
        token_src_ip = token[TOK_SRC_IP_LSB +: 32];
    endfunction
    function automatic [47:0] token_dst_mac(input [TOKEN_W-1:0] token);
        token_dst_mac = token[TOK_DST_MAC_LSB +: 48];
    endfunction
    function automatic [31:0] token_dst_ip(input [TOKEN_W-1:0] token);
        token_dst_ip = token[TOK_DST_IP_LSB +: 32];
    endfunction
    function automatic [15:0] token_src_port(input [TOKEN_W-1:0] token);
        token_src_port = token[TOK_SRC_PORT_LSB +: 16];
    endfunction
    function automatic [15:0] token_dst_port(input [TOKEN_W-1:0] token);
        token_dst_port = token[TOK_DST_PORT_LSB +: 16];
    endfunction
    function automatic [63:0] token_sync_generation(input [TOKEN_W-1:0] token);
        token_sync_generation = token[TOK_SYNC_GENERATION_LSB +: 64];
    endfunction
    function automatic [63:0] token_sync_observation(input [TOKEN_W-1:0] token);
        token_sync_observation = token[TOK_SYNC_OBSERVATION_LSB +: 64];
    endfunction
    function automatic [63:0] token_sync_metadata(input [TOKEN_W-1:0] token);
        token_sync_metadata = token[TOK_SYNC_METADATA_LSB +: 64];
    endfunction
    function automatic [63:0] token_sync_status(input [TOKEN_W-1:0] token);
        token_sync_status = token[TOK_SYNC_STATUS_LSB +: 64];
    endfunction

    function automatic [15:0] fold_checksum(input [31:0] sum_in);
        reg [31:0] sum_folded;
        begin
            sum_folded = sum_in;
            sum_folded = (sum_folded & 32'h0000_ffff) + (sum_folded >> 16);
            sum_folded = (sum_folded & 32'h0000_ffff) + (sum_folded >> 16);
            fold_checksum = ~sum_folded[15:0];
        end
    endfunction

    function automatic [31:0] ipv4_checksum_sum(
        input [15:0] total_len,
        input [15:0] ident,
        input [31:0] src_ip_value,
        input [31:0] dst_ip_value
    );
        reg [16:0] length_pair,src_pair,dst_pair;
        reg [17:0] left_sum,right_sum;
        reg [18:0] sum;
        begin
            // Six variable 16-bit words plus the three fixed IPv4 words.
            // A balanced, explicitly widened tree avoids serial 32-bit sums.
            length_pair={1'b0,total_len}+{1'b0,ident};
            src_pair={1'b0,src_ip_value[31:16]}+{1'b0,src_ip_value[15:0]};
            dst_pair={1'b0,dst_ip_value[31:16]}+{1'b0,dst_ip_value[15:0]};
            left_sum={1'b0,length_pair}+{1'b0,src_pair};
            right_sum={1'b0,dst_pair}+18'h0c511;
            sum={1'b0,left_sum}+{1'b0,right_sum};
            ipv4_checksum_sum={13'd0,sum};
        end
    endfunction

    function automatic [15:0] block_count_from_pow2_chan_count(
        input [15:0] nchan_value,
        input [15:0] chan_count_value
    );
        begin
            case (chan_count_value)
                16'd1:    block_count_from_pow2_chan_count = nchan_value;
                16'd2:    block_count_from_pow2_chan_count = (nchan_value[0] == 1'b0) ? {1'b0, nchan_value[15:1]} : 16'd0;
                16'd4:    block_count_from_pow2_chan_count = (nchan_value[1:0] == 2'd0) ? {2'd0, nchan_value[15:2]} : 16'd0;
                16'd8:    block_count_from_pow2_chan_count = (nchan_value[2:0] == 3'd0) ? {3'd0, nchan_value[15:3]} : 16'd0;
                16'd16:   block_count_from_pow2_chan_count = (nchan_value[3:0] == 4'd0) ? {4'd0, nchan_value[15:4]} : 16'd0;
                16'd32:   block_count_from_pow2_chan_count = (nchan_value[4:0] == 5'd0) ? {5'd0, nchan_value[15:5]} : 16'd0;
                16'd64:   block_count_from_pow2_chan_count = (nchan_value[5:0] == 6'd0) ? {6'd0, nchan_value[15:6]} : 16'd0;
                16'd128:  block_count_from_pow2_chan_count = (nchan_value[6:0] == 7'd0) ? {7'd0, nchan_value[15:7]} : 16'd0;
                16'd256:  block_count_from_pow2_chan_count = (nchan_value[7:0] == 8'd0) ? {8'd0, nchan_value[15:8]} : 16'd0;
                16'd512:  block_count_from_pow2_chan_count = (nchan_value[8:0] == 9'd0) ? {9'd0, nchan_value[15:9]} : 16'd0;
                16'd1024: block_count_from_pow2_chan_count = (nchan_value[9:0] == 10'd0) ? {10'd0, nchan_value[15:10]} : 16'd0;
                16'd2048: block_count_from_pow2_chan_count = (nchan_value[10:0] == 11'd0) ? {11'd0, nchan_value[15:11]} : 16'd0;
                16'd4096: block_count_from_pow2_chan_count = (nchan_value[11:0] == 12'd0) ? {12'd0, nchan_value[15:12]} : 16'd0;
                default:  block_count_from_pow2_chan_count = 16'd0;
            endcase
        end
    endfunction

    function automatic [15:0] block_index_from_pow2_chan_count(
        input [31:0] chan0_value,
        input [15:0] chan_count_value
    );
        begin
            case (chan_count_value)
                16'd1:    block_index_from_pow2_chan_count = chan0_value[15:0];
                16'd2:    block_index_from_pow2_chan_count = (chan0_value[0] == 1'b0) ? chan0_value[16:1] : 16'd0;
                16'd4:    block_index_from_pow2_chan_count = (chan0_value[1:0] == 2'd0) ? chan0_value[17:2] : 16'd0;
                16'd8:    block_index_from_pow2_chan_count = (chan0_value[2:0] == 3'd0) ? chan0_value[18:3] : 16'd0;
                16'd16:   block_index_from_pow2_chan_count = (chan0_value[3:0] == 4'd0) ? chan0_value[19:4] : 16'd0;
                16'd32:   block_index_from_pow2_chan_count = (chan0_value[4:0] == 5'd0) ? chan0_value[20:5] : 16'd0;
                16'd64:   block_index_from_pow2_chan_count = (chan0_value[5:0] == 6'd0) ? chan0_value[21:6] : 16'd0;
                16'd128:  block_index_from_pow2_chan_count = (chan0_value[6:0] == 7'd0) ? chan0_value[22:7] : 16'd0;
                16'd256:  block_index_from_pow2_chan_count = (chan0_value[7:0] == 8'd0) ? chan0_value[23:8] : 16'd0;
                16'd512:  block_index_from_pow2_chan_count = (chan0_value[8:0] == 9'd0) ? chan0_value[24:9] : 16'd0;
                16'd1024: block_index_from_pow2_chan_count = (chan0_value[9:0] == 10'd0) ? chan0_value[25:10] : 16'd0;
                16'd2048: block_index_from_pow2_chan_count = (chan0_value[10:0] == 11'd0) ? chan0_value[26:11] : 16'd0;
                16'd4096: block_index_from_pow2_chan_count = (chan0_value[11:0] == 12'd0) ? chan0_value[27:12] : 16'd0;
                default:  block_index_from_pow2_chan_count = 16'd0;
            endcase
        end
    endfunction

    function automatic [15:0] token_block_count(input [TOKEN_W-1:0] token);
        begin
            token_block_count = block_count_from_pow2_chan_count(token_nchan(token), token_chan_count(token));
        end
    endfunction

    function automatic [15:0] token_block_index(input [TOKEN_W-1:0] token);
        begin
            token_block_index = block_index_from_pow2_chan_count(token_chan0(token), token_chan_count(token));
        end
    endfunction

    function automatic [63:0] t510_word_from_token(
        input [TOKEN_W-1:0] token,
        input integer idx
    );
        reg [2111:0] padded;
        begin
            padded='0;padded[TOKEN_W-1:0]=token;
            case (idx)
                0:  t510_word_from_token = {T510_MAGIC,
                    16'd7,
                    T510_HEADER_BYTES16+extension_size(token)};
                1:  t510_word_from_token = {token_board(token), STREAM_SPEC, token_epoch(token), token_flags(token)};
                2:  t510_word_from_token = token_unix(token);
                3:  t510_word_from_token = token_pps(token);
                4:  t510_word_from_token = token_sample0(token);
                5:  t510_word_from_token = token_frame_id(token);
                6:  t510_word_from_token = {token_seq(token), token_chan0(token)};
                7:  t510_word_from_token = {token_chan_count(token), token_time_count(token), LOCAL_NINPUT, token_quant(token)};
                8:  t510_word_from_token = {token_scale_id(token), PAYLOAD_BYTES32};
                9:  t510_word_from_token = {PRODUCT_FENGINE_IQ16 + {14'd0,token[825:824]}, token_nchan(token), token_block_index(token), token_block_count(token)};
                10: t510_word_from_token = {token_taps(token), token_fft_shift(token), token_status(token)};
                11: t510_word_from_token = {token_sample_rate(token), token_scale_mode(token), token[823:816], 7'd0, (token_chan0(token) >= token_chan_split(token))};
                12: t510_word_from_token = token_sync_generation(token);
                13: t510_word_from_token = token_sync_observation(token);
                14: t510_word_from_token = token_sync_metadata(token);
                15: t510_word_from_token = token_sync_status(token);
                16: t510_word_from_token = token[1088+:64];
                17: t510_word_from_token = token[1152+:64];
                18: t510_word_from_token = token[1216+:64];
                19: t510_word_from_token = {token[1280+:32],token[1312+:32]};
                20: t510_word_from_token = token[1344+:64];
                21: t510_word_from_token = token[1408+:64];
                22: t510_word_from_token = token[1472+:64];
                23: t510_word_from_token = token[1536+:64];
                24: t510_word_from_token = padded[1600+:64];
                25: t510_word_from_token = padded[1664+:64];
                26: t510_word_from_token = padded[1728+:64];
                27: t510_word_from_token = padded[1792+:64];
                28: t510_word_from_token = padded[1856+:64];
                29: t510_word_from_token = padded[1920+:64];
                30: t510_word_from_token = padded[1984+:64];
                31: t510_word_from_token = padded[2048+:64];
                default: t510_word_from_token = 64'd0;
            endcase
        end
    endfunction

    function automatic [7:0] frame_header_byte(
        input [TOKEN_W-1:0] token,
        input [15:0] ip_sum,
        input integer abs_idx
    );
        integer rel;
        integer word_idx;
        integer byte_idx;
        reg [15:0] ip_size, udp_size;
        reg [63:0] hdr_word;
        reg [31:0] seq_value;
        reg [31:0] src_ip_value;
        reg [31:0] dst_ip_value;
        reg [47:0] src_mac_value;
        reg [47:0] dst_mac_value;
        reg [15:0] src_port_value;
        reg [15:0] dst_port_value;
        begin
            ip_size=IPV4_TOTAL16+extension_size(token);
            udp_size=UDP_LEN16+extension_size(token);
            frame_header_byte = 8'd0;
            seq_value = token_seq(token);
            src_ip_value = token_src_ip(token);
            dst_ip_value = token_dst_ip(token);
            src_mac_value = token_src_mac(token);
            dst_mac_value = token_dst_mac(token);
            src_port_value = token_src_port(token);
            dst_port_value = token_dst_port(token);
            if (abs_idx < 6) begin
                frame_header_byte = dst_mac_value[(5 - abs_idx)*8 +: 8];
            end else if (abs_idx < 12) begin
                rel = abs_idx - 6;
                frame_header_byte = src_mac_value[(5 - rel)*8 +: 8];
            end else if (abs_idx == 12) begin
                frame_header_byte = 8'h08;
            end else if (abs_idx == 13) begin
                frame_header_byte = 8'h00;
            end else if (abs_idx < ETH_UDP_PAYLOAD_OFF) begin
                rel = abs_idx - ETH_HEADER_BYTES;
                case (rel)
                    0:  frame_header_byte = 8'h45;
                    1:  frame_header_byte = 8'h00;
                    2:  frame_header_byte = ip_size[15:8];
                    3:  frame_header_byte = ip_size[7:0];
                    4:  frame_header_byte = seq_value[15:8];
                    5:  frame_header_byte = seq_value[7:0];
                    6:  frame_header_byte = 8'h40;
                    7:  frame_header_byte = 8'h00;
                    8:  frame_header_byte = 8'h40;
                    9:  frame_header_byte = 8'h11;
                    10: frame_header_byte = ip_sum[15:8];
                    11: frame_header_byte = ip_sum[7:0];
                    12: frame_header_byte = src_ip_value[31:24];
                    13: frame_header_byte = src_ip_value[23:16];
                    14: frame_header_byte = src_ip_value[15:8];
                    15: frame_header_byte = src_ip_value[7:0];
                    16: frame_header_byte = dst_ip_value[31:24];
                    17: frame_header_byte = dst_ip_value[23:16];
                    18: frame_header_byte = dst_ip_value[15:8];
                    19: frame_header_byte = dst_ip_value[7:0];
                    20: frame_header_byte = src_port_value[15:8];
                    21: frame_header_byte = src_port_value[7:0];
                    22: frame_header_byte = dst_port_value[15:8];
                    23: frame_header_byte = dst_port_value[7:0];
                    24: frame_header_byte = udp_size[15:8];
                    25: frame_header_byte = udp_size[7:0];
                    26: frame_header_byte = 8'h00;
                    27: frame_header_byte = 8'h00;
                    default: frame_header_byte = 8'd0;
                endcase
            end else if (abs_idx < SAMPLE_PAYLOAD_OFF) begin
                rel = abs_idx - ETH_UDP_PAYLOAD_OFF;
                word_idx = rel / 8;
                byte_idx = rel % 8;
                hdr_word = t510_word_from_token(token, word_idx);
                frame_header_byte = hdr_word[byte_idx*8 +: 8];
            end
        end
    endfunction

    function automatic [511:0] build_header_beat(
        input [TOKEN_W-1:0] token,
        input [15:0] ip_sum,
        input integer beat_idx
    );
        integer byte_i;
        integer abs_idx;
        begin
            build_header_beat = 512'd0;
            for (byte_i = 0; byte_i < 64; byte_i = byte_i + 1) begin
                abs_idx = beat_idx * 64 + byte_i;
                build_header_beat[byte_i*8 +: 8] = frame_header_byte(token, ip_sum, abs_idx);
            end
        end
    endfunction

    function automatic [PAYLOAD_A_BITS-1:0] payload_seg_a(input [1023:0] payload);
        begin
            payload_seg_a = payload[0 +: PAYLOAD_A_BITS];
        end
    endfunction

    function automatic [511:0] payload_seg_b(input [1023:0] payload);
        begin
            payload_seg_b = payload[PAYLOAD_A_BITS +: 512];
        end
    endfunction

    function automatic [PREFIX_BITS-1:0] payload_seg_c(input [1023:0] payload);
        begin
            payload_seg_c = payload[PAYLOAD_A_BITS+512 +: PREFIX_BITS];
        end
    endfunction

    function automatic [511:0] insert_payload_first(
        input [511:0] prefix,
        input [PAYLOAD_A_BITS-1:0] payload_a
    );
        begin
            insert_payload_first = prefix;
            insert_payload_first[PREFIX_BITS +: PAYLOAD_A_BITS] = payload_a;
        end
    endfunction

    function automatic [511:0] payload_cross_window(
        input [PREFIX_BITS-1:0] current_payload_c,
        input [PAYLOAD_A_BITS-1:0] next_payload_a
    );
        begin
            payload_cross_window = 512'd0;
            payload_cross_window[0 +: PREFIX_BITS] = current_payload_c;
            payload_cross_window[PREFIX_BITS +: PAYLOAD_A_BITS] = next_payload_a;
        end
    endfunction

    function automatic should_shift_after(input [7:0] beat_idx);
        begin
            should_shift_after = (beat_idx >= FIRST_PAYLOAD_BEAT + 2) &&
                (beat_idx[0] == (FIRST_PAYLOAD_BEAT % 2));
        end
    endfunction

    // Decode ownership ahead of the data mux. This state advances with the
    // very same accepted beat as m_out_beat, and freezes under backpressure.
    always_ff @(posedge m_clk)
        if(m_reset || m_state==M_IDLE)beat_select<=BEAT_SELECT_W'(1);
        else if(m_load_beat && !m_send_last)
            beat_select<={beat_select[BEAT_SELECT_W-2],
                         beat_select[BEAT_SELECT_W-3]|beat_select[BEAT_SELECT_W-1],
                         beat_select[BEAT_SELECT_W-4:0],1'b0};
    wire [511:0] payload_prefix = hdr_beat4_prefix_reg;
    wire [511:0] first_payload=payload_sel ?
        insert_payload_first(payload_prefix,payload_a1) :
        insert_payload_first(payload_prefix,payload_a0);
    wire [511:0] even_payload=payload_sel ? payload_b1 : payload_b0;
    wire [511:0] odd_payload=payload_sel ?
        payload_cross_window(payload_c1,payload_a0) : payload_cross_window(payload_c0,payload_a1);
    always_comb begin
        next_out_tdata=({512{beat_select[0]}}&hdr_beat0_reg) |
                       ({512{beat_select[1]}}&hdr_beat1_reg) |
                       ({512{beat_select[2]}}&hdr_beat2_reg) |
                       ({512{beat_select[3]}}&hdr_beat3_prefix_reg) |
                       ({512{beat_select[FIRST_PAYLOAD_BEAT]}}&first_payload) |
                       ({512{beat_select[FIRST_PAYLOAD_BEAT+1]}}&even_payload) |
                       ({512{beat_select[FIRST_PAYLOAD_BEAT+2]}}&odd_payload);
    end
`ifndef SYNTHESIS
    always @(posedge m_clk)if(!m_reset && m_send_active)begin
        if(beat_select !== (m_out_beat<=FIRST_PAYLOAD_BEAT ? (BEAT_SELECT_W'(1)<<m_out_beat) :
            (BEAT_SELECT_W'(1) << ((m_out_beat[0] == (FIRST_PAYLOAD_BEAT % 2)) ?
                FIRST_PAYLOAD_BEAT+2 : FIRST_PAYLOAD_BEAT+1))))
            $fatal(1,"SPEC beat decoder lost counter alignment");
    end
`endif

    // Header bytes are a wiring-only view of the held token/checksum. Sample
    // every clock: LOAD1 still gives the checksum a complete register stage
    // before SEND, without distributing a reset/state decode to every CE pin.
    // Unqualified values during reset/preparation are never transmitted.
    always_ff @(posedge m_clk) begin
        hdr_beat0_reg <= build_header_beat(token_reg, token_ip_checksum, 0);
        hdr_beat1_reg <= build_header_beat(token_reg, token_ip_checksum, 1);
        hdr_beat2_reg <= build_header_beat(token_reg, token_ip_checksum, 2);
        hdr_beat3_prefix_reg <= build_header_beat(token_reg, token_ip_checksum, 3);
        hdr_beat4_prefix_reg <= build_header_beat(token_reg, token_ip_checksum, 4);
    end

    packet_token_register #(.WIDTH(TOKEN_W)) token_storage(
        .clk(m_clk),.capture(token_rd_en),.input_data(token_fifo_dout),
        .stage_data(token_stage),.held_data(token_reg));

    always_ff @(posedge m_clk) begin
        if (m_reset) begin
            data_prefetch_valid <= 1'b0;
        end else begin
            if (data_prefetch_pop) begin
                data_prefetch_valid <= 1'b0;
            end
            if (data_rd_en) begin
                data_prefetch_valid <= 1'b1;
            end
        end
    end

    always_ff @(posedge m_clk) begin
        if (data_rd_en) begin
            data_prefetch <= data_fifo_dout;
        end
    end

    wire payload_shift=m_load_beat && !m_send_last && should_shift_after(m_out_beat);
    wire payload_load0=!m_reset && ((m_state==M_IDLE && !token_fifo_empty && data_prefetch_valid && rd_permission) ||
        (payload_shift && !payload_sel));
    wire payload_load1=!m_reset && ((m_state==M_LOAD1 && data_prefetch_valid) ||
        (payload_shift && payload_sel));
    // The replaced bank is first used two beats after a shift. Stage its
    // physical write by one clock; the next beat uses the other bank's B.
    // Initial loads precede payload use by the header beats. Neither case
    // adds a transport bubble or changes packet/sample timestamps.
    spec_payload_pair #(.WIDTH(DATA_W)) payload_storage(.clk(m_clk),
        .load0(payload_load0),.load1(payload_load1),.input_data(data_prefetch),
        .data0(payload0),.data1(payload1));
    always_ff @(posedge m_clk) begin
        if (m_reset) begin
            payload_base_idx <= 8'd0;
            payload_sel <= 1'b0;
        end else begin
            case (m_state)
                M_IDLE: begin
                    payload_base_idx <= 8'd0;
                    if (!token_fifo_empty && data_prefetch_valid && rd_permission) begin
                        payload_sel <= 1'b0;
                    end
                end
                M_SEND: begin
                    if (m_load_beat && !m_send_last && should_shift_after(m_out_beat)) begin
                        payload_base_idx <= payload_base_idx + 8'd1;
                        if (payload_sel) begin
                            // The final cross-window beat keeps only its current
                            // C bytes. Unkept bytes need no data reset;
                            // FIFO consumption remains gated by prefetch need.
                            payload_sel <= 1'b0;
                        end else begin
                            payload_sel <= 1'b1;
                        end
                    end
                end
                default: begin
                end
            endcase
        end
    end

    always_ff @(posedge m_clk) begin
        if (m_reset) begin
            m_state <= M_IDLE;
            token_ip_sum <= 32'd0;
            token_ip_checksum <= 16'd0;
            m_out_beat <= 8'd0;
            out_tvalid <= 1'b0;
            out_tlast <= 1'b0;
            output_frame_count <= 32'd0;
        end else begin
            if (m_fire && out_tlast) begin
                output_frame_count <= output_frame_count + 32'd1;
            end

            if (m_fire && !m_load_beat) begin
                out_tvalid <= 1'b0;
            end

            case (m_state)
                M_IDLE: begin
                    m_out_beat <= 8'd0;
                    if (!token_fifo_empty && data_prefetch_valid && rd_permission) begin
                        m_state <= M_SUM;
                    end
                end
                M_SUM: begin
                    token_ip_sum <= ipv4_checksum_sum(
                        IPV4_TOTAL16+extension_size(token_stage),
                        token_stage[TOK_SEQ_LSB +: 16],
                        token_stage[TOK_SRC_IP_LSB +: 32],
                        token_stage[TOK_DST_IP_LSB +: 32]
                    );
                    m_state <= M_FOLD;
                end
                M_FOLD: begin
                    token_ip_checksum <= fold_checksum(token_ip_sum);
                    m_state <= M_LOAD1;
                end
                M_LOAD1: begin
                    if (data_prefetch_valid) begin
                        m_state <= M_SEND;
                    end
                end
                M_SEND: begin
                    if (m_load_beat) begin
                        out_tdata <= next_out_tdata;
                        out_tkeep <= m_send_last ? ((64'h1 << FRAME_TAIL_BYTES) - 64'h1) : 64'hffff_ffff_ffff_ffff;
                        out_tlast <= m_send_last;
                        out_tvalid <= 1'b1;
                        if (m_send_last) begin
                            m_state <= M_IDLE;
                        end else begin
                            m_out_beat <= m_out_beat + 8'd1;
                        end
                    end
                end
                default: begin
                    m_state <= M_IDLE;
                    out_tvalid <= 1'b0;
                end
            endcase
        end
    end

    always_ff @(posedge m_clk) begin
        data_rd_en <= !m_reset && data_rd_request;
    end

    always_comb begin
        token_rd_en = 1'b0;
        data_prefetch_pop = 1'b0;
        if (!m_reset) begin
            if (m_state == M_IDLE && !token_fifo_empty && data_prefetch_valid && rd_permission) begin
                token_rd_en = 1'b1;
                data_prefetch_pop = 1'b1;
            end else if (m_state == M_LOAD1 && data_prefetch_valid) begin
                data_prefetch_pop = 1'b1;
            end else if (m_load_beat && !m_send_last && should_shift_after(m_out_beat) && m_shift_needs_prefetch) begin
                data_prefetch_pop = 1'b1;
            end
        end
    end

    axis512_register_slice #(
        .DATA_W(512),
        .KEEP_W(64),
        .DEPTH(2),.COUNT_W(2)
    ) u_output_slice (
        .clk(m_clk),
        .rst_n(m_rst_n),
        .clear(m_reset),
        .s_axis_tdata(out_tdata),
        .s_axis_tkeep(out_tkeep),
        .s_axis_tvalid(out_tvalid),
        .s_axis_tlast(out_tlast),
        .s_axis_tready(out_axis_tready),
        .m_axis_tdata(m_axis_tdata),
        .m_axis_tkeep(m_axis_tkeep),
        .m_axis_tvalid(m_axis_tvalid),
        .m_axis_tlast(m_axis_tlast),
        .m_axis_tready(m_axis_tready)
    );

    xpm_fifo_async #(
        .CASCADE_HEIGHT(1),
        .CDC_SYNC_STAGES(2),
        .DOUT_RESET_VALUE("0"),
        .ECC_MODE("no_ecc"),
        .FIFO_MEMORY_TYPE("block"),
        .FIFO_READ_LATENCY(1),
        .FIFO_WRITE_DEPTH(DATA_FIFO_DEPTH),
        .FULL_RESET_VALUE(0),
        .PROG_EMPTY_THRESH(10),
        .PROG_FULL_THRESH(DATA_FIFO_DEPTH - 10),
        .RD_DATA_COUNT_WIDTH(DATA_COUNT_W),
        .READ_DATA_WIDTH(DATA_W),
        .READ_MODE("fwft"),
        .RELATED_CLOCKS(0),
        .SIM_ASSERT_CHK(0),
        .USE_ADV_FEATURES("0707"),
        .WAKEUP_TIME(0),
        .WRITE_DATA_WIDTH(DATA_W),
        .WR_DATA_COUNT_WIDTH(DATA_COUNT_W)
    ) u_data_fifo (
        .almost_empty(),
        .almost_full(),
        .data_valid(),
        .dbiterr(),
        .dout(data_fifo_dout),
        .empty(data_fifo_empty),
        .full(data_fifo_full),
        .overflow(),
        .prog_empty(),
        .prog_full(data_nearly_full),
        .rd_data_count(data_rd_data_count),
        .rd_rst_busy(data_rd_rst_busy),
        .sbiterr(),
        .underflow(),
        .wr_ack(),
        .wr_data_count(data_wr_data_count),
        .wr_rst_busy(data_wr_rst_busy),
        .din(compress ? agg_data : s_axis_tdata),
        .injectdbiterr(1'b0),
        .injectsbiterr(1'b0),
        .rd_clk(m_clk),
        .rd_en(data_rd_en),
        .rst(fifo_rst),
        .sleep(1'b0),
        .wr_clk(s_clk),
        .wr_en(compress ? agg_write : data_wr_en)
    );

    xpm_fifo_async #(
        .CASCADE_HEIGHT(1),
        .CDC_SYNC_STAGES(2),
        .DOUT_RESET_VALUE("0"),
        .ECC_MODE("no_ecc"),
        .FIFO_MEMORY_TYPE("block"),
        .FIFO_READ_LATENCY(1),
        .FIFO_WRITE_DEPTH(TOKEN_FIFO_DEPTH),
        .FULL_RESET_VALUE(0),
        .PROG_EMPTY_THRESH(5),
        .PROG_FULL_THRESH(TOKEN_FIFO_DEPTH - 5),
        .RD_DATA_COUNT_WIDTH(TOKEN_COUNT_W),
        .READ_DATA_WIDTH(TOKEN_W),
        .READ_MODE("fwft"),
        .RELATED_CLOCKS(0),
        .SIM_ASSERT_CHK(0),
        .USE_ADV_FEATURES("0707"),
        .WAKEUP_TIME(0),
        .WRITE_DATA_WIDTH(TOKEN_W),
        .WR_DATA_COUNT_WIDTH(TOKEN_COUNT_W)
    ) u_token_fifo (
        .almost_empty(),
        .almost_full(),
        .data_valid(),
        .dbiterr(),
        .dout(token_fifo_dout),
        .empty(token_fifo_empty),
        .full(token_fifo_full),
        .overflow(),
        .prog_empty(),
        .prog_full(),
        .rd_data_count(token_rd_data_count),
        .rd_rst_busy(token_rd_rst_busy),
        .sbiterr(),
        .underflow(),
        .wr_ack(),
        .wr_data_count(token_wr_data_count),
        .wr_rst_busy(token_wr_rst_busy),
        .din(outgoing[TOKEN_W-1:0]),
        .injectdbiterr(1'b0),
        .injectsbiterr(1'b0),
        .rd_clk(m_clk),
        .rd_en(token_rd_en),
        .rst(fifo_rst),
        .sleep(1'b0),
        .wr_clk(s_clk),
        .wr_en(commit_packet)
    );

endmodule

// Capture token ownership with local registered enables; SUM uses stage_data
// while the held token commits on that same edge. No extra packet clock.
module packet_token_register #(parameter integer WIDTH=1600,BANK_W=64)(
    input wire clk,capture,
    input wire [WIDTH-1:0] input_data,
    output wire [WIDTH-1:0] stage_data,held_data
);
    genvar bank;
    generate for(bank=0;bank<(WIDTH+BANK_W-1)/BANK_W;bank=bank+1)begin: token_bank
        localparam integer W=(WIDTH-bank*BANK_W<BANK_W)?WIDTH-bank*BANK_W:BANK_W;
        (* DONT_TOUCH="true" *) logic pending=0;
        logic [W-1:0] stage,held;
        always_ff @(posedge clk)begin
            pending<=capture;
            stage<=input_data[bank*BANK_W+:W];
            if(pending)held<=stage;
        end
        assign stage_data[bank*BANK_W+:W]=stage;
        assign held_data[bank*BANK_W+:W]=held;
    end endgenerate
endmodule

// Bank-local write decisions remove the downstream FIFO occupancy decode
// from the wide payload CE. The data stage aligns with the delayed decision.
module spec_payload_pair #(parameter integer WIDTH=1024,BANK_W=64)(
    input wire clk,load0,load1,
    input wire [WIDTH-1:0] input_data,
    output wire [WIDTH-1:0] data0,data1
);
    genvar b;
    generate for(b=0;b<(WIDTH+BANK_W-1)/BANK_W;b=b+1) begin: bank
        localparam integer W=(WIDTH-b*BANK_W<BANK_W) ? WIDTH-b*BANK_W : BANK_W;
        (* DONT_TOUCH="true" *) logic pending0=0,pending1=0;
        logic [W-1:0] stage_data,word0,word1;
        always_ff @(posedge clk) begin
            pending0<=load0;pending1<=load1;
            stage_data<=input_data[b*BANK_W+:W];
            if(pending0) word0<=stage_data;
            if(pending1) word1<=stage_data;
        end
        assign data0[b*BANK_W+:W]=word0;assign data1[b*BANK_W+:W]=word1;
    end endgenerate
endmodule
`default_nettype wire

// 4 channels x 8 ADC x I,Q. Carry one guard bit through the barrel shift.
// For signed x, floor(x/2^s) plus the guard bit rounds ties toward +infinity.
// Use the magnitude instead to round both signs symmetrically.
module spec_quant_lane(
    input wire clk, input wire [15:0] x, input wire [3:0] shift,
    input wire iq4, output logic [7:0] y, output logic clipped
);
    logic sign0,sign1,sign2;
    logic [15:0] magnitude,rounded;
    logic [16:0] shifted;
    logic [3:0] amount;
    wire [15:0] limit = iq4 ? (sign2 ? 16'd8 : 16'd7) : (sign2 ? 16'd128 : 16'd127);
    wire [7:0] limited = rounded>limit ? limit[7:0] : rounded[7:0];
    always_ff @(posedge clk) begin
        magnitude <= x[15] ? -x : x;
        amount <= shift;
        sign0 <= x[15];
        shifted <= {magnitude,1'b0} >> amount;
        sign1 <= sign0;
        rounded <= shifted[16:1] + shifted[0];
        sign2 <= sign1;
        clipped <= rounded>limit;
        y <= sign2 ? -limited : limited;
    end
endmodule

module spec_quant_pack(
    input wire clk, clear, new_observation, valid, last, iq4,
    input wire [31:0] shifts, input wire [1023:0] samples,
    output wire [1023:0] word_out, output wire emit, finish,
    output wire [7:0] mask, output wire [511:0] counts
);
    wire [511:0] bytes_out;
    wire [255:0] nibbles;
    wire [63:0] clips;
    logic [3:0] v,l;
    logic [1:0] phase;
    logic [767:0] history;
    logic [7:0] accumulated;
    wire [7:0] beat_mask;
    for(genvar i=0;i<64;i++) begin: components
        spec_quant_lane lane(clk,samples[i*16+:16],shifts[((i/2)%8)*4+:4],
                             iq4,bytes_out[i*8+:8],clips[i]);
        assign nibbles[i*4+:4]=bytes_out[i*8+:4];
    end
    for(genvar a=0;a<8;a++) begin: stats
        wire [3:0] hit;
        for(genvar b=0;b<4;b++) assign hit[b]=|clips[b*16+a*2+:2];
        assign beat_mask[a]=|hit;
        logic [63:0] count;
        wire [64:0] total={1'b0,count}+hit[0]+hit[1]+hit[2]+hit[3];
        always_ff @(posedge clk)
            if(new_observation) count<=0;
            else if(v[3] && !clear) count<=total[64] ? '1 : total[63:0];
        assign counts[a*64+:64]=count;
    end
    assign mask=accumulated | beat_mask;
    assign finish=l[3];
    assign emit=v[3] && (iq4 ? phase==3 : phase[0]);
    assign word_out=iq4 ? {nibbles,history} : {bytes_out,history[511:0]};
    always_ff @(posedge clk) begin
        if(clear) begin v<=0;l<=0;phase<=0;accumulated<=0;end
        else begin
            v<={v[2:0],valid};
            l<={l[2:0],last};
            if(v[3]) begin
                phase<=finish ? 0 : phase+1'b1;
                accumulated<=finish ? 0 : mask;
                history<=iq4 ? {nibbles,history[767:256]} : {256'd0,bytes_out};
            end
        end
    end
endmodule
