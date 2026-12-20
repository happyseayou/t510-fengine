`timescale 1ns/1ps
module tb_spec_packet_integrity;
    reg clk=0,m_clk=0,rst_n=0,clear=0,new_observation=0;
    always #5 clk=~clk;
    always #3 m_clk=~m_clk;
    reg valid=0;
    wire ready;
    reg [63:0] sample0=64'h2000000000000000;
    reg [31:0] chan0=0;
    reg [511:0] correction=512'd1<<224,independent=20;
    wire [511:0] first_error;
    wire [31:0] built;
    reg [16*32-1:0] route_chan0=0;
    reg [16*8-1:0] route_endpoint=0;
    integer scenario=0,token_count=0;
    spec_udp_cmac512 #(.HEADER_VERSION(6),.N_ENDPOINTS(24),.N_SPEC_ROUTES(16)) dut(
        .s_clk(clk),.s_rst_n(rst_n),.s_clear(clear),.enable(1'b1),.drop_on_route_miss(1'b1),
        .integrity_new_observation(new_observation),.integrity_record(first_error),
        .correction_extra(correction),.independent_extra(independent),
        .board_id(16'd1),.global_input0(16'd0),.epoch_mode(16'd2),.packet_flags(16'd0),
        .unix_seconds(64'd0),.pps_count(64'd1),.sync_generation(64'd11),
        .sync_observation_tag(64'd12),.sync_metadata(64'd0),.sync_status(64'd0),
        .spec_quant(34'd0),.quant_mode(16'd0),.scale_mode(16'd0),.scale_id(32'd1),
        .spec_chan0(chan0),.spec_chan_count(16'd256),.spec_time_count(16'd1),
        .spec_nchan(16'd4096),.spec_taps(16'd8),.spec_fft_shift(16'd0),
        .spec_sample_rate_hz(32'd320000000),.spec_status_flags(32'd0),.chan_split(32'd2048),
        .src_mac(48'h020000000001),.src_ip(32'h0a000101),.endpoint_enable(24'hffffff),
        .endpoint_ip_vec({24{32'h0a000110}}),.endpoint_mac_vec({24{48'h4cbb472b426e}}),
        .endpoint_src_port_vec({24{16'd4000}}),.endpoint_dst_port_vec({24{16'd4308}}),
        .spec_route_enable(16'hffff),.spec_route_chan0_vec(route_chan0),
        .spec_route_chan_count_vec({16{16'd256}}),.spec_route_endpoint_vec(route_endpoint),
        .s_axis_tdata(1024'd0),.s_axis_sample0(sample0),.s_axis_tvalid(valid),.s_axis_tready(ready),
        .m_clk(m_clk),.m_rst_n(rst_n),.m_clear(clear),.m_axis_tdata(),.m_axis_tkeep(),
        .m_axis_tvalid(),.m_axis_tlast(),.m_axis_tready(1'b1),.frame_built_count(built));
    always @(posedge clk)if(rst_n && dut.token_wr_en)begin
        token_count=token_count+1;
        if(dut.token_din[1312+:32] !== (scenario==0 ? 32'd1 : 32'd64))
            $fatal(1,"packet %0d retained validity on final-beat fault: %h",scenario,dut.token_din[1312+:32]);
    end
    task automatic begin_observation;
        @(negedge clk);valid=0;clear=1;new_observation=1;
        repeat(8)@(negedge clk);
        clear=0;new_observation=0;sample0=64'h2000000000000000;chan0=0;
        correction=512'd1<<224;independent=20;
        repeat(8)@(negedge clk);
    endtask
    initial begin
        for(integer r=0;r<16;r=r+1)begin route_chan0[r*32+:32]=r*256;route_endpoint[r*8+:8]=r+8;end
        repeat(5)@(negedge clk);rst_n=1;
        for(scenario=0;scenario<5;scenario=scenario+1)begin
            begin_observation();
            for(integer beat=0;beat<64;beat=beat+1)begin
                if(beat==63)case(scenario)
                    1:sample0=sample0+4;
                    2:independent=21;
                    3:chan0=256;
                    4:correction[63:0]=99;
                    default:begin end
                endcase
                valid=1;
                do @(posedge clk);while(!ready);
                @(negedge clk);
            end
            valid=0;repeat(4)@(negedge clk);
            if(built!=1 || token_count!=scenario+1)$fatal(1,"packet did not complete exactly once");
            if(scenario==0 && first_error[0])$fatal(1,"normal packet falsely failed");
            if(scenario!=0 && (!first_error[0] || first_error[23:16]!=2 || first_error[31:24]!=0 ||
                first_error[415:352]!=20 || first_error[479:416]!=11 ||
                first_error[15:8]!=(scenario==1 ? 1 : scenario==3 ? 7 : 6)))
                $fatal(1,"packet error cause/identity not preserved");
        end
        $display("PASS packet integrity: final payload beat time, identity and channel faults invalidate the original token");
        $finish;
    end
    initial begin #1000000;$fatal(1,"packet integrity timeout");end
endmodule
