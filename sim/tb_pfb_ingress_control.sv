`timescale 1ns/1ps
module tb_pfb_ingress_control;
 reg clk=0,rst_n=0,clear=0,accept=0,enabled=1,ev=0;
 always #1.5515 clk=~clk;
 reg [1407:0] side=0;wire [1407:0] held;
 reg [15:0] clips=0;wire [255:0] counts;wire [31:0] tiles;
 feng_ingress_frame_metadata meta(.clk(clk),.rst_n(rst_n),.clear(clear),.accept(accept),.side(side),.frame_side(held));
 feng_pfb_clip_statistics stats(.clk(clk),.rst_n(rst_n),.clear(clear),.enabled(enabled),.event_valid(ev),.component_clip(clips),.counts(counts),.tiles(tiles));
 integer words=0,checks=0,cycles=0;reg [31:0]rng=32'h9ab17853;
 reg [1407:0]expect_hold=0,pending_side=0;
 reg expect_valid=0,meta_pending=0,event_pending=0,tile_pending=0;
 integer expect_count[0:7],increment[0:7];integer expect_tiles=0;
 function automatic [1407:0] value(input integer n);
  for(integer w=0;w<44;w=w+1)value[w*32+:32]=(n*32'h71a538b9)^w;
 endfunction
 always @(posedge clk) begin
  if(!rst_n || clear)begin words=0;meta_pending=0;expect_valid=0;event_pending=0;expect_tiles=0;for(integer a=0;a<8;a=a+1)expect_count[a]=0;end
  else begin
   if(meta_pending)begin expect_hold=pending_side;expect_valid=1;end
   meta_pending=accept && words%1024==0;pending_side=side;
   if(accept)words=words+1;
   if(event_pending && tile_pending)expect_tiles=expect_tiles+1;
   for(integer a=0;a<8;a=a+1)begin
    if(!enabled)expect_count[a]=0;
    else if(event_pending)expect_count[a]=expect_count[a]+increment[a];
    increment[a]=int'(clips[a*2])+int'(clips[a*2+1]);
   end
   event_pending=enabled && ev;tile_pending=|clips;
  end
  #0.001;
  if(expect_valid && held!==expect_hold)$fatal(1,"frame description mismatch word%0d",words);
  if(rst_n)begin
   for(integer a=0;a<8;a=a+1)if(counts[a*32+:32]!==expect_count[a])$fatal(1,"clip event count mismatch lane%0d",a);
   if(tiles!==expect_tiles)$fatal(1,"tile event count mismatch");
   checks=checks+1;
  end
 end
 initial begin
  repeat(5)@(negedge clk);rst_n=1;
  for(integer n=0;n<30000;n=n+1)begin
   @(negedge clk);rng={rng[30:0],rng[31]^rng[21]^rng[1]^rng[0]};
   accept=rng[2:0]!=0;side=value(n);clips=rng[23:8];ev=rng[5:3]!=0;
   clear=n==12345;enabled=!(n>20000 && n<20010);
  end
  @(negedge clk);accept=0;ev=0;repeat(5)@(negedge clk);
  $display("PASS PFB ingress control: %0d checks, first-word ownership, gaps, clear, registered clipping events and stalls",checks);$finish;
 end
 initial begin #200000;$fatal(1,"control test timeout");end
endmodule
