`timescale 1ns/1ps
// Scalar Python oracle supplies numerical results. Scoreboard separately
// checks the fixed 26-clock latency, bubbles and in-flight reset/clear flush.
module tb_science_cordic_vectors;
    reg clk=0; always #5 clk=~clk;
    reg rst_n=0,clear=0,valid=0;
    reg [63:0] phase=0;
    wire result_valid;
    wire signed [17:0] re,im;
    reg [99:0] vectors[0:16383];
    reg [35:0] expected_in=0, expected[0:25];
    reg [25:0] expected_valid=0;
    integer sent=0,checked=0,cycle=0,j;
    science_cordic dut(.clk(clk),.rst_n(rst_n),.clear(clear),
        .s_valid(valid),.phase_u64(phase),.m_valid(result_valid),
        .cos_q16(re),.sin_q16(im));
    always @(posedge clk) begin
        expected[0]<=expected_in;
        for(j=1;j<26;j=j+1) expected[j]<=expected[j-1];
        if(!rst_n || clear) expected_valid<=0;
        else expected_valid<={expected_valid[24:0],valid};
        #1;
        if(result_valid!==expected_valid[25]) $fatal(1,"CORDIC latency/flush mismatch");
        if(result_valid) begin
            if({im,re}!==expected[25]) $fatal(1,"CORDIC numeric mismatch at result %0d",checked);
            checked=checked+1;
        end
    end
    initial begin
        $readmemh("science_cordic_vectors.mem",vectors);
        repeat(4) @(negedge clk);rst_n=1;
        while(sent<16384) begin
            @(negedge clk);cycle=cycle+1;
            clear=(cycle==1000);rst_n=(cycle!=2000);
            valid=(cycle%7!=0) && !clear && rst_n;
            if(valid) begin
                phase=vectors[sent][99:36];expected_in=vectors[sent][35:0];sent=sent+1;
            end
        end
        @(negedge clk);valid=0;
        repeat(30) @(negedge clk);
        if(checked<16300 || checked>=16384) $fatal(1,"unexpected flushed/result count %0d",checked);
        $display("PASS CORDIC 16384 oracle vectors, checked=%0d, quadrant edges, latency, bubbles, reset/clear",checked);
        $finish;
    end
    initial begin #300000;$fatal(1,"timeout");end
endmodule
