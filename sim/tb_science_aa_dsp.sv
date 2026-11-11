`timescale 1ns/1ps
module tb_science_aa_dsp;
    reg clk=0;always #5 clk=~clk;
    reg ce=1;
    reg started=0;
    reg signed [15:0] a=0,b=0;
    reg [31:0] rng=32'h73a51c29;
    wire signed [32:0] product[0:12];
    reg signed [63:0] expected[0:12][0:2];
    reg [2:0] valid=0;
    integer checked=0;
    function automatic signed [17:0] coefficient(input integer n);
        case(n)
            0:coefficient=41510;1:coefficient=-13284;2:coefficient=7343;
            3:coefficient=-4631;4:coefficient=3043;5:coefficient=-2006;
            6:coefficient=1301;7:coefficient=-817;8:coefficient=490;
            9:coefficient=-277;10:coefficient=144;11:coefficient=-67;
            default:coefficient=27;
        endcase
    endfunction
    generate for(genvar g=0;g<13;g=g+1) begin : lane
        science_aa_pair_product #(.COEFF(coefficient(g))) dut(.clk(clk),.ce(ce),.a(a),.b(b),.product(product[g]));
    end endgenerate
    always @(posedge clk) if(ce) begin
        valid<=started ? {valid[1:0],1'b1} : 3'd0;
        for(integer k=0;k<13;k=k+1) begin
            expected[k][0]<=($signed(a)*64'sd1+$signed(b))*coefficient(k);
            expected[k][1]<=expected[k][0];expected[k][2]<=expected[k][1];
        end
    end
    always @(negedge clk) if(valid[2]) begin
        for(integer k=0;k<13;k=k+1) begin
            if($signed(product[k])!==expected[k][2])
                $fatal(1,"DSP pre-add mismatch coeff=%0d got=%0d expected=%0d",coefficient(k),$signed(product[k]),expected[k][2]);
            checked=checked+1;
        end
    end
    initial begin
        // The official UNISIM glbl model asserts startup GSR for 100 ns.
        repeat(16)@(negedge clk);started=1;
        for(integer i=0;i<4096;i=i+1) begin
            @(negedge clk);#1;
            rng=rng^(rng<<13);rng=rng^(rng>>17);rng=rng^(rng<<5);
            ce=i<32 || rng[2:0]!=0;
            case(i%8)
                0:begin a=-32768;b=-32768;end
                1:begin a=32767;b=32767;end
                2:begin a=-32768;b=32767;end
                3:begin a=32767;b=-32768;end
                default:begin a=rng[15:0];b=rng[31:16];end
            endcase
        end
        repeat(5)@(negedge clk);
        $display("PASS AA DSP pre-adder %0d comparisons: all 13 coefficients, IQ16 endpoints, three CE stages and stalls",checked);$finish;
    end
    initial begin #100000;$fatal(1,"DSP test timeout");end
endmodule
