`timescale 1ns/1ps
module tb_science_f_model_numeric;
    reg clk=0;always #5 clk=~clk;
    reg rst_n=0,arm=0,cancel=0,reset_toggle=0,time_valid=1,frame_accept=0,pending=0;
    localparam [63:0] ANCHOR=64'h00012345fffff67b;
    reg [63:0] sample0=ANCHOR;
    reg [31:0] rate=320;
    reg [511:0] delay=0,delay_rate=0,phase=0,phase_rate=0;
    wire take,armed,active,expired,time_invalid,ready,coarse_changed;
    wire [63:0] origin,model_id,model_tag,source_epoch,source_model_id,reference_sample0,valid_until_sample0;
    wire [31:0] config_crc;wire [255:0] delay_q16;wire [511:0] phase_out;
    science_f_model #(.SEGMENT_TICKS(32768)) dut(
        .clk(clk),.rst_n(rst_n),.arm_toggle(arm),.cancel_toggle(cancel),.reset_toggle(reset_toggle),
        .time_valid(time_valid),.target_origin_sample0(ANCHOR),.frame_accept(frame_accept),.frame_sample0(sample0),
        .pending(pending),.next_tag(64'd77),.next_id(64'd1),.next_ref(64'd0),.next_until(64'd32768),
        .next_epoch(64'd9),.next_source_id(64'd42),.next_crc(32'habcd1234),.next_rate(rate),
        .next_delay(delay),.next_delay_rate(delay_rate),.next_phase(phase),.next_phase_rate(phase_rate),
        .take(take),.armed(armed),.active(active),.expired(expired),.time_invalid(time_invalid),
        .origin_sample0(origin),.model_id(model_id),.model_tag(model_tag),.source_epoch(source_epoch),.source_model_id(source_model_id),
        .reference_sample0(reference_sample0),.valid_until_sample0(valid_until_sample0),.model_ready(ready),
        .config_crc(config_crc),.delay_q16(delay_q16),.phase_u64(phase_out),.coarse_changed(coarse_changed));
    reg signed [63:0] base_delay[0:7],slope_delay[0:7];
    reg [63:0] base_phase[0:7],slope_phase[0:7];
    reg signed [63:0] expected_delay;reg [63:0] expected_phase;
    reg expected_change;
    integer fs,n,c,step,count;
    function automatic signed [31:0] rounded_q16(input signed [63:0] x);
        reg signed [64:0] magnitude;
        begin
            magnitude=x<0 ? -$signed({x[63],x}) : $signed({x[63],x});
            magnitude=(magnitude+65'sh80000000)>>>32;
            rounded_q16=x<0 ? -magnitude : magnitude;
        end
    endfunction
    function automatic signed [31:0] rounded_coarse(input signed [31:0] x);
        reg signed [32:0] magnitude;
        begin
            magnitude=x<0 ? -$signed({x[31],x}) : $signed({x[31],x});
            magnitude=(magnitude+33'sd32768)>>>16;
            rounded_coarse=x<0 ? -magnitude : magnitude;
        end
    endfunction
    initial begin
        for(fs=160;fs<=320;fs=fs+160) begin
            @(negedge clk);rst_n=0;pending=0;frame_accept=0;arm=0;sample0=ANCHOR;rate=fs;
            for(c=0;c<8;c=c+1) begin
                base_delay[c]=(c-4)*64'sh0000800000000000+((c%2) ? 64'sh80000000 : -64'sh80000000);
                slope_delay[c]=(c-3)*64'sh123456;
                base_phase[c]={$random,$random};slope_phase[c]={$random,$random};
                delay[c*64+:64]=base_delay[c];delay_rate[c*64+:64]=slope_delay[c];
                phase[c*64+:64]=base_phase[c];phase_rate[c*64+:64]=slope_phase[c];
            end
            repeat(4)@(negedge clk);rst_n=1;pending=1;
            wait(take);@(negedge clk);pending=0;arm=1;wait(ready);
            step=fs==160 ? 8192 : 4096;count=32768/step;
            for(n=0;n<count;n=n+1) begin
                @(negedge clk);sample0=ANCHOR+n*step;#1;
                if(!ready || reference_sample0!=ANCHOR || valid_until_sample0!=ANCHOR+32768 || model_id!=1 || source_model_id!=42)
                    $fatal(1,"model metadata/time mismatch fs %0d frame %0d",fs,n);
                expected_change=0;
                for(c=0;c<8;c=c+1) begin
                    expected_delay=base_delay[c]+slope_delay[c]*(n*step);
                    expected_phase=base_phase[c]+slope_phase[c]*(n*step);
                    if($signed(delay_q16[c*32+:32])!==rounded_q16(expected_delay) || phase_out[c*64+:64]!==expected_phase)
                        $fatal(1,"model numeric mismatch fs %0d frame %0d lane %0d",fs,n,c);
                    if(rounded_coarse(rounded_q16(expected_delay)) !=
                       (n==0 ? 0 : rounded_coarse(rounded_q16(base_delay[c]+slope_delay[c]*((n-1)*step)))))
                        expected_change=1;
                end
                if(coarse_changed!==expected_change)$fatal(1,"coarse transition flag mismatch fs %0d frame %0d",fs,n);
                frame_accept=1;#1;if(!ready)$fatal(1,"legal frame rejected");
                @(negedge clk);frame_accept=0;repeat(12)@(negedge clk);
            end
            sample0=ANCHOR+32768;frame_accept=1;#1;
            if(ready)$fatal(1,"exhausted model advertised VALID");
            @(negedge clk);frame_accept=0;#1;
            if(!expired || ready)$fatal(1,"model expiry did not fail closed");
        end
        $display("PASS 160/320 eight-lane model arithmetic, Q16 ties, phase wrap, raw-time carry and expiry");$finish;
    end
    initial begin #100000;$fatal(1,"timeout");end
endmodule
