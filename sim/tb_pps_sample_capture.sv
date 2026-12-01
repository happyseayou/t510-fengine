`timescale 1ns/1ps
module tb_pps_sample_capture;
    reg adc_clk=0,ctrl_clk=0,rst=0,pps=0,lock=1,wr=0;
    reg [63:0] sample0=0;reg [7:0] addr=0;wire [31:0] data;wire valid;
    always #5 adc_clk=~adc_clk;always #4 ctrl_clk=~ctrl_clk;
    always @(posedge adc_clk)if(rst)sample0<=sample0+4;
    pps_sample_capture dut(.adc_clk(adc_clk),.adc_rst_n(rst),.pps_in(pps),.reference_locked(lock),.adc_sample0(sample0),
      .ctrl_clk(ctrl_clk),.ctrl_rst_n(rst),.wr_en(wr),.wr_addr(addr),.rd_addr(addr),.wr_data(32'd1),.wr_strb(4'hf),.rd_data(data),.time_valid(valid));
    task snapshot;
        begin @(negedge ctrl_clk);addr=4;wr=1;@(negedge ctrl_clk);wr=0;repeat(12)@(posedge ctrl_clk);end
    endtask
    reg [63:0] edge_sample;
    initial begin
      repeat(8)@(negedge adc_clk);rst=1;repeat(8)@(negedge adc_clk);edge_sample=sample0;pps=1;
      repeat(6)@(negedge adc_clk);pps=0;repeat(5)@(negedge adc_clk);
      if(!valid)$fatal(1,"PPS not valid");snapshot();addr=8;#1;
      if(data!==edge_sample[31:0])$fatal(1,"PPS sample mapping differs: %d %d",data,edge_sample);
      addr=16;#1;if(data!==1)$fatal(1,"PPS sequence");
      addr=40;#1;if(data<=edge_sample[31:0])$fatal(1,"current ADC snapshot was confused with last PPS edge");
      lock=0;repeat(4)@(posedge adc_clk);if(valid)$fatal(1,"unlocked reference still valid");
      snapshot();addr=0;#1;if(data[2]!==0)$fatal(1,"snapshot time remained valid");
      $display("PASS PPS atomic capture, fixed synchronization latency and reference loss");$finish;
    end
    initial begin #10000;$fatal(1,"timeout");end
endmodule
