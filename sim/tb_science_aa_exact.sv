`timescale 1ns/1ps
module tb_science_aa_exact;
    localparam integer BEATS=512,OUTPUTS=(BEATS-15)/2;
    reg clk=0;always #5 clk=~clk;
    reg rst_n=0,clear=0,enable=0,valid=0,ready=1;
    reg [1023:0] stimulus[0:BEATS-1],expected[0:OUTPUTS-1];
    reg [1023:0] input_data=0;
    reg [63:0] input_time=0;
    reg [31:0] input_user=0,rng=32'h8f1742c1;
    reg input_last=0;
    wire input_ready,output_valid,output_last;
    wire [1023:0] output_data;
    wire [63:0] output_time;
    wire [31:0] output_user,output_count,drop_count;
    integer sent=0,seen=0,epoch=0,total_checked=0,stalls=0;
    reg stalled=0;reg [1120:0] held;
    function automatic [63:0] base_time(input integer id);
        base_time=64'h00012345ffffffe0+id*64'h100000008;
    endfunction
    science_decim2_halfband_aa dut(.clk(clk),.rst_n(rst_n),.clear(clear),.enable(enable),
        .align_pair_phase(1'b0),.pair_phase(1'b0),
        .s_axis_tdata(input_data),.s_axis_tuser(input_user),.s_axis_sample0(input_time),
        .s_axis_tvalid(valid),.s_axis_tlast(input_last),.s_axis_tready(input_ready),
        .m_axis_tdata(output_data),.m_axis_tuser(output_user),.m_axis_sample0(output_time),
        .m_axis_tvalid(output_valid),.m_axis_tlast(output_last),.m_axis_tready(ready),
        .aa_active(),.aa_primed(),.aa_coeff_version(),.output_beat_count(output_count),.dropped_beat_count(drop_count));
    always @(posedge clk) begin
        if(!rst_n || clear || !enable) begin sent=0;seen=0;stalls=0;stalled=0;end
        else begin
            if(stalled && (!output_valid || {output_data,output_time,output_user,output_last}!==held))
                $fatal(1,"AA output changed while stalled");
            held={output_data,output_time,output_user,output_last};stalled=output_valid && !ready;
            if(output_valid && ready) begin
                if(seen>=OUTPUTS || output_data!==expected[seen])begin
                    for(integer sub=0;sub<4;sub=sub+1)
                        $display("sub %0d got=%h expected=%h time=%h",sub,output_data[sub*256+:32],expected[seen][sub*256+:32],output_time);
                    $fatal(1,"55-tap oracle mismatch epoch %0d beat %0d",epoch,seen);
                end
                if(output_time!==base_time(epoch)+(15+2*seen)*4 || output_user!==((epoch<<20)|(15+2*seen)) ||
                   output_last!==(((15+2*seen)%17==16)||((16+2*seen)%17==16)))
                    $fatal(1,"AA metadata mismatch epoch %0d beat %0d",epoch,seen);
                seen=seen+1;total_checked=total_checked+32;
            end
            if(valid && input_ready)sent=sent+1;
            if(valid && !input_ready)stalls=stalls+1;
        end
    end
    initial begin
        $readmemh("aa_input.mem",stimulus);$readmemh("aa_expected.mem",expected);
        repeat(4)@(negedge clk);rst_n=1;
        for(epoch=0;epoch<3;epoch=epoch+1) begin
            @(negedge clk);enable=0;valid=0;clear=1;
            repeat(2)@(negedge clk);enable=1;clear=0;
            while(sent<BEATS) begin
                @(negedge clk);
                if(sent<BEATS) begin
                rng=rng^(rng<<13);rng=rng^(rng>>17);rng=rng^(rng<<5);
                ready=epoch==0 || rng[3:0]!=0;
                if(!valid || input_ready)valid=epoch==0 || rng[2:0]!=0;
                input_data=stimulus[sent];input_time=base_time(epoch)+sent*4;
                input_user=(epoch<<20)|sent;input_last=sent%17==16;
                if(epoch==0 && !input_ready)$fatal(1,"AA failed one-input-beat-per-clock throughput");
                end else valid=0;
            end
            @(negedge clk);valid=0;ready=1;
            wait(seen==OUTPUTS);repeat(20)@(negedge clk);
            if(output_count!=OUTPUTS || drop_count!=stalls)$fatal(1,"AA counters changed");
            // Clear occupied data and the unmatched half-frame, then require
            // the next epoch to prime all 55 taps again.
            ready=0;valid=1;
            repeat(24)@(negedge clk);
            if(!output_valid)$fatal(1,"clear test did not occupy output");
            clear=1;valid=0;
            @(negedge clk);enable=0;clear=0;ready=1;
        end
        $display("PASS AA independent 55-tap oracle: %0d eight-channel complex samples, extrema/saturation, time carry, stalls, clear/re-prime and full throughput",total_checked);$finish;
    end
    initial begin #200000;$fatal(1,"AA exact test timeout");end
endmodule
