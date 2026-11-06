`timescale 1ns/1ps
module tb_xfft_reset_clock;
    reg clk=0; always #5 clk=~clk;
    reg reset_n=0,config_valid=0;
    reg [255:0] config_data=0;
    wire ready; wire [7:0] done;
    integer bad=0,before_edges=0,observed_edges=0;
    t510_fengine_xfft_4096_8lane_streaming dut(
        .aclk(clk),.aresetn(reset_n),.s_axis_config_tdata(config_data),
        .s_axis_config_tvalid(config_valid),.s_axis_config_tready(ready),
        .s_axis_data_tdata(256'd0),.s_axis_data_tvalid(1'b0),.s_axis_data_tlast(1'b0),
        .m_axis_data_tready(1'b1),.m_axis_status_tready(1'b1),.config_done_debug(done));
    always @(posedge dut.lane_aclk)observed_edges=observed_edges+1;
    initial begin
        if($value$plusargs("BAD=%d",bad))begin end
        repeat(32)@(negedge clk);
        dut.sim_clock_enable=0;before_edges=observed_edges;
        repeat(512)@(negedge clk);
        if(observed_edges!=before_edges)$fatal(1,"paused vendor clocks still toggled");
        if(bad==1)begin reset_n=1;#2;$fatal(1,"missing release guard");end
        dut.sim_clock_enable=1;
        if(bad==2)begin repeat(2)@(negedge clk);reset_n=1;#2;$fatal(1,"missing reset-edge guard");end
        repeat(16)@(negedge clk);reset_n=1;
        if(bad==3)begin @(negedge clk);dut.sim_clock_enable=0;#2;$fatal(1,"missing active-clock guard");end
        config_data[7:0]=8'hff;
        for(integer k=0;k<8;k=k+1)config_data[8+k*12+:12]=12'h556;
        config_valid=1;
        repeat(32)@(negedge clk);
        config_valid=0;
        if(done!==8'hff)$fatal(1,"real XFFT configuration failed after clock resume");
        $display("PASS real eight-lane reset clock pause/resume and configuration");$finish;
    end
    initial begin #20000;$fatal(1,"clock guard test timeout");end
endmodule
