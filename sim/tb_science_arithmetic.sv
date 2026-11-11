`timescale 1ns/1ps
module tb_science_arithmetic;
    reg clk=0;always #5 clk=~clk;
    reg [63:0] a=0,b=0;
    wire [63:0] sum;wire equal,greater;
    science_add64_pipeline add(.clk(clk),.a(a),.b(b),.sum(sum));
    science_compare64_pipeline cmp(.clk(clk),.a(a),.b(b),.equal(equal),.greater(greater));
    reg [63:0] previous_sum;reg previous_equal,previous_greater,have_previous=0;
    integer n;
    initial begin
        for(n=0;n<4096;n=n+1) begin
            @(negedge clk);
            case(n)
                0:begin a=64'hffffffffffffffff;b=1;end
                1:begin a=64'h0000ffff0000ffff;b=64'hffff0000ffff0001;end
                2:begin a=64'h8000000000000000;b=64'h8000000000000000;end
                3:begin a=64'hffffffff00000000;b=64'h00000000ffffffff;end
                default:begin a={$random,$random};b=n%7==0 ? a : {$random,$random};end
            endcase
            @(posedge clk);#1;
            if(have_previous && (sum!==previous_sum || equal!==previous_equal || greater!==previous_greater))
                $fatal(1,"pipelined arithmetic mismatch at vector %0d",n);
            previous_sum=a+b;previous_equal=a==b;previous_greater=a>b;have_previous=1;
        end
        @(posedge clk);#1;
        if(sum!==previous_sum || equal!==previous_equal || greater!==previous_greater)$fatal(1,"final vector mismatch");
        $display("PASS 4096 full-width arithmetic vectors: carry, unsigned order, modulo wrap, two-cycle alignment");
        $finish;
    end
endmodule
