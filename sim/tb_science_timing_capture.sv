`timescale 1ns/1ps
module tb_science_timing_capture;
    reg ctrl_clk=0,dac_clk=0,adc_clk=0;
    always #5 ctrl_clk=~ctrl_clk;always #7 dac_clk=~dac_clk;always #9 adc_clk=~adc_clk;
    reg ctrl_rst_n=0,dac_rst_n=0,adc_rst_n=0,wr_en=0;
    reg [7:0] wr_addr=0,rd_addr=0;reg [31:0] wr_data=0;reg [3:0] wr_strb=15;
    wire [31:0] rd_data;
    reg [1023:0] dac_data,adc_data;
    reg [63:0] dac_sample0=10000,adc_sample0=987654;
    reg dac_valid=1,adc_valid=1;
    science_timing_capture dut(.*);
    always @(posedge dac_clk) if(dac_rst_n) dac_sample0<=dac_sample0+4;
    always @(posedge adc_clk) if(adc_rst_n) adc_sample0<=adc_sample0+4;
    always @* begin
        for(integer c=0;c<8;c=c+1) for(integer i=0;i<4;i=i+1) begin
            dac_data[c*128+i*32+:32]=dac_sample0+i+1000*c;
            adc_data[i*256+c*32+:32]=adc_sample0+i+3000*c;
        end
    end
    task write(input [7:0] addr,input [31:0] value);
        begin @(negedge ctrl_clk);wr_addr=addr;wr_data=value;wr_en=1;@(negedge ctrl_clk);wr_en=0;end
    endtask
    task read(input [7:0] addr,output [31:0] value);
        begin @(negedge ctrl_clk);rd_addr=addr;repeat(3) @(negedge ctrl_clk);value=rd_data;end
    endtask
    reg [31:0] value,dac0,adc0;
    initial begin
        repeat(3) @(negedge ctrl_clk);ctrl_rst_n=1;dac_rst_n=1;adc_rst_n=1;
        write(16,3);write(20,5);write(24,4);write(4,1);
        // Writes during a capture must fail without changing the held channels.
        write(16,7);
        repeat(40) @(negedge ctrl_clk);
        read(8,value);if(value!==2) $fatal(1,"capture status %h",value);
        read(12,value);if(value!==1) $fatal(1,"busy mutation was not rejected");
        read(40,dac0);read(48,adc0);if(dac0==adc0) $fatal(1,"independent domains lost their time tags");
        for(integer i=0;i<16;i=i+1) begin
            write(28,i);read(32,value);if(value!==dac0+i+3000) $fatal(1,"DAC map/index %0d",i);
            read(36,value);if(value!==adc0+i+15000) $fatal(1,"ADC map/index %0d",i);
        end
        read(56,value);if(value!=4) $fatal(1,"DAC count");
        read(60,value);if(value!=4) $fatal(1,"ADC count");
        $display("PASS independent DAC/ADC timing capture, channel maps, busy fence");$finish;
    end
    initial begin #100000;$fatal(1,"capture timeout");end
endmodule
