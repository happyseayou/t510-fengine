`timescale 1ns/1ps
module tb_science_fir_add;
    reg clk=0;always #5 clk=~clk;
    reg signed [39:0] a=0,b=0;
    wire signed [39:0] sum;
    reg signed [39:0] expected;
    integer n;
    science_fir_add dut(.*);
    initial begin
        for(n=0;n<4096;n=n+1) begin
            @(negedge clk);
            case(n)
                0:begin a=40'h7fffffffff;b=1;end
                1:begin a=40'h8000000000;b=-1;end
                2:begin a=40'hffffffffff;b=1;end
                3:begin a=40'h8000000000;b=40'h8000000000;end
                default:begin a={$random,$random};b={$random,$random};end
            endcase
            expected=a+b;
            @(posedge clk);#1;
            if(sum!==expected)$fatal(1,"40-bit FIR sum/latency mismatch at %0d",n);
        end
        $display("PASS 4096 signed 40-bit FIR adds: exact wrap and unchanged one-cycle latency");$finish;
    end
endmodule
