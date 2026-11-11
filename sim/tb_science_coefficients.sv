`timescale 1ns/1ps
module tb_science_coefficients;
    reg clk=0;always #5 clk=~clk;
    reg rst_n=0,clear=0,valid=0,last=0;
    reg [255:0] data=0;reg [11:0] bin=0;reg [1407:0] side=0;
    wire [255:0] result;wire [11:0] result_bin;wire [1407:0] result_side;
    wire result_valid,result_last;wire [143:0] re,im;
    reg [1679:0] stimulus[0:127];reg [287:0] expected[0:127];
    integer sent=0,received=0,cycle=0;
    science_spectral_coefficients dut(.clk(clk),.rst_n(rst_n),.clear(clear),
        .s_data(data),.s_bin(bin),.s_side(side),.s_valid(valid),.s_last(last),
        .m_data(result),.m_bin(result_bin),.m_side(result_side),.m_valid(result_valid),.m_last(result_last),
        .coefficients_re(re),.coefficients_im(im));
    initial begin
        $readmemh("science_coeff_stimulus.mem",stimulus);$readmemh("science_coeff_expected.mem",expected);
        repeat(4) @(negedge clk);rst_n=1;
        while(sent<128) begin
            @(negedge clk);cycle=cycle+1;valid=(cycle%7)!=0;
            if(valid) begin side=stimulus[sent][1679:272];data=stimulus[sent][271:16];bin=stimulus[sent][11:0];last=sent==127;sent=sent+1;end
        end
        @(negedge clk);valid=0;last=0;
        repeat(40) @(negedge clk);
        if(received!=128) $fatal(1,"coefficient count %0d",received);
        $display("PASS science coefficients: 1024 lane/bin rotations and metadata, bubbles, signed frequency");$finish;
    end
    always @(negedge clk) if(result_valid) begin
        if({im,re}!==expected[received]) $fatal(1,"coefficient mismatch row %0d actual %h expected %h",received,{im,re},expected[received]);
        if(result!==stimulus[received][271:16] || result_bin!==stimulus[received][11:0] || result_side!==stimulus[received][1679:272])
            $fatal(1,"data/metadata alignment mismatch row %0d",received);
        if(result_last!==(received==127)) $fatal(1,"last mismatch");
        received=received+1;
    end
    initial begin #20000;$fatal(1,"timeout");end
endmodule
