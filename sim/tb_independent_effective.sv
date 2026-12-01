`include "tb_common.svh"
// Only the receiver or sky mapping identity changes; the legacy correction
// ID, tag, CRC and source epoch stay identical. A new observation must not
// inherit the previous observation's effective time.
module tb_independent_effective;
    logic clk=0,rst_n=0,valid=0;always #5 clk=~clk;
    logic [11:0] bin=0;logic [1919:0] side=0;wire [1919:0] out_side;
    wire out_valid;logic [143:0] re_coeff={8{18'd65536}};
    logic [63:0] expected[0:63];integer sent=0,seen=0;
    feng_spectral_rotate #(.SIDE_W(1920)) dut(.cfg_clk(clk),.coeff_write(1'b0),.coeff_bank(1'b0),
        .coeff_index(16'd0),.coeff_data(18'd0),.clk(clk),.rst_n(rst_n),.clear(1'b0),.request(1'b0),.cfg_id(64'd0),
        .s_data(256'd0),.s_bin(bin),.s_side(side),.s_valid(valid),.s_last(1'b0),
        .dynamic_mode(1'b1),.dynamic_re(re_coeff),.dynamic_im(144'd0),.m_side(out_side),.m_valid(out_valid));
    always @(negedge clk)if(out_valid)begin
        `TB_CHECK_EQ(out_side[255:192],expected[seen],"effective time belongs to actual receiver/time context")
        seen=seen+1;
    end
    task frame(input [63:0] session,mapping,time0,effective,input [31:0] flags);
        begin
            for(integer i=0;i<4;i=i+1)begin
                @(negedge clk);valid=1;bin=i;side=0;
                side[63:0]=time0;side[127:64]=5;side[191:128]=77;
                side[319:288]=flags;side[511:448]=19;side[1344]=1;
                side[1408+:64]=session;side[1472+:64]=mapping;
                expected[sent]=effective;sent=sent+1;
            end
            @(negedge clk);valid=0;
        end
    endtask
    initial begin
        repeat(3)@(negedge clk);rst_n=1;
        frame(18,7,100,100,1);frame(18,7,200,100,1);
        frame(20,7,300,0,2);frame(20,7,400,400,1);frame(20,7,500,400,1);
        frame(20,8,600,600,1);frame(20,8,700,600,1);
        wait(seen==sent);`TB_PASS("tb_independent_effective")
    end
    initial begin #10000;$fatal(1,"independent effective timeout");end
endmodule
