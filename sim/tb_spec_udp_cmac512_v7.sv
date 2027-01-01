`include "tb_common.svh"

module tb_spec_udp_cmac512_v7 #(parameter integer FMT=0);
    initial begin
        #1500000;
        $fatal(1,"packetizer test timeout");
    end
    logic slow_rate=0;
    wire [223:0] stats;
    integer vector_fd;
    localparam integer BYTES=8192, NT=1<<FMT, EXT=128*(NT-1);
    localparam [31:0] SHIFTS=32'hfecba980;
    wire [511:0] clips_out;
    function automatic integer expected(input integer offset);
        integer lo,x,k,r,m;
        begin
            lo=offset&255;
            x=$signed({8'(lo+1),lo[7:0]});
            k=SHIFTS[((offset/4)%8)*4+:4];
            r=((x<0 ? -x : x)+(1<<k)/2)>>>k;
            if(x<0) r=-r;
            m=FMT==1 ? 128 : 8;
            expected=r < -m ? -m : r>=m ? m-1 : r;
        end
    endfunction


    localparam integer N_ENDPOINTS = 24;
    localparam integer N_SPEC_ROUTES = 16;
    localparam integer FRAME_BEATS = 5+2*(NT-1)+BYTES/64;
    localparam integer CAPTURE_PACKETS = 16;
    localparam integer CAPTURE_BEATS = FRAME_BEATS * CAPTURE_PACKETS;
    localparam logic [63:0] SYNC_GENERATION = 64'h0123_4567_89ab_cdef;
    localparam logic [63:0] SYNC_OBSERVATION = 64'h7654_3210_fedc_ba98;
    localparam logic [63:0] SYNC_METADATA = 64'hbeef_cafe_1357_2468;
    localparam logic [63:0] SYNC_STATUS = 64'hdead_babe_8765_4321;
    localparam logic [47:0] DST_MAC = 48'h08c0_ebd5_95b2;
    localparam logic [47:0] SRC_MAC = 48'h0200_0000_0001;
    localparam logic [63:0] UNIX_SECONDS = 64'h1122_3344_5566_7788;
    localparam logic [63:0] SAMPLE0_BASE = 64'h0000_0020_0000_0000;

    logic s_clk = 1'b0;
    logic s_clock_run = 1'b1;
    logic m_clk = 1'b0;
    logic s_rst_n = 1'b0;
    logic m_rst_n = 1'b0;
    logic s_clear = 1'b0;
    logic m_clear = 1'b0;
    logic enable = 1'b1;
    logic drop_on_route_miss = 1'b1;

    logic [31:0] spec_chan0 = 32'd0;
    logic [1023:0] s_tdata = 1024'd0;
    logic [63:0] s_sample0 = SAMPLE0_BASE;
    function automatic [31:0] quality(input integer slot);
        quality = 32'h08000400 | (32'h1 << (11+slot)) | (32'h80 << (19-slot));
    endfunction
    logic s_tvalid = 1'b0;
    wire s_tready;

    wire [511:0] m_tdata;
    wire [63:0] m_tkeep;
    wire m_tvalid;
    wire m_tlast;
    logic m_tready = 1'b1;
    logic random_m_backpressure = 1'b0;
    logic force_m_stall = 1'b0;
    logic [15:0] m_ready_lfsr = 16'h1ace;
    integer m_stall_cycles = 0;

    wire [31:0] packet_count;
    wire [31:0] udp_byte_count;
    wire [31:0] frame_built_count;
    wire [31:0] frame_byte_count;
    wire [31:0] frame_dropped_count;
    wire [31:0] route_miss_count;
    wire [31:0] route_error_count;
    wire [31:0] seq_no_debug;
    wire [63:0] sample0_debug;
    wire [63:0] frame_id_debug;
    wire [31:0] chan0_debug;
    wire [7:0] selected_endpoint_id;
    wire [5:0] selected_route_id;
    wire selected_route_is_time;
    wire [N_SPEC_ROUTES*32-1:0] spec_route_hit_count_vec;
    wire [31:0] fifo_level_words;
    wire [31:0] output_frame_count;
    wire [31:0] backpressure_cycles;
    wire fifo_full;
    wire fifo_empty;

    logic [N_ENDPOINTS-1:0] endpoint_enable = {N_ENDPOINTS{1'b1}};
    logic [N_ENDPOINTS*32-1:0] endpoint_ip_vec = {N_ENDPOINTS{32'h0a00_0110}};
    logic [N_ENDPOINTS*48-1:0] endpoint_mac_vec = {N_ENDPOINTS{48'h08c0_ebd5_95b2}};
    logic [N_ENDPOINTS*16-1:0] endpoint_src_port_vec = {N_ENDPOINTS{16'd4000}};
    logic [N_ENDPOINTS*16-1:0] endpoint_dst_port_vec = {N_ENDPOINTS{16'd4300}};
    logic [N_SPEC_ROUTES-1:0] spec_route_enable = {N_SPEC_ROUTES{1'b1}};
    logic [N_SPEC_ROUTES*32-1:0] spec_route_chan0_vec = {N_SPEC_ROUTES{32'd0}};
    logic [N_SPEC_ROUTES*16-1:0] spec_route_chan_count_vec = {N_SPEC_ROUTES{16'd256}};
    logic [N_SPEC_ROUTES*8-1:0] spec_route_endpoint_vec = {N_SPEC_ROUTES{8'd8}};

    logic [511:0] captured [0:CAPTURE_BEATS-1];
    logic [63:0] captured_keep [0:CAPTURE_BEATS-1];
    logic captured_last [0:CAPTURE_BEATS-1];
    integer out_count = 0;
    integer last_count = 0;
    integer last_index = -1;
    integer input_cycle = 0;
    integer contiguous_accept_count = 0;
    integer restart_out_before = 0;
    integer restart_last_before = 0;
    integer restart_timeout = 0;

    always #5 if(s_clock_run)s_clk = ~s_clk;
    always #3 m_clk = ~m_clk;

    always_ff @(posedge m_clk) begin
        if (!m_rst_n) begin
            m_ready_lfsr <= 16'h1ace;
            m_tready <= 1'b1;
            m_stall_cycles <= 0;
        end else begin
            m_ready_lfsr <= {m_ready_lfsr[14:0], m_ready_lfsr[15] ^ m_ready_lfsr[13] ^ m_ready_lfsr[12] ^ m_ready_lfsr[10]};
            m_tready <= !force_m_stall &&
                (!random_m_backpressure || m_ready_lfsr[0] || m_ready_lfsr[1]);
            if (random_m_backpressure && m_tvalid && !m_tready) begin
                m_stall_cycles <= m_stall_cycles + 1;
            end
        end
    end

    always_ff @(posedge s_clk) begin
        if (!s_rst_n) begin
            input_cycle <= 0;
        end else begin
            input_cycle <= input_cycle + 1;
        end
    end

    function automatic [1023:0] make_payload(input integer packet_idx, input integer beat_idx);
        integer byte_idx;
        integer payload_byte_idx;
        begin
            make_payload = 1024'd0;
            for (byte_idx = 0; byte_idx < 128; byte_idx = byte_idx + 1) begin
                payload_byte_idx = ((packet_idx%16+packet_idx/16)*32) + (beat_idx * 128) + byte_idx;
                make_payload[byte_idx*8 +: 8] = payload_byte_idx[7:0];
            end
        end
    endfunction

    function automatic [7:0] frame_byte_at(input integer packet_idx, input integer abs_idx);
        integer beat_idx;
        integer byte_idx;
        begin
            beat_idx = packet_idx * FRAME_BEATS + (abs_idx / 64);
            byte_idx = abs_idx % 64;
            frame_byte_at = captured[beat_idx][byte_idx*8 +: 8];
        end
    endfunction

    task automatic check_frame_byte(input integer packet_idx, input integer abs_idx, input [7:0] expected, input string label);
        begin
            `TB_CHECK_EQ(frame_byte_at(packet_idx, abs_idx), expected, label);
        end
    endtask

    task automatic send_payload_packet(input integer packet_idx);
        integer beat_idx;
        begin
            @(negedge s_clk);
            spec_chan0 = (packet_idx%16)*256;
            for (beat_idx = 0; beat_idx < 64; beat_idx = beat_idx + 1) begin
                s_tdata = make_payload(packet_idx, beat_idx);
                s_sample0 = SAMPLE0_BASE + (packet_idx/16)*(slow_rate ? 64'd8192 : 64'd4096);
                s_tvalid = 1'b1;
                do begin
                    @(posedge s_clk);
                end while (!s_tready);
                @(negedge s_clk);
            end
            s_tvalid = 1'b0;
        end
    endtask

    task automatic send_payload_packets_contiguous(input integer groups);
        integer packet_idx;
        integer beat_idx;
        integer previous_accept_cycle;
        begin
            previous_accept_cycle = -1;
            contiguous_accept_count = 0;
            @(negedge s_clk);
            spec_chan0 = 32'd0;
            s_tdata = make_payload(0, 0);
            s_sample0 = SAMPLE0_BASE;
            while (!s_tready) begin
                @(negedge s_clk);
            end
            s_tvalid = 1'b1;
            for (packet_idx = 0; packet_idx < groups*NT*CAPTURE_PACKETS; packet_idx = packet_idx + 1) begin
                spec_chan0 = (packet_idx%16)*256;
                for (beat_idx = 0; beat_idx < 64; beat_idx = beat_idx + 1) begin
                    s_tdata = make_payload(packet_idx, beat_idx);
                    s_sample0 = SAMPLE0_BASE + (packet_idx/16)*(slow_rate ? 64'd8192 : 64'd4096);
                    do begin
                        @(posedge s_clk);
                    end while (!s_tready);
                    if (previous_accept_cycle >= 0) begin
                        `TB_CHECK_EQ(input_cycle, previous_accept_cycle + 1, "SPEC continuous payload accepts every adjacent beat including packet boundaries")
                    end
                    previous_accept_cycle = input_cycle;
                    contiguous_accept_count = contiguous_accept_count + 1;
                    @(negedge s_clk);
                end
            end
            s_tvalid = 1'b0;
        end
    endtask

    spec_udp_cmac512 #(
        .DATA_W(1024),
        .N_ENDPOINTS(N_ENDPOINTS),
        .N_SPEC_ROUTES(N_SPEC_ROUTES),
        .DATA_FIFO_DEPTH(512),
        .DATA_COUNT_W(10),
        .TOKEN_FIFO_DEPTH(64),
        .TOKEN_COUNT_W(7)
    ) dut (
        .independent_extra({64'h0000010200000001,64'hffffffffffffffff,64'd0,64'd0,64'd0,SAMPLE0_BASE,64'd7,64'd20}),
        .correction_extra({64'd44,64'd33,64'hffffffffffffffff,64'd4096,32'd1,32'h12345678,64'd4096,64'd22,(64'd7+((s_sample0-SAMPLE0_BASE)>>12))}),
        .s_clk(s_clk),
        .s_rst_n(s_rst_n),
        .s_clear(s_clear),
        .enable(enable),
        .drop_on_route_miss(drop_on_route_miss),
        .board_id(16'h00bb),
        .global_input0(16'h0000),
        .epoch_mode(16'd1),
        .packet_flags(16'h000a),
        .unix_seconds(UNIX_SECONDS),
        .pps_count(64'h0000_0000_0000_4567),
        .sync_generation(SYNC_GENERATION),
        .sync_observation_tag(SYNC_OBSERVATION),
        .sync_metadata(SYNC_METADATA),
        .sync_status(SYNC_STATUS),
        .spec_quant({FMT[1:0],SHIFTS}),.spec_clips(clips_out),.quant_mode(16'd0),
        .scale_mode(16'd2),
        .scale_id(32'h1234_5678),
        .spec_chan0(spec_chan0),
        .spec_chan_count(16'd256),
        .spec_time_count(16'd1),
        .spec_nchan(16'd4096),
        .spec_taps(16'd0),
        .spec_fft_shift(16'h00ff),
        .integrity_new_observation(1'b0),.aggregation_stats(stats),
        .spec_sample_rate_hz(slow_rate ? 32'd160_000_000 : 32'd320_000_000),
        .spec_status_flags(quality((s_sample0-SAMPLE0_BASE) >> (slow_rate ? 13 : 12))),
        .chan_split(32'd2048),
        .src_mac(SRC_MAC),
        .src_ip(32'h0a00_0101),
        .endpoint_enable(endpoint_enable),
        .endpoint_ip_vec(endpoint_ip_vec),
        .endpoint_mac_vec(endpoint_mac_vec),
        .endpoint_src_port_vec(endpoint_src_port_vec),
        .endpoint_dst_port_vec(endpoint_dst_port_vec),
        .spec_route_enable(spec_route_enable),
        .spec_route_chan0_vec(spec_route_chan0_vec),
        .spec_route_chan_count_vec(spec_route_chan_count_vec),
        .spec_route_endpoint_vec(spec_route_endpoint_vec),
        .s_axis_tdata(s_tdata),
        .s_axis_sample0(s_sample0),
        .s_axis_tvalid(s_tvalid),
        .s_axis_tready(s_tready),
        .m_clk(m_clk),
        .m_rst_n(m_rst_n),
        .m_clear(m_clear),
        .m_axis_tdata(m_tdata),
        .m_axis_tkeep(m_tkeep),
        .m_axis_tvalid(m_tvalid),
        .m_axis_tlast(m_tlast),
        .m_axis_tready(m_tready),
        .packet_count(packet_count),
        .udp_byte_count(udp_byte_count),
        .frame_built_count(frame_built_count),
        .frame_byte_count(frame_byte_count),
        .frame_dropped_count(frame_dropped_count),
        .route_miss_count(route_miss_count),
        .route_error_count(route_error_count),
        .seq_no_debug(seq_no_debug),
        .sample0_debug(sample0_debug),
        .frame_id_debug(frame_id_debug),
        .chan0_debug(chan0_debug),
        .selected_endpoint_id(selected_endpoint_id),
        .selected_route_id(selected_route_id),
        .selected_route_is_time(selected_route_is_time),
        .spec_route_hit_count_vec(spec_route_hit_count_vec),
        .fifo_level_words(fifo_level_words),
        .output_frame_count(output_frame_count),
        .backpressure_cycles(backpressure_cycles),
        .fifo_full(fifo_full),
        .fifo_empty(fifo_empty)
    );

    always_ff @(posedge m_clk) begin
        if (!m_rst_n) begin
            out_count <= 0;
            last_count <= 0;
            last_index <= -1;
        end else if (m_tvalid && m_tready) begin
            // Ethernet + IPv4 + UDP prefix is 42 bytes. Word 5 and the
            // high half of word 6 are in the second accepted CMAC beat.
            if (!slow_rate && out_count % FRAME_BEATS == 1) begin
                if (m_tdata[18*8+:64] !== 64'(last_count) ||
                    m_tdata[30*8+:32] !== last_count)
                    $fatal(1,"non-contiguous physical packet %0d",last_count);
            end
            if (out_count < CAPTURE_BEATS) begin
                captured[out_count] <= m_tdata;
                captured_keep[out_count] <= m_tkeep;
                captured_last[out_count] <= m_tlast;
            end
            if (m_tlast) begin
                last_count <= last_count + 1;
                last_index <= out_count;
            end
            out_count <= out_count + 1;
        end
    end

    integer idx;
    `include "tb_ip_checksum_vectors.svh"
    initial begin
        check_ip_checksum_vectors();
        for (idx = 0; idx < N_ENDPOINTS; idx = idx + 1) begin
            endpoint_ip_vec[idx*32 +: 32] = 32'h0a00_0110;
            endpoint_mac_vec[idx*48 +: 48] = 48'h08c0_ebd5_95b2;
            endpoint_src_port_vec[idx*16 +: 16] = 16'd4000 + idx[15:0];
            endpoint_dst_port_vec[idx*16 +: 16] = 16'd4300 + idx[15:0];
        end
        for (idx = 0; idx < N_SPEC_ROUTES; idx = idx + 1) begin
            spec_route_enable[idx] = (idx < CAPTURE_PACKETS);
            spec_route_chan0_vec[idx*32 +: 32] = (idx < CAPTURE_PACKETS) ? (idx * 32'd256) : 32'd0;
            spec_route_chan_count_vec[idx*16 +: 16] = (idx < CAPTURE_PACKETS) ? 16'd256 : 16'd0;
            spec_route_endpoint_vec[idx*8 +: 8] = 8'd8 + idx[7:0];
        end

        repeat (8) @(posedge s_clk);
        s_rst_n = 1'b1;
        m_rst_n = 1'b1;
        repeat (8) @(posedge s_clk);

        random_m_backpressure = 1'b1;
        send_payload_packets_contiguous(1);

        repeat (24000) begin
            if (last_count >= CAPTURE_PACKETS) break;
            @(posedge m_clk);
        end

        `TB_CHECK_EQ(out_count, CAPTURE_BEATS, "SPEC CMAC beat count");
        `TB_CHECK_EQ(last_index, CAPTURE_BEATS - 1, "SPEC CMAC last index");
        `TB_CHECK_EQ(captured_keep[FRAME_BEATS-1], 64'h0000_03ff_ffff_ffff, "SPEC tail tkeep");
        `TB_CHECK_EQ(captured_last[FRAME_BEATS-1], 1'b1, "SPEC first frame tlast");

        $display("validated initial SPEC8 group, fmt=%d", FMT);
        vector_fd=$fopen($sformatf("spec8-iq%0d.bin",16>>FMT),"wb");
        for(integer k=0;k<8448+EXT;k++)
            $fwrite(vector_fd,"%c",frame_byte_at(0,k+42));
        $fclose(vector_fd);
        // Exercise independent, nonzero time and sync fields on every block.
        // Checking the actual wire bytes catches overlapping internal token
        // fields even when their matching getter uses the same wrong offset.
        for (integer packet=0;packet<CAPTURE_PACKETS;packet=packet+1) begin
            for (integer byte_index=0;byte_index<6;byte_index=byte_index+1) begin
                check_frame_byte(packet,byte_index,DST_MAC[(5-byte_index)*8+:8],"SPEC destination MAC intact");
                check_frame_byte(packet,6+byte_index,SRC_MAC[(5-byte_index)*8+:8],"SPEC source MAC intact");
            end
            for (integer byte_index=0;byte_index<8;byte_index=byte_index+1) begin
                check_frame_byte(packet,58+byte_index,UNIX_SECONDS[byte_index*8+:8],"SPEC unix time intact");
                check_frame_byte(packet,138+byte_index,SYNC_GENERATION[byte_index*8+:8],"SPEC sync generation intact");
                check_frame_byte(packet,146+byte_index,SYNC_OBSERVATION[byte_index*8+:8],"SPEC sync observation intact");
                check_frame_byte(packet,154+byte_index,SYNC_METADATA[byte_index*8+:8],"SPEC sync metadata intact");
                check_frame_byte(packet,162+byte_index,SYNC_STATUS[byte_index*8+:8],"SPEC sync status intact");
                check_frame_byte(packet,170+byte_index,(64'd7>>(byte_index*8)),"SPEC all-block correction ID intact");
                check_frame_byte(packet,178+byte_index,(64'd22>>(byte_index*8)),"SPEC all-block model tag intact");
                check_frame_byte(packet,186+byte_index,(64'd4096>>(byte_index*8)),"SPEC all-block effective time intact");
                check_frame_byte(packet,194+byte_index,(64'h1234567800000001>>(byte_index*8)),"SPEC all-block CRC/validity intact");
                check_frame_byte(packet,202+byte_index,(64'd4096>>(byte_index*8)),"v5 reference time");
                check_frame_byte(packet,210+byte_index,8'hff,"v5 fixed infinity");
                check_frame_byte(packet,218+byte_index,(64'd33>>(byte_index*8)),"v5 source epoch");
                check_frame_byte(packet,226+byte_index,(64'd44>>(byte_index*8)),"v5 source model");
                check_frame_byte(packet,234+byte_index,(64'd20>>(byte_index*8)),"v6 receiver session");
                check_frame_byte(packet,242+byte_index,(64'd7>>(byte_index*8)),"v6 time identity");
                check_frame_byte(packet,250+byte_index,(SAMPLE0_BASE>>(byte_index*8)),"v6 time sample anchor");
                check_frame_byte(packet,258+byte_index,8'd0,"v6 time seconds");
                check_frame_byte(packet,266+byte_index,8'd0,"v6 time fraction");
                check_frame_byte(packet,274+byte_index,8'd0,"v6 source reference");
                check_frame_byte(packet,282+byte_index,8'hff,"v6 source deadline");
                check_frame_byte(packet,290+byte_index,(64'h0000010200000001>>(byte_index*8)),"v6 quality");
            end
            check_frame_byte(packet,102,NT,"SPEC time_count intact");
            check_frame_byte(packet,103,8'd0,"SPEC time_count high intact");
            for(integer j=0;j<NT;j++)
                for(integer q=0;q<4;q++)
                    check_frame_byte(packet,(j==0 ? 122 : 298+(j-1)*128+24)+q,
                        quality(j)>>(8*q),"SPEC8 per-spectrum quality");
            for(integer j=1;j<NT;j++)
                check_frame_byte(packet,298+(j-1)*128+40,7+j,"independent model");
            for(integer n=0;n<2048*NT;n++) begin
                if(FMT==0) begin
                    for(integer z=0;z<4;z++) check_frame_byte(packet,298+EXT+n*4+z,n*4+z+32*packet,"IQ16");
                end else if(FMT==1) begin
                    check_frame_byte(packet,298+EXT+n*2,expected(n*4+32*(packet+(n/2048))),"I8");
                    check_frame_byte(packet,299+EXT+n*2,expected(n*4+2+32*(packet+(n/2048))),"Q8");
                end else check_frame_byte(packet,298+EXT+n,(expected(n*4+32*(packet+(n/2048)))&15)|(expected(n*4+2+32*(packet+(n/2048)))<<4),"IQ4");
            end
            if(FMT!=0) begin
                check_frame_byte(packet,132,1,"scale mode");
                check_frame_byte(packet,133,1,"scale mode");
                for(integer z=0;z<4;z++) check_frame_byte(packet,110+z,SHIFTS[z*8+:8],"shifts");
                check_frame_byte(packet,131,FMT==1 ? 1 : 31,"clip mask");
            end
            begin
                integer sum;
                reg [511:0] first;
                first=captured[packet*FRAME_BEATS];
                sum=0;
                for(integer z=14;z<34;z+=2) sum=sum+{first[8*z+:8],first[8*z+8+:8]};
                sum=(sum&65535)+(sum>>16);
                if(((sum&65535)+(sum>>16))!=65535) begin for(integer k=14;k<34;k++) $display("%d %x",k,frame_byte_at(packet,k)); $fatal(1,"IP checksum packet %d sum %h",packet,sum); end
                if({first[304+:8],first[312+:8]}!=264+EXT+BYTES) $fatal(1,"UDP length");
            end
        end

        check_frame_byte(0, 34, 8'h0f, "SPEC packet0 src port high");
        check_frame_byte(0, 35, 8'ha8, "SPEC packet0 src port low");
        check_frame_byte(0, 36, 8'h10, "SPEC packet0 dst port high");
        check_frame_byte(0, 37, 8'hd4, "SPEC packet0 dst port low");
        check_frame_byte(15, 34, 8'h0f, "SPEC packet15 src port high");
        check_frame_byte(15, 35, 8'hb7, "SPEC packet15 src port low");
        check_frame_byte(15, 36, 8'h10, "SPEC packet15 dst port high");
        check_frame_byte(15, 37, 8'he3, "SPEC packet15 dst port low");

        check_frame_byte(0, 42, EXT&255, "SPEC T510 header bytes low");
        check_frame_byte(0, 44, 8'h08, "SPEC T510 version low");
        check_frame_byte(0, 46, 8'h30, "SPEC T510 magic byte0");
        check_frame_byte(0, 49, 8'h54, "SPEC T510 magic byte3");
        check_frame_byte(0, 56, 8'hbb, "SPEC board byte");
        check_frame_byte(0, 98, FMT, "SPEC quant low");
        check_frame_byte(0, 100, 8'h08, "SPEC ninput low");
        check_frame_byte(0, 102, NT, "SPEC time_count low");
        check_frame_byte(0, 104, 8'h00, "SPEC chan_count low");
        check_frame_byte(0, 105, 8'h01, "SPEC chan_count high");
        check_frame_byte(0, 106, 8'h00, "SPEC payload bytes byte0");
        check_frame_byte(0, 107, BYTES/256, "SPEC payload bytes byte1");
        check_frame_byte(0, 114, 8'h10, "SPEC block_count low");
        check_frame_byte(0, 116, 8'h00, "SPEC block_index low");
        check_frame_byte(0, 118, 8'h00, "SPEC nchan byte0");
        check_frame_byte(0, 119, 8'h10, "SPEC nchan byte1");
        check_frame_byte(0, 120, 1+FMT, "SPEC product byte0");
        check_frame_byte(0, 121, 8'hf1, "SPEC product byte1");
        check_frame_byte(0, 122, 8'h00, "SPEC status byte0");
        check_frame_byte(0, 123, 8'h0c, "SPEC FIR and PFB status byte1");
        check_frame_byte(0, 126, 8'hff, "SPEC FFT shift low");
        check_frame_byte(0, 128, 8'h00, "SPEC taps low");
        check_frame_byte(15, 116, 8'h0f, "SPEC final block_index low");

        check_frame_byte(0, 170, 8'h07, "correction id");
        check_frame_byte(0, 178, 8'h16, "correction model tag");
        check_frame_byte(0, 187, 8'h10, "correction effective sample0");
        check_frame_byte(0, 194, 8'h01, "correction flags");
        check_frame_byte(0, 198, 8'h78, "correction CRC");
        if(FMT==0) check_frame_byte(0, 298, FMT, "SPEC payload byte0");
        if(FMT==0) check_frame_byte(0, 298 + 8191, 8'hff, "SPEC payload final byte");

        `TB_CHECK_EQ(packet_count, 32'd16, "SPEC packet_count");
        `TB_CHECK_EQ(udp_byte_count, 16*(256+EXT+BYTES), "SPEC UDP byte count");
        `TB_CHECK_EQ(frame_built_count, 32'd16, "SPEC frame built count");
        `TB_CHECK_EQ(frame_byte_count, 16*(298+EXT+BYTES), "SPEC frame byte count");
        `TB_CHECK_EQ(frame_dropped_count, 32'd0, "SPEC no frame drops");
        `TB_CHECK_EQ(route_miss_count, 32'd0, "SPEC no route miss");
        `TB_CHECK_EQ(route_error_count, 32'd0, "SPEC no route error");
        `TB_CHECK_EQ(seq_no_debug, 32'd16, "SPEC seq debug");
        `TB_CHECK_EQ(frame_id_debug, 64'd16, "SPEC frame_id debug");
        `TB_CHECK_EQ(chan0_debug, 32'd3840, "SPEC chan0 debug final block");
        `TB_CHECK_EQ(selected_endpoint_id, 8'd23, "SPEC selected endpoint final");
        `TB_CHECK_EQ(selected_route_id, 6'd15, "SPEC selected route final");
        `TB_CHECK(!selected_route_is_time, "SPEC selected route is spec");
        for (idx = 0; idx < N_SPEC_ROUTES; idx = idx + 1) begin
            `TB_CHECK_EQ(spec_route_hit_count_vec[idx*32 +: 32], (idx < CAPTURE_PACKETS) ? 32'd1 : 32'd0, "SPEC route hit count");
        end
        `TB_CHECK_EQ(output_frame_count, 32'd16, "SPEC output frame count");
        `TB_CHECK_EQ(contiguous_accept_count, NT*CAPTURE_PACKETS * 64, "SPEC contiguous accepted input beat count");
        `TB_CHECK_EQ(backpressure_cycles, 32'd0, "SPEC continuous input has no packet-boundary backpressure");
        `TB_CHECK(m_stall_cycles > 0, "SPEC output exercises randomized downstream backpressure");

        if(FMT!=0 && clips_out[63:0]!==4096*NT) $fatal(1,"ADC0 counter");
        if(clips_out[511:448]!==0) $fatal(1,"ADC7 counter");
        if(FMT!=0) begin
            send_payload_packets_contiguous(3);
            wait(last_count==64);
            `TB_CHECK_EQ(packet_count,64,"consecutive groups")
            `TB_CHECK_EQ(backpressure_cycles,0,"bank switch at full input rate")
            `TB_CHECK_EQ(stats[4],0,"group integrity")
        end
        // Clear an actively selected, incomplete SPEC frame and prove that a
        // new frame can cross both domains immediately afterwards.
        random_m_backpressure = 1'b0;
        force_m_stall = 1'b1;
        restart_out_before = out_count;
        restart_last_before = last_count;
        if(FMT==0) send_payload_packet(0); else send_payload_packets_contiguous(1);
        wait (m_tvalid);
        @(negedge m_clk);
        force_m_stall = 1'b0;
        while (out_count < restart_out_before + 4) begin
            @(posedge m_clk);
        end
        @(negedge m_clk);
        force_m_stall = 1'b1;
        `TB_CHECK_EQ(last_count, restart_last_before, "partial SPEC frame has no tlast before clear");

        // Short read-side clear while the write clock is stopped must
        // reset both FIFO contents AND packet ownership, not just the pins.
        @(negedge s_clk);s_clock_run=0;
        #0.3;m_clear=1;#0.4;m_clear=0;
        repeat(20)@(posedge m_clk);
        `TB_CHECK(!m_tvalid,"no old packet during stopped-write-clock clear")
        `TB_CHECK(!s_tready,"write permission remains revoked until reset handshake")
        s_clock_run=1;
        repeat (8) @(posedge s_clk);
        force_m_stall = 1'b0;

        slow_rate=1;
        if(FMT==0) send_payload_packet(1); else send_payload_packets_contiguous(1);
        restart_timeout = 0;
        while ((last_count < restart_last_before + 1) && (restart_timeout < 30000)) begin
            @(posedge m_clk);
            restart_timeout = restart_timeout + 1;
        end
        `TB_CHECK_EQ(last_count, restart_last_before + 1, "SPEC emits a complete frame after runtime clear");
        `TB_CHECK_EQ(packet_count, 1, "SPEC packet counter restarts after clear");
        `TB_CHECK_EQ(output_frame_count, 32'd1, "SPEC output frame counter restarts after clear");
        `TB_CHECK(!fifo_full, "SPEC FIFO is not left full after clear/restart");

        if(FMT!=0) begin
            wait(last_count==restart_last_before+16);
            for(integer k=0;k<(NT-1)*16;k++) send_payload_packet(k);
            @(negedge s_clk);s_clear=1;
            @(negedge s_clk);s_clear=0;
            repeat(10) @(posedge s_clk);
            `TB_CHECK_EQ(stats[97:96],NT-1,"discard incomplete group")
            send_payload_packet(0);
            send_payload_packet(2);
            repeat(10) @(posedge s_clk);
            `TB_CHECK_EQ(stats[4],1,"missing block must stop aggregation")
            `TB_CHECK_EQ(stats[223:192],1,"latched aggregation error")
        end
        if(FMT==1) `TB_PASS("tb_spec_iq8")
        else if(FMT==2) `TB_PASS("tb_spec_iq4")
        else `TB_PASS("tb_spec_udp_cmac512_v7")
    end

endmodule
