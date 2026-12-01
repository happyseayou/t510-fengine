`timescale 1ns/1ps
module tb_pfb_ring_window;
 reg clk=0,rst_n=0,clear=0,advance=0;
 always #1.5515 clk=~clk;
 wire [23:0] pointers;wire pending;reg queued=0;
 reg [2:0] reference[0:7];reg [2:0] oldest;
 reg [31:0]rng=32'hb372e91a;integer checks=0;
 feng_ring_window_pointers dut(.clk(clk),.rst_n(rst_n),.clear(clear),.advance(advance),.pointers(pointers),.pending(pending));
 always @(posedge clk)begin
  if(!rst_n || clear)begin queued=0;for(integer t=0;t<8;t=t+1)reference[t]=t;end
  else begin
   if(queued)begin
   oldest=reference[0];
   for(integer t=0;t<7;t=t+1)reference[t]=reference[t+1];
   reference[7]=oldest;
   end
   queued=advance;
  end
  #0.001;
  if(pending!==queued)$fatal(1,"window commit pending mismatch");
  for(integer t=0;t<8;t=t+1)if(pointers[t*3+:3]!==reference[t])$fatal(1,"window order mismatch tap%0d",t);
  checks=checks+1;
 end
 initial begin
  repeat(5)@(negedge clk);rst_n=1;
  for(integer n=0;n<20000;n=n+1)begin
   @(negedge clk);rng={rng[30:0],rng[31]^rng[21]^rng[1]^rng[0]};advance=rng[0];clear=rng[15:4]==0;
  end
  $display("PASS cyclic window: %0d independent shift-array comparisons, wrap, stalls and clear",checks);$finish;
 end
 initial begin #100000;$fatal(1,"window test timeout");end
endmodule
