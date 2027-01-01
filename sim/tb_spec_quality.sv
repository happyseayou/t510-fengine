`timescale 1ns/1ps
// Directed queue tests use short transforms. Only accepted last beats delimit
// spectra, so this also exercises bubbles and back-to-back transform boundaries.
module tb_spec_quality;
    logic clk=0, rst_n=0, clear=0;
    logic fir_valid=0, fir_last=0, fft_valid=0, fft_last=0;
    logic [15:0] component_clip=0;
    logic [7:0] fft_overflow=0;
    wire [15:0] masks;
    wire fault;
    always #2 clk=~clk;
    feng_spectrum_quality dut(.*);

    task automatic tick(input logic fv, fl, input logic [15:0] hits,
                        input logic ov, ol, input logic [7:0] fft, fir);
        begin
            @(negedge clk);
            fir_valid=fv; fir_last=fl; component_clip=hits;
            fft_valid=ov; fft_last=ol; fft_overflow=fft;
            @(posedge clk);
            if(ov && masks !== {fft,fir}) $fatal(1,"wrong quality %h expected %h",masks,{fft,fir});
            #1;
            if(fault) $fatal(1,"unexpected metadata fault");
        end
    endtask
    initial begin
        repeat(3) @(negedge clk);
        rst_n=1;
        tick(1,0,16'h0001,0,0,0,0);
        tick(0,1,16'hffff,0,0,0,0);
        tick(1,1,16'h8000,0,0,0,0);
        tick(1,1,16'h0000,0,0,0,0);
        tick(1,1,16'h0030,1,0,8'h42,8'h81);
        tick(0,0,0,1,1,8'h42,8'h81);
        tick(0,0,0,1,1,0,0);
        tick(0,0,0,1,1,8'h01,8'h04);
        // Repeated wrap with independent I/Q flags on all eight lanes.
        for(integer i=0;i<48;i=i+1) begin
            tick(1,1,16'd1<<(i%16),0,0,0,0);
            tick(0,0,0,0,0,0,0);
            tick(0,0,0,1,1,8'd1<<(i%8),8'd1<<((i%16)/2));
        end
        @(negedge clk); fft_valid=1; fft_last=0;
        @(negedge clk); if(!fault) $fatal(1,"missing underflow");
        fft_valid=0; clear=1;
        @(negedge clk); clear=0;
        repeat(16) tick(1,1,0,0,0,0,0);
        tick(1,1,16'hffff,0,0,0,0);
        tick(0,0,0,1,1,0,0);
        tick(1,1,0,0,0,0,0);
        @(negedge clk); fir_valid=0;
        @(negedge clk); if(!fault) $fatal(1,"missing overflow");
        clear=1;
        @(negedge clk); clear=0;
        tick(1,1,0,0,0,0,0);
        tick(0,0,0,0,0,0,0);
        tick(0,0,0,1,1,0,0);
        $display("PASS: tb_spec_quality");
        $finish;
    end
endmodule
