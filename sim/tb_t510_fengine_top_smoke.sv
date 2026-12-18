`include "tb_common.svh"

module tb_t510_fengine_top_smoke;

    localparam [31:0] START_TUSER = 32'd64;
    localparam [63:0] START_SAMPLE0 = 64'h0000_0001_0000_0100;
    localparam [63:0] EXPECTED_PACKET_SAMPLE0 = START_SAMPLE0;
    localparam [63:0] EXPECTED_SPEC_PACKET_SAMPLE0 = START_SAMPLE0 + 64'd4;
    localparam [511:0] V6_WIRING_PROBE={64'h0000010200000001,64'h8000000000000222,
        64'h8000000000000111,64'd123,64'd1790000000,START_SAMPLE0,64'd7,64'd18};

    logic clk = 1'b0;
    logic rst_n = 1'b0;
    logic pps_in = 1'b0;
    logic ref_lock_in = 1'b1;
    logic rfdc_ready_in = 1'b1;
    logic [31:0] s_axi_awaddr = 32'd0;
    logic        s_axi_awvalid = 1'b0;
    wire         s_axi_awready;
    logic [31:0] s_axi_wdata = 32'd0;
    logic [3:0]  s_axi_wstrb = 4'hf;
    logic        s_axi_wvalid = 1'b0;
    wire         s_axi_wready;
    wire [1:0]   s_axi_bresp;
    wire         s_axi_bvalid;
    logic        s_axi_bready = 1'b0;
    logic [31:0] s_axi_araddr = 32'd0;
    logic        s_axi_arvalid = 1'b0;
    wire         s_axi_arready;
    wire [31:0]  s_axi_rdata;
    wire [1:0]   s_axi_rresp;
    wire         s_axi_rvalid;
    logic        s_axi_rready = 1'b0;
    logic [1023:0] s_axis_adc_tdata = 1024'd0;
    logic [31:0]  s_axis_adc_tuser = 32'd0;
    logic [63:0]  s_axis_adc_sample0 = START_SAMPLE0;
    logic         s_axis_adc_tvalid = 1'b0;
    logic         s_axis_adc_tlast = 1'b0;
    wire          s_axis_adc_tready;
    wire [63:0]   m_axis_tx_tdata;
    wire [7:0]    m_axis_tx_tkeep;
    wire          m_axis_tx_tvalid;
    wire          m_axis_tx_tlast;
    logic         m_axis_tx_tready = 1'b1;
    wire [511:0]  cmac_tx_axis_tdata;
    wire [63:0]   cmac_tx_axis_tkeep;
    wire          cmac_tx_axis_tvalid;
    wire          cmac_tx_axis_tlast;
    wire          irq;
    integer       adc_beat_idx = 0;
    integer       data_pipeline_reset_count = 0;
    integer       cmac_pipeline_reset_count = 0;
    logic bulk_pfb_write=0;
    logic integrity_inject_gap=0;
    logic [63:0] integrity_injected_time=0;
    logic [14:0] bulk_pfb_index=0;
    logic check_production_context=0;

    always #6.25 clk = ~clk;
    logic cmac_clk=0;
    always #1.5515 cmac_clk=~cmac_clk;

    function automatic [255:0] make_subsample(input integer beat, input integer sub);
        begin
            make_subsample = {
                64'h3000_0000_0000_0003 + (beat * 64'd16) + (sub * 64'd4),
                64'h3000_0000_0000_0002 + (beat * 64'd16) + (sub * 64'd4),
                64'h3000_0000_0000_0001 + (beat * 64'd16) + (sub * 64'd4),
                64'h3000_0000_0000_0000 + (beat * 64'd16) + (sub * 64'd4)
            };
        end
    endfunction

    function automatic [1023:0] make_sample(input integer beat);
        begin
            make_sample = {
                make_subsample(beat, 3),
                make_subsample(beat, 2),
                make_subsample(beat, 1),
                make_subsample(beat, 0)
            };
        end
    endfunction

    t510_fengine_top dut (
        .clk(clk),
        .rst_n(rst_n),
        .ctrl_clk(clk),
        .ctrl_rst_n(rst_n),
        .pps_in(pps_in),
        .ref_lock_in(ref_lock_in),
        .rfdc_ready_in(rfdc_ready_in),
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
        .s_axis_adc_tdata(s_axis_adc_tdata),
        .s_axis_adc_tuser(s_axis_adc_tuser),
        .s_axis_adc_sample0(s_axis_adc_sample0),
        .s_axis_adc_tvalid(s_axis_adc_tvalid),
        .s_axis_adc_tlast(s_axis_adc_tlast),
        .s_axis_adc_tready(s_axis_adc_tready),
        .s_axis_preview_tdata0(s_axis_adc_tdata[255:0]),
        .s_axis_preview_tdata1(s_axis_adc_tdata[511:256]),
        .s_axis_preview_tdata2(s_axis_adc_tdata[767:512]),
        .s_axis_preview_tdata3(s_axis_adc_tdata[1023:768]),
        .s_axis_preview_sample0(s_axis_adc_sample0),
        .s_axis_preview_tvalid(s_axis_adc_tvalid && s_axis_adc_tready),
        .rfdc_status_flags(32'h0000_000f),
        .rfdc_sample_count(64'd0),
        .rfdc_dropped_count(32'd0),
        .rfdc_current_valid_mask(16'hffff),
        .rfdc_seen_valid_mask(16'hffff),
        .rfdc_active_port_mask(),
        .m_axis_tx_tdata(m_axis_tx_tdata),
        .m_axis_tx_tkeep(m_axis_tx_tkeep),
        .m_axis_tx_tvalid(m_axis_tx_tvalid),
        .m_axis_tx_tlast(m_axis_tx_tlast),
        .m_axis_tx_tready(m_axis_tx_tready),
        .cmac_tx_clk(cmac_clk),
        .cmac_tx_rst_n(rst_n),
        .cmac_tx_axis_tdata(cmac_tx_axis_tdata),
        .cmac_tx_axis_tkeep(cmac_tx_axis_tkeep),
        .cmac_tx_axis_tvalid(cmac_tx_axis_tvalid),
        .cmac_tx_axis_tlast(cmac_tx_axis_tlast),
        .cmac_tx_axis_tready(1'b1),
        .m_axi_ddr_awid(),
        .m_axi_ddr_awaddr(),
        .m_axi_ddr_awlen(),
        .m_axi_ddr_awsize(),
        .m_axi_ddr_awburst(),
        .m_axi_ddr_awlock(),
        .m_axi_ddr_awcache(),
        .m_axi_ddr_awprot(),
        .m_axi_ddr_awqos(),
        .m_axi_ddr_awvalid(),
        .m_axi_ddr_awready(1'b1),
        .m_axi_ddr_wdata(),
        .m_axi_ddr_wstrb(),
        .m_axi_ddr_wlast(),
        .m_axi_ddr_wvalid(),
        .m_axi_ddr_wready(1'b1),
        .m_axi_ddr_bid(6'd0),
        .m_axi_ddr_bresp(2'b00),
        .m_axi_ddr_bvalid(1'b0),
        .m_axi_ddr_bready(),
        .m_axi_ddr_arid(),
        .m_axi_ddr_araddr(),
        .m_axi_ddr_arlen(),
        .m_axi_ddr_arsize(),
        .m_axi_ddr_arburst(),
        .m_axi_ddr_arlock(),
        .m_axi_ddr_arcache(),
        .m_axi_ddr_arprot(),
        .m_axi_ddr_arqos(),
        .m_axi_ddr_arvalid(),
        .m_axi_ddr_arready(1'b1),
        .m_axi_ddr_rid(6'd0),
        .m_axi_ddr_rdata(128'd0),
        .m_axi_ddr_rresp(2'b00),
        .m_axi_ddr_rlast(1'b0),
        .m_axi_ddr_rvalid(1'b0),
        .m_axi_ddr_rready(),
        .tx_link_status_flags(32'h0000_101c),
        .tx_dry_run_packet_count(32'd0),
        .tx_dry_run_byte_count(32'd0),
        .dac_tone_enable(),
        .dac_tone_amplitude(),
        .dac_tone_phase_step(),
        .dac_enable_mask(),
        .dac_tone_amplitude_vec(),
        .dac_tone_phase_step_vec(),
        .dac_tone_phase0_vec(),
        .dac_tone_phase_inject_vec(),
        .dac_tone_mode_vec(),
        .dac_phase_epoch(),
        .source_calibrating(1'b0), .source_model_clk(clk), .source_model_rd_addr(13'd0),
        .source_applied_identity(256'd0),
        .source_consumed_gray(6'd0), .source_active(1'b0),
        .source_expired(1'b0), .source_time_invalid(1'b0), .source_saturated(1'b0),
        .source_invalid_start_adc(64'd0), .source_invalid_until_adc(64'd0), .source_current_epoch(64'd0),
        .source_rd_data(32'd0), .capture_rd_data(32'd0),
        .irq(irq)
    );

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            adc_beat_idx <= 0;
            data_pipeline_reset_count <= 0;
            s_axis_adc_tdata <= make_sample(0);
            s_axis_adc_tuser <= START_TUSER;
            s_axis_adc_sample0 <= START_SAMPLE0;
        end else begin
            if (dut.packet_stream_reset_pulse) begin
                data_pipeline_reset_count <= data_pipeline_reset_count + 1;
            end
            if (s_axis_adc_tvalid) begin
                adc_beat_idx <= adc_beat_idx + 1;
                s_axis_adc_tdata <= make_sample(adc_beat_idx + 1);
                s_axis_adc_tuser <= s_axis_adc_tuser + 32'd1;
                s_axis_adc_sample0 <= s_axis_adc_sample0 + (integrity_inject_gap ? 64'd8 : 64'd4);
            end
        end
    end

    always @(posedge cmac_clk)
        if(!rst_n)cmac_pipeline_reset_count<=0;
        else if(dut.packet_stream_reset_pulse_cmac)cmac_pipeline_reset_count<=cmac_pipeline_reset_count+1;

    always @(negedge clk)if(rst_n && check_production_context)begin
        if(dut.delayed_spec_valid)
            `TB_CHECK_EQ(dut.delayed_spec_extra[1344+:64],64'd18,"top coarse output receiver session")
        if(dut.spec_feng_cdc_tvalid)
            `TB_CHECK_EQ(dut.spec_feng_cdc_extra[1344+:64],64'd18,"top input CDC receiver session")
        if(dut.pfb_spec_tvalid)
            `TB_CHECK_EQ(dut.pfb_spec_sideband[704+:64],64'd18,"top output CDC receiver session")
    end
    always @(negedge cmac_clk)if(rst_n && check_production_context)begin
        if(dut.spec_feng_cmac_tvalid)
            `TB_CHECK_EQ(dut.spec_feng_cmac_extra[1344+:64],64'd18,"top PFB input receiver session")
        if(dut.pfb_spec_cmac_tvalid)begin
            `TB_CHECK_EQ(dut.corrected_spec_extra[1344+:64],64'd18,"top PFB output receiver session")
            `TB_CHECK_EQ(dut.pfb_spec_cmac_sideband[704+:64],64'd18,"top packet sideband receiver session")
        end
    end

    task automatic reset_dut;
        begin
            rst_n = 1'b0;
            pps_in = 1'b0;
            s_axi_awvalid = 1'b0;
            s_axi_wvalid = 1'b0;
            s_axi_bready = 1'b0;
            s_axi_arvalid = 1'b0;
            s_axi_rready = 1'b0;
            s_axis_adc_tvalid = 1'b0;
            check_production_context=0;
            s_axis_adc_tuser = START_TUSER;
            s_axis_adc_sample0 = START_SAMPLE0;
            repeat (8) @(posedge clk);
            rst_n = 1'b1;
            repeat (2) @(posedge clk);
            // Core3a requires an explicit immutable receiver/time binding,
            // including for zero-correction external reception.
            for(integer word=0;word<14;word=word+1)begin
                case(word)
                    0:axi_write(16'heb10+word*4,32'd18);
                    2:axi_write(16'heb10+word*4,32'd7);
                    4:axi_write(16'heb10+word*4,START_SAMPLE0[31:0]);
                    5:axi_write(16'heb10+word*4,START_SAMPLE0[63:32]);
                    10:axi_write(16'heb10+word*4,32'd4);
                    default:axi_write(16'heb10+word*4,32'd0);
                endcase
            end
            axi_write(16'heb04,32'd1);repeat(20)@(posedge clk);
            check_time_binding();
        end
    endtask

    task automatic check_time_binding;
        reg [31:0] rd;
        begin
            axi_read(16'heb00,rd);
            `TB_CHECK_EQ(rd,32'd2,"top immutable time binding applied before PFB load")
            axi_read(16'heb08,rd);
            `TB_CHECK_EQ(rd,32'd0,"top time binding has no rejected writes")
            axi_read(16'heb80,rd);
            `TB_CHECK_EQ(rd,32'd18,"top time binding receiver session readback")
            axi_read(16'heb88,rd);
            `TB_CHECK_EQ(rd,32'd7,"top time binding sky mapping readback")
            `TB_CHECK_EQ(dut.receiver_context[63:0],64'd18,"top ADC domain receiver session")
            `TB_CHECK_EQ(dut.static_extra[1344+:64],64'd18,"top fixed correction receiver session")
            `TB_CHECK_EQ(dut.static_extra[1408+:64],64'd7,"top fixed correction sky mapping")
        end
    endtask

    task automatic axi_write(input [31:0] addr, input [31:0] data);
        begin
            @(posedge clk);
            s_axi_awaddr <= addr;
            s_axi_awvalid <= 1'b1;
            s_axi_wdata <= data;
            s_axi_wstrb <= 4'hf;
            s_axi_wvalid <= 1'b1;
            s_axi_bready <= 1'b1;
            @(posedge clk);
            s_axi_awvalid <= 1'b0;
            while (!s_axi_bvalid) begin
                @(posedge clk);
            end
            `TB_CHECK_EQ(s_axi_bresp, 2'b00, "top AXI write response")
            @(posedge clk);
            s_axi_wvalid <= 1'b0;
            s_axi_bready <= 1'b0;
            @(posedge clk);
        end
    endtask

    task automatic axi_read(input [31:0] addr, output [31:0] data);
        begin
            @(posedge clk);
            s_axi_araddr <= addr;
            s_axi_arvalid <= 1'b1;
            s_axi_rready <= 1'b1;
            @(posedge clk);
            s_axi_arvalid <= 1'b0;
            while (!s_axi_rvalid) begin
                @(posedge clk);
            end
            data = s_axi_rdata;
            `TB_CHECK_EQ(s_axi_rresp, 2'b00, "top AXI read response")
            @(posedge clk);
            s_axi_rready <= 1'b0;
            @(posedge clk);
        end
    endtask

    task automatic load_unity_pfb_coefficients;
        integer tap;
        integer phase;
        reg signed [17:0] coeff;
        reg [31:0] rd;
        integer timeout;
        begin
            axi_write(16'h0968, 32'd0);
            axi_write(16'h0974, 32'h34a8_0001);
            axi_write(16'h0960, 32'h0000_0089);
            if($test$plusargs("PFB_STREAM_LOAD"))begin
                // Iteration transport test: use the actual PFB write port,
                // CRC, count and AXI commit/readback, without repeated host
                // transactions. Qualification retains the full bus loader.
                repeat(8)@(negedge cmac_clk);
                force dut.pfb_coeff_write_pulse_cmac=bulk_pfb_write;
                force dut.pfb_coeff_index_cmac=bulk_pfb_index;
                force dut.pfb_coeff_data_cmac=18'sd16384;
                bulk_pfb_write=1;
                for(integer n=0;n<32768;n=n+1)begin
                    bulk_pfb_index=n;@(negedge cmac_clk);
                end
                bulk_pfb_write=0;repeat(3)@(negedge cmac_clk);
                release dut.pfb_coeff_write_pulse_cmac;
                release dut.pfb_coeff_index_cmac;
                release dut.pfb_coeff_data_cmac;
                $display("PFB_STREAM_LOAD: real 32768-word PFB port, CRC and AXI commit/readback; per-word AXI loading is qualification-only");
            end else begin
                for (tap = 0; tap < 8; tap = tap + 1) begin
                    for (phase = 0; phase < 4096; phase = phase + 1) begin
                        coeff = 18'sd16384;
                        axi_write(16'h096c, {{14{coeff[17]}}, coeff});
                    end
                end
            end

            timeout = 0;
            rd = 32'd0;
            while (((rd & 32'h0000_0004) == 32'd0) && (timeout < 80)) begin
                axi_read(16'h0964, rd);
                timeout = timeout + 1;
            end
            `TB_CHECK(rd[2], "top current PFB shadow coefficient bank full")
            axi_read(16'h0970, rd);
            `TB_CHECK_EQ(rd, 32'd32768, "top current PFB coefficient load count")

            axi_write(16'h0960, 32'h0000_0082);
            timeout = 0;
            rd = 32'd0;
            while ((((rd & 32'h0000_0f01) != 32'h0000_0801)) && (timeout < 80)) begin
                axi_read(16'h0964, rd);
                timeout = timeout + 1;
            end
            `TB_CHECK(rd[0], "top current PFB active coefficient bank valid")
            `TB_CHECK_EQ(rd[11:8], 4'd8, "top current PFB active taps")
            `TB_CHECK(!rd[5], "top current PFB coefficient command error clear")
            axi_read(16'h0974, rd);
            `TB_CHECK_EQ(rd, 32'h34a8_0001, "top current PFB active coefficient id")
            axi_read(16'h0978, rd);
            `TB_CHECK_EQ(rd, 32'h9aae_d58f, "top current PFB active coefficient CRC32")
            axi_read(16'h097c, rd);
            `TB_CHECK_EQ(rd, 32'd0, "top current PFB coefficient error count")
        end
    endtask

    task automatic wait_for_state(input [3:0] expected_state);
        reg [31:0] rd;
        integer timeout;
        begin
            timeout = 0;
            rd = 32'd0;
            while ((rd[11:8] != expected_state) && (timeout < 80)) begin
                axi_read(16'h0010, rd);
                timeout = timeout + 1;
            end
            `TB_CHECK_EQ(rd[11:8], expected_state, "top FSM state wait")
        end
    endtask

    task automatic pulse_pps;
        begin
            @(posedge clk);
            pps_in <= 1'b1;
            @(posedge clk);
            pps_in <= 1'b0;
        end
    endtask

    task automatic check_default_waits_without_pps;
        reg [31:0] rd;
        begin
            reset_dut();
            axi_write(16'h000c, 32'h0000_0001);
            wait_for_state(4'd5);
            repeat (10) @(posedge clk);
            axi_read(16'h0010, rd);
            `TB_CHECK_EQ(rd[0], 1'b1, "default external PPS mode arms")
            `TB_CHECK_EQ(rd[1], 1'b0, "default external PPS mode does not stream without PPS")
            `TB_CHECK_EQ(rd[3:2], 2'd0, "default sync mode is external PPS")
            `TB_CHECK_EQ(rd[4], 1'b1, "default mode waits for epoch")
        end
    endtask

    task automatic check_stop_and_abort_flush_both_domains;
        integer data_before;
        integer cmac_before;
        begin
            reset_dut();
            data_before = data_pipeline_reset_count;
            cmac_before = cmac_pipeline_reset_count;
            axi_write(16'h000c, 32'h0000_0004);
            repeat (16) @(posedge clk);
            `TB_CHECK_EQ(data_pipeline_reset_count, data_before + 1, "top STOP flushes data domain")
            `TB_CHECK_EQ(cmac_pipeline_reset_count, cmac_before + 1, "top STOP flushes CMAC domain")

            data_before = data_pipeline_reset_count;
            cmac_before = cmac_pipeline_reset_count;
            axi_write(16'hac04, 32'h0000_0004);
            repeat (16) @(posedge clk);
            `TB_CHECK_EQ(data_pipeline_reset_count, data_before + 1, "top ABORT flushes data domain")
            `TB_CHECK_EQ(cmac_pipeline_reset_count, cmac_before + 1, "top ABORT flushes CMAC domain")
        end
    endtask

    task automatic collect_header(input integer expected_stream_type, input bit expect_tx);
        reg [63:0] word0;
        reg [63:0] word1;
        reg [63:0] word5;
        integer seen;
        integer timeout;
        integer timeout_limit;
        begin
            word0 = 64'd0;
            word1 = 64'd0;
            word5 = 64'd0;
            seen = 0;
            timeout = 0;
            timeout_limit = (!expect_tx) ? 2200 : ((expected_stream_type == 0) ? 560000 : 2200);
            while ((seen < 6) && (timeout < timeout_limit)) begin
                @(posedge clk);
                if (m_axis_tx_tvalid && m_axis_tx_tready) begin
                    if (seen == 0) begin
                        word0 = m_axis_tx_tdata;
                    end else if (seen == 1) begin
                        word1 = m_axis_tx_tdata;
                    end else if (seen == 5) begin
                        word5 = m_axis_tx_tdata;
                    end
                    seen = seen + 1;
                end
                timeout = timeout + 1;
            end

            if (expect_tx) begin
                `TB_CHECK_EQ(seen, 6, "top TX frame header observed")
                if (expected_stream_type == 1) begin
                    `TB_CHECK_EQ(word0, 64'h0002_b295_d5eb_c008, "top TIME frame dst/src MAC")
                end else begin
                    `TB_CHECK_EQ(word0, 64'h0002_b295_d5eb_c008, "top SPEC frame dst/src MAC")
                end
                `TB_CHECK_EQ(word1, 64'h0045_0008_0100_0000, "top Ethernet type and IPv4 start")
                `TB_CHECK_EQ(word5[15:0], 16'h0000, "top UDP checksum disabled")
                `TB_CHECK_EQ(word5[63:16], 48'h3130_0002_0080, "top T510 payload starts after UDP")
            end else begin
                `TB_CHECK_EQ(seen, 0, "snapshot mode should not emit TX in current shell")
            end
        end
    endtask

    task automatic run_mode(input [1:0] mode_value, input integer expected_stream_type, input bit expect_tx);
        begin
            reset_dut();
            axi_write(16'h0020, 32'h0000_0002);
            axi_write(16'h0008, {30'd0, mode_value});
            axi_write(16'h000c, 32'h0000_0001);
            wait_for_state(4'd6);
            s_axis_adc_tvalid = 1'b1;
            collect_header(expected_stream_type, expect_tx);
            s_axis_adc_tvalid = 1'b0;
        end
    endtask

    task automatic wait_for_header_capture_valid;
        reg [31:0] rd;
        integer timeout;
        begin
            rd = 32'd0;
            timeout = 0;
            while (!rd[1] && timeout < 120) begin
                axi_read(16'h037c, rd);
                timeout = timeout + 1;
            end
            `TB_CHECK(rd[1], "top TX header capture valid")
            `TB_CHECK_EQ(rd[20:16], 5'd16, "top TX header capture word count")
        end
    endtask

    task automatic wait_for_frame_capture_valid;
        reg [31:0] rd;
        integer timeout;
        begin
            rd = 32'd0;
            timeout = 0;
            while (!rd[1] && timeout < 120) begin
                axi_read(16'hb034, rd);
                timeout = timeout + 1;
            end
            `TB_CHECK(rd[1], "top TX frame capture valid")
            `TB_CHECK_EQ(rd[20:16], 5'd16, "top TX frame capture word count")
        end
    endtask

    task automatic wait_for_payload_witness_valid;
        reg [31:0] rd;
        integer timeout;
        begin
            rd = 32'd0;
            timeout = 0;
            while (!rd[1] && timeout < 160) begin
                axi_read(16'h0794, rd);
                timeout = timeout + 1;
            end
            `TB_CHECK(rd[1], "top TX payload witness valid")
            `TB_CHECK_EQ(rd[18:8], 11'd128, "top TX payload witness word count")
        end
    endtask

    task automatic run_spec_header_capture;
        reg [31:0] rd;
        begin
            reset_dut();
            axi_write(16'h0020, 32'h0000_0002);
            axi_write(16'h0008, 32'd0);
            axi_write(16'h0378, 32'h0000_0001);
            axi_write(16'hb030, 32'h0000_0001);
            axi_write(16'h0798, 32'h0000_0001);
            axi_write(16'h079c, 32'd128);
            axi_write(16'h0790, 32'h0000_0003);
            axi_write(16'h0790, 32'h0000_0001);
            axi_write(16'h000c, 32'h0000_0001);
            wait_for_state(4'd6);
            s_axis_adc_tvalid = 1'b1;
            collect_header(0, 1'b1);
            wait_for_header_capture_valid();
            wait_for_frame_capture_valid();
            wait_for_payload_witness_valid();
            s_axis_adc_tvalid = 1'b0;

            axi_read(16'h0370, rd);
            `TB_CHECK(rd > 32'd0, "top TX FIFO high-water is nonzero")
            axi_read(16'h0380, rd);
            `TB_CHECK_EQ(rd, 32'h0002_0080, "top captured header word0 low")
            axi_read(16'h0384, rd);
            `TB_CHECK_EQ(rd, 32'h5435_3130, "top captured header word0 high")
            axi_read(16'h0388, rd);
            `TB_CHECK_EQ(rd, 32'h0001_000a, "top captured header word1 low")
            axi_read(16'h038c, rd);
            `TB_CHECK_EQ(rd, 32'h0000_0000, "top captured header word1 high")
            axi_read(16'h03a0, rd);
            axi_read(16'h03a4, rd);
            axi_read(16'h03b8, rd);
            `TB_CHECK_EQ(rd, 32'h0008_0000, "top captured SPEC layout word7 low")
            axi_read(16'h03bc, rd);
            `TB_CHECK_EQ(rd, 32'h0100_0001, "top captured SPEC layout word7 high")
            axi_read(16'h0904, rd);
            `TB_CHECK(rd[1], "top PFB config valid")
            axi_read(16'hb004, rd);
            `TB_CHECK(rd[1], "top TX dry-run active")
            `TB_CHECK_EQ(rd[0], 1'b0, "top TX link remains down in preflight")
            axi_read(16'hb040, rd);
            `TB_CHECK_EQ(rd, 32'hd5eb_c008, "top captured frame word0 low")
            axi_read(16'hb044, rd);
            `TB_CHECK_EQ(rd, 32'h0002_b295, "top captured frame word0 high")
            axi_read(16'h07a0, rd);
            axi_read(16'h07a4, rd);
            axi_read(16'h07c0, rd);
            `TB_CHECK_EQ(rd, 32'd8192, "top witness payload bytes")
            axi_read(32'h0001_0000, rd);
            `TB_CHECK_EQ(rd, 32'h0002_0080, "top witness buffer word0 low")
            axi_read(32'h0001_0004, rd);
            `TB_CHECK_EQ(rd, 32'h5435_3130, "top witness buffer word0 high")
        end
    endtask

    task automatic collect_science_spec_cmac_frame;
        reg [511:0] beat0;
        reg [511:0] beat1;
        reg [511:0] beat2;
        reg [511:0] beat3;
        reg [511:0] beat4;
        reg [31:0] rd_science;
        reg [31:0] rd_pfb_status;
        reg [31:0] rd_pfb_frames;
        reg [31:0] rd_spec_packets;
        reg [31:0] rd_spec_frames;
        reg [31:0] rd_cmac_source;
        reg [7:0]  spec_status_byte1;
        integer spec_udp_seen;
        integer mux_seen;
        integer slice_seen;
        integer seen;
        integer timeout;
        begin
            beat0 = 512'd0;
            beat1 = 512'd0;
            beat2 = 512'd0;
            beat3 = 512'd0;
            beat4 = 512'd0;
            spec_udp_seen = 0;
            mux_seen = 0;
            slice_seen = 0;
            seen = 0;
            timeout = 0;
            while ((seen < 5) && (timeout < 560000)) begin
                @(posedge cmac_clk);
                if (dut.wide_spec_live_cmac_tvalid && dut.wide_spec_live_cmac_tready) begin
                    spec_udp_seen = spec_udp_seen + 1;
                end
                if (dut.cmac_mux_axis_tvalid && dut.cmac_mux_axis_tready) begin
                    mux_seen = mux_seen + 1;
                end
                if (cmac_tx_axis_tvalid && dut.cmac_tx_axis_tready) begin
                    slice_seen = slice_seen + 1;
                end
                if (cmac_tx_axis_tvalid) begin
                    if (seen == 0) begin
                        beat0 = cmac_tx_axis_tdata;
                    end else if (seen == 1) begin
                        beat1 = cmac_tx_axis_tdata;
                    end else if (seen == 2) begin
                        beat2 = cmac_tx_axis_tdata;
                    end else if(seen==3)begin
                        beat3 = cmac_tx_axis_tdata;
                    end else begin
                        beat4 = cmac_tx_axis_tdata;
                    end
                    seen = seen + 1;
                end
                timeout = timeout + 1;
            end

            if (seen != 5) begin
                axi_read(16'hd004, rd_science);
                axi_read(16'h0904, rd_pfb_status);
                axi_read(16'h0920, rd_pfb_frames);
                axi_read(16'h0304, rd_spec_packets);
                axi_read(16'hb008, rd_spec_frames);
                axi_read(16'hb704, rd_cmac_source);
                $display("top production SPEC timeout debug: science=0x%08x pfb_status=0x%08x pfb_frames=%0d spec_packets=%0d spec_frames=%0d cmac_source=0x%08x spec_udp_seen=%0d mux_seen=%0d slice_seen=%0d adc_beat_idx=%0d spec_valid=%b spec_ready=%b mux_valid=%b mux_ready=%b slice_valid=%b slice_ready=%b",
                         rd_science, rd_pfb_status, rd_pfb_frames, rd_spec_packets, rd_spec_frames, rd_cmac_source,
                         spec_udp_seen, mux_seen, slice_seen, adc_beat_idx,
                         dut.wide_spec_live_cmac_tvalid, dut.wide_spec_live_cmac_tready,
                         dut.cmac_mux_axis_tvalid, dut.cmac_mux_axis_tready,
                         cmac_tx_axis_tvalid, dut.cmac_tx_axis_tready);
            end
            `TB_CHECK_EQ(seen, 5, "top production SPEC v6 CMAC header beats observed")
            `TB_CHECK_EQ(beat0[0*8 +: 8], 8'h08, "top production SPEC dst mac byte0")
            `TB_CHECK_EQ(beat0[5*8 +: 8], 8'hb2, "top production SPEC dst mac byte5")
            `TB_CHECK_EQ(beat0[12*8 +: 8], 8'h08, "top production SPEC ethertype high")
            `TB_CHECK_EQ(beat0[13*8 +: 8], 8'h00, "top production SPEC ethertype low")
            `TB_CHECK_EQ(beat0[34*8 +: 8], 8'h0f, "top production SPEC udp src port high")
            `TB_CHECK_EQ(beat0[35*8 +: 8], 8'ha8, "top production SPEC udp src port low")
            `TB_CHECK_EQ(beat0[36*8 +: 8], 8'h10, "top production SPEC udp dst port high")
            `TB_CHECK_EQ(beat0[37*8 +: 8], 8'hd4, "top production SPEC udp dst port low")
            `TB_CHECK_EQ(beat0[42*8 +: 8], 8'h00, "top production SPEC T510 header bytes low")
            `TB_CHECK_EQ(beat0[43*8 +: 8], 8'h01, "top production SPEC T510 header bytes high")
            `TB_CHECK_EQ(beat0[44*8 +: 8], 8'h06, "top production SPEC T510 version low")
            `TB_CHECK_EQ(beat0[46*8 +: 8], 8'h30, "top production SPEC T510 magic byte0")
            `TB_CHECK_EQ(beat0[49*8 +: 8], 8'h54, "top production SPEC T510 magic byte3")
            `TB_CHECK_EQ(beat1[(98-64)*8 +: 8], 8'h00, "top production SPEC quant low")
            `TB_CHECK_EQ(beat1[(100-64)*8 +: 8], 8'h08, "top production SPEC ninput low")
            `TB_CHECK_EQ(beat1[(102-64)*8 +: 8], 8'h01, "top production SPEC time_count low")
            `TB_CHECK_EQ(beat1[(104-64)*8 +: 8], 8'h00, "top production SPEC chan_count low")
            `TB_CHECK_EQ(beat1[(105-64)*8 +: 8], 8'h01, "top production SPEC chan_count high")
            `TB_CHECK_EQ(beat1[(106-64)*8 +: 8], 8'h00, "top production SPEC payload bytes byte0")
            `TB_CHECK_EQ(beat1[(107-64)*8 +: 8], 8'h20, "top production SPEC payload bytes byte1")
            `TB_CHECK_EQ(beat1[(114-64)*8 +: 8], 8'h10, "top production SPEC block_count low")
            `TB_CHECK_EQ(beat1[(116-64)*8 +: 8], 8'h00, "top production SPEC block_index low")
            `TB_CHECK_EQ(beat1[(118-64)*8 +: 8], 8'h00, "top production SPEC nchan byte0")
            `TB_CHECK_EQ(beat1[(119-64)*8 +: 8], 8'h10, "top production SPEC nchan byte1")
            `TB_CHECK_EQ(beat1[(120-64)*8 +: 8], 8'h01, "top production SPEC product byte0")
            `TB_CHECK_EQ(beat1[(121-64)*8 +: 8], 8'hf1, "top production SPEC product byte1")
            spec_status_byte1 = beat1[(123-64)*8 +: 8];
            `TB_CHECK((spec_status_byte1 & 8'h01) == 8'd0, "top production SPEC FFT-only status bit cleared")
            `TB_CHECK((spec_status_byte1 & 8'h02) != 8'd0, "top production SPEC AA100 status bit")
            `TB_CHECK((spec_status_byte1 & 8'h04) != 8'd0, "top production SPEC PFB-active status bit")
            `TB_CHECK_EQ(beat2[0*8 +: 8], 8'h08, "top production SPEC taps low")
            `TB_CHECK_EQ(beat2[1*8 +: 8], 8'h00, "top production SPEC taps high")
            `TB_CHECK_EQ(beat2[(170-128)*8+:64],64'd0,"top reset correction model ID")
            `TB_CHECK_EQ(beat2[(178-128)*8+:64],64'd0,"top reset correction model tag")
            `TB_CHECK_EQ(beat3[(194-192)*8+:32],32'd1,"top reset correction spectrum valid")
            `TB_CHECK_EQ(beat3[(198-192)*8+:32],32'd0,"top reset correction config CRC")
            `TB_CHECK_EQ(beat3[(202-192)*8+:64],64'd0,"top fixed model reference")
            `TB_CHECK_EQ(beat3[(210-192)*8+:64],64'hffffffffffffffff,"top fixed model has no dynamic expiry")
            `TB_CHECK_EQ(beat3[(218-192)*8+:64],64'd0,"top source epoch")
            `TB_CHECK_EQ(beat3[(226-192)*8+:64],64'd0,"top fixed source segment")
            `TB_CHECK_EQ(beat3[(234-192)*8+:64],64'd18,"top v6 receiver session")
            `TB_CHECK_EQ(beat3[(242-192)*8+:64],64'd7,"top v6 sky mapping")
            `TB_CHECK_EQ({beat4[15:0],beat3[511:464]},START_SAMPLE0,"top v6 time anchor across Ethernet beat boundary")
            `TB_CHECK_EQ(beat4[(290-256)*8+:64],64'h0000000400000000,"top v6 relative external quality")
        end
    endtask

    task automatic run_production_spec_cmac;
        reg [31:0] rd;
        begin
            reset_dut();
            axi_write(16'h0020, 32'h0000_0002);
            axi_write(16'h0008, 32'd0);
            axi_write(32'h0000_b000, 32'h0000_0016);
            axi_write(32'h0000_d008, 32'd1);
            axi_write(32'h0000_d00c, 32'd2);
            axi_write(32'h0000_d010, 32'd100_000_000);
            axi_write(32'h0000_d014, 32'd2);
            axi_write(32'h0000_d018, 32'd31_457);
            load_unity_pfb_coefficients();
            axi_write(16'h0900, 32'h0000_0003);
            axi_write(16'h000c, 32'h0000_0001);
            wait_for_state(4'd6);
            s_axis_adc_tvalid = 1'b1;
            check_production_context=1;
            collect_science_spec_cmac_frame();
            s_axis_adc_tvalid = 1'b0;
            `TB_CHECK(!dut.correction_receive_fault,"80MHz continuous ADC accepted without loss")

            axi_read(16'h0304, rd);
            `TB_CHECK(rd > 32'd0, "top production SPEC packet counter increments")
            axi_read(16'h0338, rd);
            `TB_CHECK((rd < 32'd4096) && (rd[7:0] == 8'd0), "top production SPEC chan0 is a valid 256-channel block")
            axi_write(32'h0000_b130, 32'd0);
            axi_read(32'h0000_b140, rd);
            `TB_CHECK(rd > 32'd0, "top production SPEC route 0 hit")
            // The physical ADC cannot stall: block the consumer and prove
            // that lost input revokes science and requests STOP even in fixed mode.
            @(negedge clk);force dut.correction_ingress_ready=0;s_axis_adc_tvalid=1;
            repeat(20)@(negedge clk);
            `TB_CHECK(dut.correction_receive_fault,"ADC loss latched as terminal fault")
            `TB_CHECK(dut.science_stop_sync[1],"ADC loss requests observation stop")
            release dut.correction_ingress_ready;s_axis_adc_tvalid=0;
        end
    endtask

    task automatic check_tracking_fine;
        integer fraction,negative;
        reg signed [31:0] code,expected;
        reg signed [63:0] magnitude,whole;
        begin
            // Independently round the magnitude, including both half ties.
            // Exercise the actual top-level function for every Q16 fraction.
            for(negative=0;negative<2;negative=negative+1)
                for(fraction=0;fraction<65536;fraction=fraction+1) begin
                    code=(negative ? -32'sd1114112 : 32'sd1114112)+fraction;
                    magnitude=code<0 ? -$signed({{32{code[31]}},code}) : code;
                    whole=(magnitude+32768)>>>16;
                    if(code<0) whole=-whole;
                    expected=code-(whole<<<16);
                    if(dut.tracking_fine(code)!==expected)
                        $fatal(1,"fine split mismatch code %h expected %h",code,expected);
                end
        end
    endtask

    // Control integration only: no coefficient-table load or FFT numerical
    // claim. The complete numbered PFB/CDC path has its own focused bench.
    task automatic check_integrity_control;
        reg [511:0] first_record;
        reg [63:0] expected_time;
        reg [31:0] rd;
        integer polls;
        begin
            reset_dut();
            axi_write(16'h0020,32'd2);axi_write(16'h0008,32'd0);
            axi_write(16'hb000,32'h16);axi_write(16'hd008,32'd2);axi_write(16'hd00c,32'd2);
            axi_write(16'h000c,32'd1);wait_for_state(4'd6);
            @(negedge clk);s_axis_adc_tvalid=1;
            repeat(80)@(negedge clk);
            `TB_CHECK(!dut.integrity_adc_record[0],"continuous physical ADC input has no integrity fault")
            expected_time=s_axis_adc_sample0+4;integrity_inject_gap=1;
            @(negedge clk);integrity_inject_gap=0;
            repeat(3)@(negedge clk);
            `TB_CHECK(dut.integrity_adc_record[0],"top ADC missing beat sets first fault")
            `TB_CHECK_EQ(dut.integrity_adc_record[191:128],expected_time,"top ADC exact expected physical time")
            `TB_CHECK_EQ(dut.integrity_adc_record[255:192],expected_time+4,"top ADC exact actual physical time")
            first_record=dut.integrity_adc_record;
            repeat(160)@(negedge clk);
            `TB_CHECK(!dut.streaming,"integrity fault must keep observation stopped")
            `TB_CHECK_EQ({dut.integrity_adc_record[511:64],dut.integrity_adc_record[31:0]},
                {first_record[511:64],first_record[31:0]},"fault must not auto-rearm and erase first evidence")
            axi_write(16'h000c,32'd4);repeat(20)@(negedge clk);
            `TB_CHECK_EQ(dut.integrity_adc_record[255:128],first_record[255:128],"explicit STOP preserves first times")
            axi_read(16'hed10,rd);`TB_CHECK_EQ(rd,32'h494e5431,"top diagnostic magic")
            axi_read(16'hed14,rd);`TB_CHECK_EQ(rd,32'd2,"top diagnostic version")
            axi_read(16'hed18,rd);`TB_CHECK_EQ(rd,32'd8,"top diagnostic slots")
            axi_read(16'hed20,rd);`TB_CHECK_EQ(rd,32'd15,"top diagnostic capabilities")
            axi_write(16'hed04,32'd1);polls=0;rd=0;
            while(rd!=2 && polls<50)begin axi_read(16'hed00,rd);polls=polls+1;end
            `TB_CHECK_EQ(rd,32'd2,"top coherent diagnostic snapshot acknowledges both domains")
            axi_read(16'hee10,rd);`TB_CHECK_EQ(rd,expected_time[31:0],"snapshot expected low32")
            axi_read(16'hee14,rd);`TB_CHECK_EQ(rd,expected_time[63:32],"snapshot expected high32")
            axi_read(16'hee18,rd);`TB_CHECK_EQ(rd,(expected_time+4)&64'hffffffff,"snapshot actual low32")
            @(negedge clk);s_axis_adc_tvalid=0;
            axi_write(16'h000c,32'd8);repeat(32)@(negedge clk);
            `TB_CHECK(!dut.integrity_adc_record[0] && !dut.integrity_coarse_record[0] &&
                !dut.integrity_cdc_record[0] && !dut.integrity_fft_record[0] &&
                !dut.integrity_pack_record[0] && !dut.integrity_packet_record[0] &&
                !dut.integrity_fifo_write_record[0] && !dut.integrity_fifo_read_record[0],"explicit reset clears all fault domains")
            axi_write(16'h000c,32'd1);wait_for_state(4'd6);
            // Inject a post-CDC discontinuity directly at that boundary. This
            // proves the fault CDC/stop connection without loading a PFB table.
            @(negedge cmac_clk);integrity_injected_time=64'h0000000100010000;
            force dut.spec_feng_cmac_tvalid=1'b1;force dut.spec_feng_cmac_tready=1'b1;
            force dut.spec_feng_cmac_extra=dut.static_extra;
            force dut.spec_feng_cmac_sample0=integrity_injected_time;
            @(negedge cmac_clk);integrity_injected_time=integrity_injected_time+40964;
            @(negedge cmac_clk);force dut.spec_feng_cmac_tvalid=1'b0;
            repeat(2)@(negedge cmac_clk);
            release dut.spec_feng_cmac_tvalid;release dut.spec_feng_cmac_tready;release dut.spec_feng_cmac_sample0;
            release dut.spec_feng_cmac_extra;
            repeat(12)@(negedge clk);
            `TB_CHECK(dut.integrity_cdc_record[0],"post-CDC whole-frame time jump sets first fault")
            `TB_CHECK(dut.science_stop_sync[1],"CMAC first fault crosses to observation controller")
            `TB_CHECK(dut.u_station_sync_scheduler.stop_pulse,"common-PPS scheduler receives the same integrity stop")
            `TB_CHECK(!dut.streaming,"post-CDC fault stops active observation")
            axi_write(16'heb10,32'd19);axi_write(16'heb04,32'd1);
            repeat(32)@(negedge clk);
            `TB_CHECK_EQ(dut.receiver_context[63:0],64'd19,"new receiver identity actually applies")
            `TB_CHECK(!dut.integrity_adc_record[0] && !dut.integrity_cdc_record[0],"new receiver identity clears old fault records")
            `TB_CHECK(!dut.streaming,"new receiver configuration alone must not restart an errored observation")
        end
    endtask

    initial begin
        if($test$plusargs("INTEGRITY_CONTROL_ONLY"))begin
            check_integrity_control();
            `TB_PASS("tb_t510_fengine_top_integrity_control")
        end
        if($test$plusargs("TIME_CONTEXT_ONLY"))begin
            reset_dut();
            check_stop_and_abort_flush_both_domains();
            force dut.corrected_spec_extra={V6_WIRING_PROBE,1344'd0};
            #1;
            $display("CONTEXT_WIDTHS extra=%0d packet_side=%0d",$bits(dut.corrected_spec_extra),$bits(dut.pfb_spec_cmac_sideband));
            `TB_CHECK_EQ(dut.corrected_spec_extra[1344+:64],64'd18,"top v6 egress probe source")
            `TB_CHECK_EQ(dut.pfb_spec_cmac_sideband[704+:512],V6_WIRING_PROBE,"top full v6 egress wiring before PFB load")
            release dut.corrected_spec_extra;
            `TB_PASS("tb_t510_fengine_top_time_context")
        end
        if($test$plusargs("COARSE_CONTEXT_ONLY"))begin
            reset_dut();
            axi_write(16'h0020,32'd2);axi_write(16'h0008,32'd0);
            axi_write(16'hb000,32'h16);axi_write(16'hd008,32'd1);
            axi_write(16'hd00c,32'd2);axi_write(16'hd010,32'd100000000);
            axi_write(16'hd014,32'd2);axi_write(16'hd018,32'd31457);
            axi_write(16'h000c,32'd1);wait_for_state(4'd6);
            check_production_context=1;s_axis_adc_tvalid=1;
            wait(dut.spec_feng_cmac_tvalid);@(negedge cmac_clk);
            `TB_CHECK_EQ(dut.spec_feng_cmac_extra[1344+:64],64'd18,"top coarse and input CDC context")
            `TB_PASS("tb_t510_fengine_top_coarse_context")
        end
        check_tracking_fine();
        check_stop_and_abort_flush_both_domains();
        check_default_waits_without_pps();
        run_production_spec_cmac();
        `TB_PASS("tb_t510_fengine_top_smoke")
    end

    initial begin
        if($test$plusargs("INTEGRITY_CONTROL_ONLY"))begin
            #80000;$fatal(1,"top integrity control timeout");
        end else if($test$plusargs("TIME_CONTEXT_ONLY"))begin
            #10000;$fatal(1,"top time-context check timeout");
        end else if($test$plusargs("COARSE_CONTEXT_ONLY"))begin
            #60000;$fatal(1,"top coarse/context check timeout");
        end else if($test$plusargs("PFB_STREAM_LOAD"))begin
            #600000;$fatal(1,"top stream-loaded integration timeout");
        end else begin
            #4000000;$fatal(1,"top full-bus integration timeout");
        end
    end

endmodule
