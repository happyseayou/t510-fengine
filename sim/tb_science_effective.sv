`timescale 1ns/1ps
module tb_science_effective;
reg clk=0;always #5 clk=~clk;
reg rst_n=0,clear=0,valid=0,last=0,mode=1;reg[11:0]bin=0;reg[1407:0]side=0;reg[255:0]data=0;
wire[1407:0]out_side;wire[11:0]out_bin;wire out_valid;wire[255:0]out_data;
reg[143:0]re_coeff=0;wire[143:0]im_coeff=0;
reg[63:0]expected[0:127];integer sent=0,seen=0;
feng_spectral_rotate #(.SIDE_W(1408)) dut(.cfg_clk(clk),.coeff_write(1'b0),.coeff_bank(1'b0),.coeff_index(16'd0),.coeff_data(18'd0),
 .clk(clk),.rst_n(rst_n),.clear(clear),.request(1'b0),.cfg_id(64'd0),.ack(),.effective_sample0(),.clip_counts(),
 .s_data(data),.s_bin(bin),.s_side(side),.s_valid(valid),.s_last(last),.dynamic_mode(mode),.dynamic_re(re_coeff),.dynamic_im(im_coeff),
 .m_data(out_data),.m_bin(out_bin),.m_side(out_side),.m_valid(out_valid),.m_last());
// Expectation belongs to the source packet, independently of pipeline latency.
always @(negedge clk) if(out_valid)begin
 if(out_side[255:192]!==expected[seen])$fatal(1,"effective[%0d] bin%0d expected%0d got%0d",seen,out_bin,expected[seen],out_side[255:192]);
 if(out_data!==data)$fatal(1,"unity rotation changed payload");seen=seen+1;
end
task send_frame(input[63:0]model,input[63:0]epoch,input[63:0]time0,input[31:0]flags,input[63:0]effective);
begin
 for(integer i=0;i<4;i=i+1)begin
 @(negedge clk);valid=1;bin=i;side=0;side[63:0]=time0;side[127:64]=model;side[191:128]=77;
 side[255:192]=999;side[319:288]=flags;side[511:448]=epoch;side[1344]=1;
 expected[sent]=effective;sent=sent+1;
 end
 @(negedge clk);valid=0;
end endtask
initial begin
 for(integer a=0;a<8;a=a+1)begin re_coeff[a*18+:18]=65536;data[a*32+:32]={16'd123,16'd456};end
 repeat(3)@(negedge clk);rst_n=1;
 send_frame(1,9,100,2,0);send_frame(1,9,200,1,200);send_frame(1,9,300,1,200);
 send_frame(2,9,400,4,0);send_frame(2,9,500,1,500);send_frame(2,10,600,2,0);send_frame(2,10,700,1,700);
 wait(seen==sent);
 // Back-to-back new models on bin zero exercise the pending-time bypass;
 // follow with the final model again, whose first effective time must freeze.
 for(integer n=0;n<32;n=n+1)begin
  @(negedge clk);valid=1;bin=0;side=0;side[63:0]=10000+n;
  side[127:64]=100+n;side[191:128]=77;side[319:288]=1;side[511:448]=11;side[1344]=1;
  expected[sent]=10000+n;sent=sent+1;
 end
 @(negedge clk);valid=0;
 send_frame(131,11,20000,1,10031);
 send_frame(132,12,0,1,0);send_frame(132,12,999,1,0);
 wait(seen==sent);$display("PASS dynamic effective: first VALID bin0 bypass, all bins consistent, transition and epoch reset");$finish;
end
initial begin #10000;$fatal(1,"timeout");end
endmodule
