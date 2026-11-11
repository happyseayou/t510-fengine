`timescale 1ns/1ps
module tb_science_pfb_metadata;
reg[10751:0]frames=0;wire[1343:0]extra;wire[31:0]flags;
feng_window_metadata dut(.frames(frames),.extra(extra),.invalid_flags(flags));
task valid_window;begin frames=0;for(integer i=0;i<8;i=i+1)begin frames[i*1344+224+:32]=1;frames[i*1344+384+:64]=9;frames[i*1344+64+:64]=77;frames[i*1344+192+:32]=42;end end endtask
task check(input[31:0]expected);begin #1;if(extra[255:224]!==expected)$fatal(1,"PFB metadata expected%0d got%0d",expected,extra[255:224]);end endtask
initial begin
 valid_window();check(1);
 frames[1344+384+:64]=10;check(2); // fixed id0, new source epoch
 valid_window();for(integer i=0;i<8;i=i+1)frames[i*1344+1280]=1;
 frames[1344+:64]=2;check(1); // continuous approved dynamic model
 frames[1344+192+:32]=43;check(2);
 valid_window();frames[1344+:64]=2;check(2); // fixed parameter transition
 valid_window();frames[3*1344+224+:32]=4;check(4);
 $display("PASS PFB eight-tap metadata: fixed source reset, continuous dynamic segment and invalid union");$finish;
end
endmodule
