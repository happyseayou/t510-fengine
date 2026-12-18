`include "tb_common.svh"
// Metadata/transport only: zero FIR coefficients and the fast FFT simulation
// model deliberately make no FFT numerical or gain qualification claim.
module tb_spec_timing_integrity;
    localparam [63:0] BASE=64'h80000000fffff00c;
    localparam [63:0] OLD_SESSION=64'h8000000000000011,NEW_SESSION=64'h8000000000000022;
    localparam [63:0] MAPPING=64'h800000000000001d;
    logic adc_clk=0,clk=0,rst_n=0,enable=0;
    always #6.25 adc_clk=~adc_clk;
    always #1.5515 clk=~clk;
    logic send=0;integer sent=0,seen=0,cycles=0,source_cycles=0,filled=0,cdc_seen=0;
    wire drive=send && source_cycles%17!=3 && source_cycles%31!=4;
    wire [1023:0] numbered_word;
    generate for(genvar w=0;w<32;w=w+1)begin: numbered
        assign numbered_word[w*32+:32]=32'h71ad38b9^(sent*32+w);
    end endgenerate
    always @(negedge adc_clk)source_cycles=source_cycles+1;

    logic [1855:0] input_extra;
    wire [63:0] input_sample0=BASE+sent*64'd4;
    always_comb begin
        input_extra=0;input_extra[63:0]=100;input_extra[127:64]=200;
        input_extra[223:192]=42;input_extra[255:224]=1;
        input_extra[447:384]=19;input_extra[511:448]=sent/1024<8 ? 77 : 78;input_extra[1280]=1;
        input_extra[1344+:64]=sent/1024<12 ? OLD_SESSION : NEW_SESSION;
        input_extra[1408+:64]=MAPPING;input_extra[1472+:64]=BASE;
        input_extra[1536+:64]=1790000000;input_extra[1600+:64]=123;
        input_extra[1664+:64]=sent/1024<8 ? BASE : BASE+32768;
        input_extra[1728+:64]=sent/1024<8 ? BASE+32768 : BASE+640000000;
        input_extra[1792+:64]=64'h0000010200000001;
    end
    wire input_ready,pfb_valid,pfb_ready;wire [1023:0] pfb_data;wire [1919:0] pfb_side;
    axis_correction_descriptor_fifo #(.SIDE_W(1920)) ingress(
        .s_clk(adc_clk),.s_rst_n(rst_n),.s_clear(1'b0),.s_axis_tdata(numbered_word),
        .s_axis_tside({input_extra,input_sample0}),.s_axis_tvalid(drive),.s_axis_tready(input_ready),
        .m_clk(clk),.m_rst_n(rst_n),.m_clear(1'b0),.m_axis_tdata(pfb_data),.m_axis_tside(pfb_side),
        .m_axis_tvalid(pfb_valid),.m_axis_tready(pfb_ready));
    always @(posedge adc_clk)if(drive && input_ready)sent<=sent+1;
    logic coeff_load_start=0,coeff_write=0,coeff_commit=0;
    logic [14:0] coeff_index=0;
    wire [31:0] coeff_status,coeff_errors,overflow,halt,xfft_errors;
    wire [1855:0] out_extra;wire [1023:0] out_data;wire [63:0] out_sample0;
    wire out_valid,out_ready;wire [31:0] packet_chan0,output_level;
    wire [15:0] packet_count,packet_times;
    pfb_channelizer #(.EXTRA_W(1856)) dut(.clk(clk),.rst_n(rst_n),.enable(enable),.clear(1'b0),
        .cfg_taps(16'd8),.cfg_fft_shift(16'h0556),.cfg_gain({8{17'd4096}}),.cfg_chan0(32'd0),
        .cfg_chan_count(16'd256),.cfg_time_count(16'd1),.coeff_load_start(coeff_load_start),
        .coeff_commit(coeff_commit),.coeff_abort(1'b0),.coeff_write(coeff_write),.coeff_requested_taps(4'd8),
        .coeff_index(coeff_index),.coeff_data(18'sd0),.coeff_id(32'h617a),.coeff_status(coeff_status),.coeff_error_count(coeff_errors),
        .s_axis_extra(pfb_side[1919:64]),.m_axis_extra(out_extra),
        .correction_cfg_clk(clk),.correction_coeff_write(1'b0),.correction_coeff_bank(1'b0),
        .correction_coeff_index(16'd0),.correction_coeff_data(18'd0),.correction_request(1'b0),.correction_id(64'd0),
        .s_axis_tdata(pfb_data),.s_axis_sample0(pfb_side[63:0]),.s_axis_tvalid(pfb_valid && enable),.s_axis_tready(pfb_ready),
        .m_axis_tdata(out_data),.m_axis_sample0(out_sample0),.m_axis_tvalid(out_valid),.m_axis_tready(out_ready),
        .overflow_count(overflow),.data_halt_count(halt),.xfft_event_count(xfft_errors),.output_fifo_level(output_level),
        .packet_chan0(packet_chan0),.packet_chan_count(packet_count),.packet_time_count(packet_times));
    wire [1215:0] output_side={out_extra[1855:1344],out_extra[511:0],32'd0,16'h0556,16'd8,packet_times,packet_count,packet_chan0,out_sample0};
    wire valid;wire [1215:0] side;wire [1023:0] data;
    wire sink_ready=cycles%17<11;
    axis_spec_descriptor_fifo #(.SIDE_W(1216)) egress(
        .s_clk(clk),.s_rst_n(rst_n),.s_clear(1'b0),.s_axis_tdata(out_data),.s_axis_tside(output_side),
        .s_axis_tvalid(out_valid),.s_axis_tready(out_ready),.wr_level_words(output_level),
        .m_clk(adc_clk),.m_rst_n(rst_n),.m_clear(1'b0),.m_axis_tdata(data),.m_axis_tside(side),
        .m_axis_tvalid(valid),.m_axis_tready(sink_ready));
    wire [511:0] write_record,read_record;
    feng_spec_fifo_integrity #(.STAGE(6)) write_probe(
        .clk(clk),.rst_n(rst_n),.clear(1'b0),.new_observation(1'b0),.half_rate(1'b0),
        .valid(out_valid),.ready(out_ready),.sample0(output_side[63:0]),.chan0(output_side[95:64]),
        .model_id(output_side[192+:64]),.receive_session_id(output_side[704+:64]),
        .sync_generation(64'd0),.record(write_record));
    feng_spec_fifo_integrity #(.STAGE(7)) read_probe(
        .clk(adc_clk),.rst_n(rst_n),.clear(1'b0),.new_observation(1'b0),.half_rate(1'b0),
        .valid(valid),.ready(sink_ready),.sample0(side[63:0]),.chan0(side[95:64]),
        .model_id(side[192+:64]),.receive_session_id(side[704+:64]),
        .sync_generation(64'd0),.record(read_record));
    // Independent sample scoreboard at both sides of the input serializer.
    // A zero FIR keeps this a transport diagnostic, never FFT qualification.
    always @(posedge clk) if(rst_n && enable)begin
        if(pfb_valid && pfb_ready)begin
            for(integer w=0;w<32;w=w+1)
                if(pfb_data[w*32+:32] !== (32'h71ad38b9^(cdc_seen*32+w)))
                    $fatal(1,"CDC numbered payload mismatch word%0d lane%0d",cdc_seen,w);
            if(pfb_side[63:0] !== BASE+cdc_seen*64'd4)
                $fatal(1,"CDC timestamp mismatch word%0d",cdc_seen);
            cdc_seen=cdc_seen+1;
        end
        if(dut.u_feng_channelizer_4096.fill_cell_fire)begin
            for(integer lane=0;lane<8;lane=lane+1)
                if(dut.u_feng_channelizer_4096.fill_cell[lane*32+:32] !== (32'h71ad38b9^(filled*8+lane)))
                    $fatal(1,"PFB serializer numbered payload mismatch cell%0d lane%0d",filled,lane);
            if(dut.u_feng_channelizer_4096.fill_bin_idx !== (filled%4096))
                $fatal(1,"PFB fill index mismatch cell%0d",filled);
            filled=filled+1;
        end
    end
    integer frame,word_index;logic [31:0] expected_flags;
    always @(posedge adc_clk)begin
        cycles=cycles+1;
        if(valid && sink_ready)begin
            frame=seen/1024;word_index=seen%1024;expected_flags=frame>=5 && frame<12 ? 2 : 1;
            `TB_CHECK_EQ(data,1024'd0,"zero-input payload survives the whole pipeline")
            `TB_CHECK_EQ(side[63:0],BASE+frame*64'd4096,"PFB uses oldest-frame logical reference with nonzero remainder")
            `TB_CHECK_EQ(side[95:64],(word_index/64)*256,"all sixteen frequency blocks remain in order")
            `TB_CHECK_EQ(side[447:416],expected_flags,"mixed receiver windows are excluded exactly")
            `TB_CHECK_EQ(side[704+:64],frame<12 ? OLD_SESSION : NEW_SESSION,"receiver identity follows data through FFT and both CDCs")
            `TB_CHECK_EQ(side[640+:64],frame<8 ? 64'd77 : 64'd78,"normal source continuation follows oldest-frame time")
            `TB_CHECK_EQ(side[768+:64],MAPPING,"sky mapping retains uint64 precision")
            `TB_CHECK_EQ(side[832+:64],BASE,"sample anchor is immutable")
            `TB_CHECK_EQ(side[896+:64],64'd1790000000,"sky seconds are immutable")
            `TB_CHECK_EQ(side[960+:64],64'd123,"sky fraction is immutable")
            `TB_CHECK_EQ(side[1024+:64],frame<8 ? BASE : BASE+64'd32768,"source interval start survives PFB")
            `TB_CHECK_EQ(side[1088+:64],frame<8 ? BASE+64'd32768 : BASE+64'd640000000,"source interval end survives PFB")
            `TB_CHECK_EQ(side[1152+:64],64'h0000010200000001,"source and time quality are preserved")
            seen=seen+1;
        end
    end
    initial begin
        repeat(12)@(negedge clk);rst_n=1;repeat(80)@(negedge clk);
        coeff_load_start=1;@(negedge clk);coeff_load_start=0;
        for(integer i=0;i<32768;i=i+1)begin coeff_write=1;coeff_index=i;@(negedge clk);end
        coeff_write=0;repeat(2)@(negedge clk);coeff_commit=1;@(negedge clk);coeff_commit=0;
        repeat(10)@(negedge clk);
        `TB_CHECK(coeff_status[0] && coeff_errors==0,"zero filter committed for transport test")
        enable=1;@(negedge adc_clk);send=1;
        wait(sent==20*1024);@(negedge adc_clk);send=0;
        wait(seen==13*1024);repeat(200)@(negedge adc_clk);
        `TB_CHECK_EQ(seen,13*1024,"twenty inputs produce exactly thirteen complete PFB windows")
        `TB_CHECK_EQ(overflow,0,"no PFB overflow")
        `TB_CHECK_EQ(xfft_errors,0,"no FFT transport errors")
        `TB_CHECK_EQ(filled,20*4096,"all numbered samples reached frame RAM")
        `TB_CHECK_EQ(cdc_seen,20*1024,"all numbered words crossed CDC exactly")
        `TB_CHECK_EQ(write_record,512'd0,"healthy PFB output has no FIFO write faults")
        `TB_CHECK_EQ(read_record,512'd0,"backpressure has no FIFO read faults")
        `TB_PASS("tb_spec_timing_integrity")
    end
    initial begin #1000000;$fatal(1,"PFB transport timeout sent %0d seen %0d",sent,seen);end
endmodule
