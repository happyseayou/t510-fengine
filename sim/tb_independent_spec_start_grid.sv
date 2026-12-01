`timescale 1ns/1ps
module tb_independent_spec_start_grid;
    logic clk=0;
    always #5 clk=~clk;

    logic rst_n=0, arm=0, input_valid=0, rate160=0, align_grid=1;
    logic expect_fault=0;
    logic [63:0] adc_tick=0, target_tick=0, expected_first=0, stride=0;
    wire [63:0] rate_tick, ingress_tick, ingress_reference, frame_tick, model_reference;
    wire adc_ready, rate_valid, rate_ready, ingress_valid, ingress_ready, grid_valid, grid_ready;
    wire frame_accept, armed, active, invalid, ready;
    integer frames_seen=0, beats_seen=0;

    // Keep the production rate selector and timestamp pipeline, with one
    // FIR lane and zero payloads. The real circular buffer generates frame
    // boundaries based on admitted beats, rather than test-generated pulses.
    science_rate_selector #(.NINPUT(1)) rate_selector (
        .clk(clk),.rst_n(rst_n),.clear(1'b0),.sample_rate_mode(rate160 ? 2'd1 : 2'd2),
        .align_pair_phase(armed && align_grid),.pair_phase(model_reference[2]),
        .s_axis_tdata(128'd0),.s_axis_tuser(32'd0),.s_axis_sample0(adc_tick),
        .s_axis_tvalid(input_valid),.s_axis_tlast(1'b0),.s_axis_tready(adc_ready),
        .m_axis_sample0(rate_tick),.m_axis_tvalid(rate_valid),.m_axis_tready(rate_ready),
        .m_axis_tdata(),.m_axis_tuser(),.m_axis_tlast(),.aa100_active(),.aa100_primed(),
        .aa100_coeff_version(),.output_beat_count(),.dropped_beat_count()
    );
    feng_correction_ingress ingress (
        .clk(clk),.rst_n(rst_n),.clear(1'b0),.sample_rate_mode(rate160 ? 2'd1 : 2'd2),
        .s_data(1024'd0),.s_sample0(rate_tick),.s_valid(rate_valid),.s_ready(rate_ready),
        .m_data(),.m_sample0(ingress_tick),.m_reference_sample0(ingress_reference),
        .m_valid(ingress_valid),.m_ready(ingress_ready)
    );
    feng_spec_start_grid grid (
        .clk(clk),.rst_n(rst_n),.clear(1'b0),.model_armed(armed && align_grid),
        .rate160(rate160),.reference_tick(model_reference),.sample0(ingress_tick),
        .s_valid(ingress_valid),.s_ready(ingress_ready),.m_valid(grid_valid),.m_ready(grid_ready)
    );
    feng_coarse_delay #(.PREPARED_REFERENCE(1)) coarse_delay (
        .clk(clk),.rst_n(rst_n),.clear(1'b0),.dynamic_selected(armed),.dynamic_valid(ready),
        .dynamic_extra(1344'd0),.static_extra(1344'd0),.static_source_epoch(64'd0),
        .frame_accept(frame_accept),.frame_sample0(frame_tick),.request(1'b0),
        .cfg_delay(256'd0),.cfg_id(64'd0),.cfg_tag(64'd0),.cfg_crc(32'd0),
        .sample_rate_mode(rate160 ? 2'd1 : 2'd2),.s_data(1024'd0),.s_sample0(ingress_tick),
        .s_reference_sample0(ingress_reference),.s_valid(grid_valid),.s_ready(grid_ready),
        .m_data(),.m_sample0(),.m_extra(),.m_valid(),.m_ready(1'b1)
    );
    science_f_model #(.ABSOLUTE_TIME(1)) model (
        .clk(clk),.rst_n(rst_n),.arm_toggle(arm),.cancel_toggle(1'b0),.reset_toggle(1'b0),
        .time_valid(1'b1),.target_origin_sample0(target_tick),.frame_accept(frame_accept),
        .frame_sample0(frame_tick),.pending(1'b1),.next_tag(64'd1),.next_id(64'd1),
        .next_ref(target_tick),.next_until(target_tick+64'd640000000),
        .next_epoch(64'd9),.next_source_id(64'd11),.next_crc(32'd42),
        .next_rate(rate160 ? 32'd160 : 32'd320),.next_delay(512'd0),
        .next_delay_rate(512'd0),.next_phase(512'd0),.next_phase_rate(512'd0),
        .take(),.armed(armed),.active(active),.expired(),.time_invalid(invalid),
        .origin_sample0(),.model_id(),.model_tag(),.source_epoch(),.source_model_id(),
        .reference_sample0(model_reference),.valid_until_sample0(),.model_ready(ready),
        .config_crc(),.delay_q16(),.phase_u64(),.coarse_changed()
    );

    always @(posedge clk) begin
        if (input_valid && !adc_ready) $fatal(1,"startup discard backpressured the ADC");
        if (rst_n && input_valid) adc_tick <= adc_tick + 64'd4;
        if (rst_n && grid_valid && grid_ready) begin
            if (align_grid && beats_seen==0 && ingress_tick!=expected_first)
                $fatal(1,"first physical sample=%0d expected=%0d",ingress_tick,expected_first);
            beats_seen=beats_seen+1;
        end
        if (rst_n && frame_accept) begin
            if (!expect_fault &&
                (!ready || frame_tick!=expected_first+stride*frames_seen))
                $fatal(1,"wrong model-aligned frame: tick=%0d frame=%0d ready=%0d",
                    frame_tick,frames_seen,ready);
            frames_seen=frames_seen+1;
        end
    end

    task automatic check_start(input bit narrow, input bit enable_alignment,
                               input bit late, input [63:0] target);
        begin
            @(negedge clk);
            rst_n=0; arm=0; input_valid=0;
            rate160=narrow; align_grid=enable_alignment; target_tick=target;
            stride=narrow ? 64'd8192 : 64'd4096;
            expected_first=target+(late ? stride : 64'd0);
            // Nonzero residue from immediate START. In narrow mode the
            // FIR's unaligned first pair would be on the opposite parity.
            adc_tick=late ? target+64'd4 : target-64'd20608;
            frames_seen=0; beats_seen=0; expect_fault=late || !enable_alignment;
            repeat(6) @(negedge clk);
            rst_n=1;
            repeat(25) @(negedge clk);
            arm=1;
            repeat(12) @(negedge clk);
            if (!armed || model_reference!=target) $fatal(1,"model failed to arm");
            input_valid=1;
            if (expect_fault) begin
                wait(invalid);
                @(negedge clk);
                if (active || !invalid) $fatal(1,"incorrect origin did not fail closed");
            end else begin
                wait(frames_seen>=3);
                @(negedge clk);
                if (!active || invalid) $fatal(1,"aligned observation failed after startup");
            end
        end
    endtask

    initial begin
        check_start(1,0,0,64'h10001_1a7c); // Reproduce the old arbitrary-grid fault.
        check_start(0,1,0,64'h10001_173c);
        check_start(1,1,0,64'h10001_1a7c);
        check_start(1,1,0,64'h10001_1a78);
        check_start(1,1,1,64'h10001_1a7c); // Late schedules still fail closed.
        $display("PASS: tb_independent_spec_start_grid");
        $finish;
    end
    initial begin #1700000; $fatal(1,"start-grid test timeout"); end
endmodule
