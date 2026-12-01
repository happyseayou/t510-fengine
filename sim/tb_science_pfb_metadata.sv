`timescale 1ns/1ps
module tb_science_pfb_metadata;
reg clk=0,rst_n=0,clear=0,capture=0;
always #5 clk=~clk;
reg[10751:0]frames=0;wire[1343:0]extra;wire[31:0]flags;
wire[2055:0]keys;wire[31:0]checked_flags;wire ready;
generate for(genvar t=0;t<8;t=t+1) begin
 assign keys[t*257+:257]={frames[t*1344+1280],frames[t*1344+384+:64],frames[t*1344+192+:64],frames[t*1344+:128]};
end endgenerate
feng_window_check_pipeline pipeline(.clk(clk),.rst_n(rst_n),.clear(clear),.capture(capture),.keys(keys),.flags(checked_flags),.ready(ready));
feng_window_metadata dut(.frames(frames),.extra(extra),.invalid_flags(flags));
task valid_window;begin frames=0;for(integer i=0;i<8;i=i+1)begin frames[i*1344+224+:32]=1;frames[i*1344+384+:64]=9;frames[i*1344+64+:64]=77;frames[i*1344+192+:32]=42;end end endtask
task check(input[31:0]expected);reg[10751:0]saved;begin
 saved=frames;
 #1;if(extra[255:224]!==expected)$fatal(1,"PFB metadata expected%0d got%0d",expected,extra[255:224]);
 @(negedge clk);capture=1;@(negedge clk);capture=0;frames=~saved;
 if(ready)$fatal(1,"window result became ready too early");
 @(negedge clk);if(ready)$fatal(1,"window comparison bypassed capture stage");
 @(negedge clk);
 if(!ready || checked_flags!==expected)$fatal(1,"pipelined compact window mismatch expected %h got %h",expected,checked_flags);
 frames=saved;
end endtask
initial begin
 repeat(3)@(negedge clk);rst_n=1;
 valid_window();check(1);
 frames[1344+384+:64]=10;check(2); // fixed id0, new source epoch
 valid_window();for(integer i=0;i<8;i=i+1)frames[i*1344+1280]=1;
 frames[1344+:64]=2;check(1); // continuous approved dynamic model
 frames[1344+192+:32]=43;check(2);
 valid_window();frames[1344+:64]=2;check(2); // fixed parameter transition
 valid_window();frames[3*1344+224+:32]=4;check(4);
 for(integer n=0;n<1000;n=n+1)begin
  valid_window();
  for(integer t=0;t<8;t=t+1)begin
   frames[t*1344+1280]=n[0];
   frames[t*1344+512+:64]={$random,$random}; // numeric payload is not an identity key
   frames[t*1344+768+:64]={$random,$random};
  end
  frames[(n%8)*1344+:64]=64'hdeadbeef00000001;
  check(n[0]?1:2);
 end
 // Clear an in-flight check: readiness must be revoked even when old flags
 // happen to equal the new window. The next capture must work independently.
 @(negedge clk);capture=1;@(negedge clk);capture=0;clear=1;
 @(negedge clk);clear=0;if(ready)$fatal(1,"clear retained ready window");
 valid_window();check(1);
 $display("PASS PFB compact pipelined metadata: 1007 windows, fixed/source transitions, dynamic segments, numeric payload independence and clear");$finish;
end
endmodule
