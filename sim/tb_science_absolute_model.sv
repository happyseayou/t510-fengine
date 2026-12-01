`timescale 1ns/1ps
module tb_science_absolute_model;
    reg clk=0,rst=0,arm=0,cancel=0,pending=0,accept=0;
    always #5 clk=~clk;
    reg [63:0] sample0=0,tag=1,id=1,ref_tick=100000,until_tick=108192;
    reg [511:0] delay=0,phase=0;
    wire take,armed,active,expired,invalid,ready;
    wire [63:0] origin,actual_id,actual_tag,session,mapping,reference,deadline;
    wire [255:0] codes;wire [511:0] phases;
    science_f_model #(.SEGMENT_TICKS(8192),.ABSOLUTE_TIME(1)) dut(
        .clk(clk),.rst_n(rst),.arm_toggle(arm),.cancel_toggle(cancel),.reset_toggle(1'b0),.time_valid(1'b1),.target_origin_sample0(64'd0),
        .frame_accept(accept),.frame_sample0(sample0),.pending(pending),.next_tag(tag),.next_id(id),.next_ref(ref_tick),.next_until(until_tick),
        .next_epoch(64'd18),.next_source_id(64'd7),.next_crc(32'd42),.next_rate(32'd320),.next_delay(delay),.next_delay_rate(512'd0),.next_phase(phase),.next_phase_rate(512'd0),
        .take(take),.armed(armed),.active(active),.expired(expired),.time_invalid(invalid),.origin_sample0(origin),.model_id(actual_id),.model_tag(actual_tag),
        .source_epoch(session),.source_model_id(mapping),.reference_sample0(reference),.valid_until_sample0(deadline),.model_ready(ready),.config_crc(),.delay_q16(codes),.phase_u64(phases),.coarse_changed());
    always @(posedge clk)if(take)pending<=0;
    task frame(input [63:0] timestamp);
        begin @(negedge clk);sample0=timestamp;repeat(20)@(negedge clk);accept=1;@(negedge clk);accept=0;repeat(12)@(negedge clk);end
    endtask
    initial begin
        delay[63:0]=64'h0002000000000000;
        repeat(6)@(negedge clk);rst=1;pending=1;wait(take);repeat(15)@(negedge clk);arm=1;
        frame(95904);if(active||expired||invalid)$fatal(1,"pre-start frame caused fault");
        frame(100000);if(!active||invalid||expired||codes[31:0]!==32'h00020000)$fatal(1,"absolute initial model");
        @(negedge clk);tag=2;id=2;ref_tick=108192;until_tick=116384;phase[63:0]=64'h4000000000000000;pending=1;
        frame(104096);repeat(15)@(negedge clk);
        if(actual_id!==2||actual_tag!==2||reference!==108192||mapping!==7)$fatal(1,"revision/time identity continuation");
        frame(108192);if(invalid||expired||phases[63:0]!==64'h4000000000000000)$fatal(1,"target revision model value");
        cancel=1;repeat(8)@(negedge clk);if(armed||active||!invalid)$fatal(1,"cancel did not revoke receiver");
        $display("PASS absolute F time, prewarm exclusion, future target revision and cancel");$finish;
    end
    initial begin #100000;$fatal(1,"timeout");end
endmodule
