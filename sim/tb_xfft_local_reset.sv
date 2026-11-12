`timescale 1ns/1ps
// Interface peer only: this is a reset/handshake test, not an FFT oracle.
// Real XFFT arithmetic remains covered by the official-model build gate.
module t510_fengine_xfft_4096_lane (
    input wire aclk,aresetn,
    input wire [15:0] s_axis_config_tdata,
    input wire s_axis_config_tvalid,output wire s_axis_config_tready,
    input wire [31:0] s_axis_data_tdata,
    input wire s_axis_data_tvalid,s_axis_data_tlast,output wire s_axis_data_tready,
    output wire [31:0] m_axis_data_tdata,output wire [23:0] m_axis_data_tuser,
    output wire m_axis_data_tvalid,m_axis_data_tlast,
    output wire [7:0] m_axis_status_tdata,output wire m_axis_status_tvalid,
    output wire event_frame_started,event_tlast_unexpected,event_tlast_missing,
    output wire event_fft_overflow,event_data_in_channel_halt
);
    integer age=0,accepted=0;
    always @(posedge aclk) begin
        if(!aresetn) begin age<=0;accepted<=0;end
        else if(s_axis_config_tvalid) begin
            age<=age+1;
            if(s_axis_config_tready) accepted<=accepted+1;
        end
    end
    assign s_axis_config_tready=aresetn && age>=s_axis_config_tdata[3:1];
    assign s_axis_data_tready=aresetn;
    assign m_axis_data_tdata=s_axis_data_tdata;
    assign m_axis_data_tuser=0;
    assign m_axis_data_tvalid=aresetn && s_axis_data_tvalid;
    assign m_axis_data_tlast=s_axis_data_tlast;
    assign m_axis_status_tdata=0;
    assign m_axis_status_tvalid=0;
    assign event_frame_started=m_axis_data_tvalid;
    assign event_tlast_unexpected=0;assign event_tlast_missing=0;
    assign event_fft_overflow=0;assign event_data_in_channel_halt=0;
endmodule

module tb_xfft_local_reset;
    reg clk=0;always #5 clk=~clk;
    reg reset_n=0,cfg_valid=0,data_valid=0,last=0;
    reg [255:0] config_data=0,data=0;
    wire cfg_ready,data_ready,out_valid,out_last;
    wire [255:0] out_data;wire [7:0] done;
    wire [7:0] released;wire [31:0] accepted[0:7];
    t510_fengine_xfft_4096_8lane_streaming dut(
        .aclk(clk),.aresetn(reset_n),.s_axis_config_tdata(config_data),
        .s_axis_config_tvalid(cfg_valid),.s_axis_config_tready(cfg_ready),
        .s_axis_data_tdata(data),.s_axis_data_tvalid(data_valid),.s_axis_data_tlast(last),.s_axis_data_tready(data_ready),
        .m_axis_data_tdata(out_data),.m_axis_data_tvalid(out_valid),.m_axis_data_tlast(out_last),
        .m_axis_data_tready(1'b1),.m_axis_status_tready(1'b1),.config_done_debug(done));
    genvar g;
    generate for(g=0;g<8;g=g+1) begin: observe
        assign released[g]=dut.gen_lane_xfft[g].local_aresetn;
        assign accepted[g]=dut.gen_lane_xfft[g].u_lane_xfft.accepted;
    end endgenerate
    initial begin
        for(integer lane=0;lane<8;lane=lane+1) config_data[8+lane*12+:12]=lane;
        config_data[7:0]=8'hff;
        for(integer epoch=0;epoch<3;epoch=epoch+1) begin
            @(negedge clk);reset_n=0;cfg_valid=1;data_valid=1;
            #1;if(cfg_ready || data_ready || out_valid || released!=0)$fatal(1,"reset did not mask interfaces");
            repeat(4)@(negedge clk);
            data_valid=0;reset_n=1;
            @(posedge clk);#1;
            if(released!=0 || cfg_ready || data_ready)$fatal(1,"lane reset released before two clocks");
            @(posedge clk);#1;if(released!==8'hff)$fatal(1,"lane release was not simultaneous");
            wait(cfg_ready);@(posedge clk);#1;
            for(integer lane=0;lane<8;lane=lane+1)
                if(accepted[lane]!==1)$fatal(1,"configuration repeated/missing lane %0d count %0d",lane,accepted[lane]);
            @(negedge clk);cfg_valid=0;
            for(integer beat=0;beat<8;beat=beat+1) begin
                data={8{32'h1f005500+beat}};last=beat==7;data_valid=1;
                #1;if(!data_ready || !out_valid || out_data!==data || out_last!==last)$fatal(1,"steady throughput changed");
                @(negedge clk);
            end
            // Assert between clock edges while traffic is live.
            #2;reset_n=0;#1;
            if(released!=0 || data_ready || out_valid)$fatal(1,"asynchronous assertion leaked output");
            repeat(3)@(negedge clk);data_valid=0;
        end
        $display("PASS eight local XFFT resets: asynchronous assertion, two-edge release, staggered configuration and full throughput");$finish;
    end
    initial begin #10000;$fatal(1,"reset test timeout");end
endmodule
