`timescale 1ns/1ps
module tb_science_model_contract;
reg clk=0;always #5 clk=~clk;
reg rst_n=0, arm=0, cancel=0, reset_toggle=0, time_valid=1, frame_accept=0, pending=0;
reg [63:0] sample0=100, tag=77, id=1, ref_offset=0, until_offset=8192, epoch=9, sourceid=11;
reg [31:0] crc=32'h12345678, rate=320;
reg [511:0] delay=0, delay_rate=0, phase=0, phase_rate=0;
wire take,armed,active,expired,time_invalid,ready,coarse_changed;
wire [63:0] origin,model_id,model_tag,source_epoch,source_model_id,reference_sample0,valid_until_sample0;
wire [31:0] config_crc;wire [255:0] delay_q16;wire[511:0] phase_out;
science_f_model #(.SEGMENT_TICKS(8192)) dut(.clk(clk),.rst_n(rst_n),.arm_toggle(arm),.cancel_toggle(cancel),.reset_toggle(reset_toggle),
 .time_valid(time_valid),.target_origin_sample0(64'd100),.frame_accept(frame_accept),.frame_sample0(sample0),.pending(pending),
 .next_tag(tag),.next_id(id),.next_ref(ref_offset),.next_until(until_offset),.next_epoch(epoch),.next_source_id(sourceid),.next_crc(crc),.next_rate(rate),
 .next_delay(delay),.next_delay_rate(delay_rate),.next_phase(phase),.next_phase_rate(phase_rate),.take(take),.armed(armed),.active(active),.expired(expired),.time_invalid(time_invalid),
 .origin_sample0(origin),.model_id(model_id),.model_tag(model_tag),.source_epoch(source_epoch),.source_model_id(source_model_id),
 .reference_sample0(reference_sample0),.valid_until_sample0(valid_until_sample0),.model_ready(ready),.config_crc(config_crc),.delay_q16(delay_q16),.phase_u64(phase_out),.coarse_changed(coarse_changed));
task load_first;
begin
 @(negedge clk);rst_n=0;pending=0;frame_accept=0;arm=0;sample0=100;id=1;ref_offset=0;until_offset=8192;crc=32'h12345678;rate=320;epoch=9;
 delay=0;phase=0;delay_rate=0;phase_rate=0;delay_rate[63:0]=64'd1048576;phase_rate[63:0]=64'd65536;
 repeat(3)@(negedge clk);rst_n=1;pending=1;
 wait(take);@(negedge clk);pending=0;arm=1;wait(ready);@(negedge clk);
 if(!ready || model_id!=1 || origin!=100)$fatal(1,"first model not prepared");
end endtask
task frame(input [63:0] value);
begin repeat(10)@(negedge clk);sample0=value;frame_accept=1;@(negedge clk);frame_accept=0;repeat(8)@(negedge clk);end endtask
task next_model;
begin @(negedge clk);id=2;ref_offset=8192;until_offset=16384;sourceid=12;pending=1;delay[63:0]=64'h0001000000000000;phase[63:0]=64'h4000000000000000;end endtask
initial begin
 load_first();frame(96);
 if(active||expired||time_invalid)$fatal(1,"pre-origin frame changed scientific state");
 frame(100);
 if(delay_q16[31:0]!=1 || phase_out[63:0]!=64'd268435456)$fatal(1,"per raw tick rate failed");
 next_model();frame(4196);
 if(model_id!=2 || reference_sample0!=8292 || valid_until_sample0!=16484 || source_model_id!=12 || delay_q16[31:0]!=65536 || phase_out[63:0]!=64'h4000000000000000)$fatal(1,"continuous model boundary mismatch");
 @(negedge clk);pending=0;frame(8292);if(!active||expired||time_invalid)$fatal(1,"valid successor rejected");
 load_first();frame(100);next_model();crc=32'h12345679;frame(4196);frame(8292);
 if(model_id!=1 || !expired || ready)$fatal(1,"changed config CRC was accepted");
 load_first();frame(100);next_model();rate=160;frame(4196);frame(8292);
 if(model_id!=1 || !expired || ready)$fatal(1,"changed rate was accepted");
 load_first();frame(100);@(negedge clk);sample0=8292;frame_accept=1;#1;
 if(ready)$fatal(1,"off-grid frame advertised VALID before fault register");
 @(negedge clk);frame_accept=0;#1;if(!time_invalid||ready)$fatal(1,"sample grid jump was accepted");
 $display("PASS science F model: continuation, CRC/rate fence, expiry, data-time grid and rates");$finish;
end
initial begin #20000;$fatal(1,"timeout");end
endmodule
