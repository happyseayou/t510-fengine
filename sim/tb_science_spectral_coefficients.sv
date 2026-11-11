`timescale 1ns/1ps
module tb_science_spectral_coefficients;
reg clk=0;always #5 clk=~clk;
reg rst_n=0,clear=0,valid=0,last=0;reg[255:0]data=0;reg[11:0]bin=0;reg[1407:0]side=0;
wire[255:0]out_data;wire[11:0]out_bin;wire[1407:0]out_side;wire out_valid,out_last;wire[143:0]re_coeff,im_coeff;
integer test_bins[0:5];integer seen=0,sent=0,expected_re,expected_im,actual_re,actual_im,signed_bin,fine;
real angle;localparam real PI=3.14159265358979323846;
science_spectral_coefficients dut(.clk(clk),.rst_n(rst_n),.clear(clear),.s_data(data),.s_bin(bin),.s_side(side),.s_valid(valid),.s_last(last),
 .m_data(out_data),.m_bin(out_bin),.m_side(out_side),.m_valid(out_valid),.m_last(out_last),.coefficients_re(re_coeff),.coefficients_im(im_coeff));
always @(negedge clk)if(out_valid)begin
 if(out_bin!==test_bins[seen] || out_data[31:0]!==seen+100 || out_side[63:0]!==seen+1000 || out_last!==(seen==5))$fatal(1,"coefficient/data/metadata latency mismatch %0d",seen);
 signed_bin=test_bins[seen]>=2048 ? test_bins[seen]-4096 : test_bins[seen];
 for(integer ch=0;ch<8;ch=ch+1)begin
  fine=-32768+8192*ch;angle=2.0*PI*(ch*0.25-fine/65536.0*signed_bin/4096.0);
  expected_re=$rtoi($cos(angle)*65536.0+($cos(angle)>=0?0.5:-0.5));
  expected_im=$rtoi($sin(angle)*65536.0+($sin(angle)>=0?0.5:-0.5));
  actual_re=$signed(re_coeff[ch*18+:18]);actual_im=$signed(im_coeff[ch*18+:18]);
  if(actual_re-expected_re>1||expected_re-actual_re>1||actual_im-expected_im>1||expected_im-actual_im>1)$fatal(1,"fine rotation sign/round mismatch bin%0d CH%0d got%0d,%0d expected%0d,%0d",signed_bin,ch,actual_re,actual_im,expected_re,expected_im);
 end
 seen=seen+1;
end
initial begin
 test_bins[0]=0;test_bins[1]=256;test_bins[2]=2047;test_bins[3]=2048;test_bins[4]=3840;test_bins[5]=4095;
 repeat(3)@(negedge clk);rst_n=1;
 for(integer i=0;i<6;i=i+1)begin
  @(negedge clk);valid=1;last=i==5;bin=test_bins[i];data=i+100;side=i+1000;
  for(integer ch=0;ch<8;ch=ch+1)begin side[576+ch*32+:32]=-32768+8192*ch;side[832+ch*64+:64]=(64'h4000000000000000*ch);end
 end
 @(negedge clk);valid=0;last=0;
 wait(seen==6);$display("PASS spectral coefficients: signed bins, eight lane phases/fine delays, fixed-point and metadata latency");$finish;
end
initial begin #10000;$fatal(1,"timeout");end
endmodule
