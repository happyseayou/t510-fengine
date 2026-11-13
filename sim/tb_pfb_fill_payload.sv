`timescale 1ns/1ps
module tb_pfb_fill_payload;
    reg clk=0;always #5 clk=~clk;
    reg valid=0,fire=0,last=0,frame_last=0,prefetched=0;
    reg [1023:0] incoming=0,prefetch=0;
    wire [1023:0] payload;
    reg input_fire,next_valid;
    reg [1023:0] expected,seed;
    integer checked=0;
    reg prefetch_rst_n=0,prefetch_next_valid=0;
    wire prefetch_valid;
    reg [2431:0] prefetch_input=0,prefetch_expected;
    wire [2431:0] prefetch_output;
    feng_prefetch_payload prefetch_dut(.clk(clk),.rst_n(prefetch_rst_n),.next_valid(prefetch_next_valid),.valid(prefetch_valid),
        .input_data(prefetch_input),.data(prefetch_output));
    feng_fill_word_payload dut(.clk(clk),.word_valid(valid),.cell_fire(fire),
        .last_cell(last),.last_frame_cell(frame_last),.prefetch_valid(prefetched),
        .input_data(incoming),.prefetch_data(prefetch),.word_data(payload));
    initial begin
        for(integer bits0=0;bits0<64;bits0=bits0+1) begin
            // Seed through an empty word, as after clear/disable or a gap.
            @(negedge clk);valid=0;fire=0;last=0;frame_last=0;prefetched=0;
            for(integer lane=0;lane<32;lane=lane+1) seed[lane*32+:32]=32'h90102030^(bits0*32+lane);
            incoming=seed;@(posedge clk);#1;
            @(negedge clk);
            valid=bits0[0];fire=bits0[1];last=bits0[2];frame_last=bits0[3];prefetched=bits0[4];input_fire=bits0[5];
            // These combinations cannot be emitted by the unchanged READY /
            // serializer controller. Preserve that contract in this model.
            if((fire && !valid) || (frame_last && !last) ||
               (input_fire && (prefetched || (valid && !fire) || (frame_last && valid)))) begin
                valid=0;fire=0;prefetched=0;
            end else begin
                incoming=seed^1024'h35791;prefetch=~seed;
                // Qualified old-controller reference. Speculative writes are
                // compared only when the next word is actually valid.
                expected=seed;next_valid=valid;
                if(fire) begin
                    if(frame_last) next_valid=0;
                    else if(last) begin
                        next_valid=prefetched || input_fire;
                        if(prefetched) expected=prefetch;
                        else if(input_fire) expected=incoming;
                    end
                end else if(input_fire) begin expected=incoming;next_valid=1;end
                @(posedge clk);#1;
                if(next_valid && payload!==expected)$fatal(1,"qualified payload mismatch controls %b",bits0[5:0]);
                if(next_valid) begin
                    @(negedge clk);valid=1;fire=0;last=0;frame_last=0;
                    repeat(4) begin
                        incoming=~incoming;prefetch=prefetch+1;
                        @(posedge clk);#1;
                        if(payload!==expected)$fatal(1,"live word changed during a stall");
                        @(negedge clk);
                    end
                end
                checked=checked+1;
            end
        end
        if(checked<16)$fatal(1,"insufficient control combinations");
        for(integer word_id=0;word_id<500;word_id=word_id+1) begin
            @(negedge clk);prefetch_rst_n=word_id%71!=0;
            prefetch_next_valid=($random & 3)!=0;
            for(integer w=0;w<76;w=w+1) prefetch_input[w*32+:32]=$random;
            #1;
            if(!prefetch_valid) prefetch_expected=prefetch_input;
            @(posedge clk);#1;
            if(prefetch_output!==prefetch_expected)$fatal(1,"prefetch bank capture/hold mismatch cycle %0d",word_id);
            if(prefetch_valid!==(prefetch_rst_n && prefetch_next_valid))$fatal(1,"prefetch flag latency mismatch");
        end
        $display("PASS PFB fill payload: %0d control combinations, empty/gap, prefetch, frame boundary and stalls",checked);$finish;
    end
    initial begin #20000;$fatal(1,"fill payload timeout");end
endmodule
