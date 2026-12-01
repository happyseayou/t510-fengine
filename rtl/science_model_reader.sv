`default_nettype none
// Serial, registered BRAM reader. The pending bank is immutable until take.
// The consumer pointer advances only after all 144 words have been copied.
module science_model_reader #(
    parameter integer SOURCE_BANK=0,
    parameter integer WORD_COUNT=144
) (
    input wire clk, rst_n, reset_toggle,
    input wire [5:0] published_gray,
    output logic [5:0] consumed_gray,
    output wire [12:0] rd_addr, input wire [31:0] rd_data,
    input wire take, output logic pending,
    output logic [63:0] plan_tag, segment_id, reference_offset, until_offset,
    output logic [63:0] source_epoch, source_model_id,
    output logic [31:0] config_crc, sample_rate_msps,
    output logic [511:0] delay_q48, delay_rate_q48, phase_u64, phase_rate_i64
);
    (* ASYNC_REG="TRUE" *) logic [5:0] publish_meta, publish_sync;
    (* ASYNC_REG="TRUE" *) logic [1:0] reset_sync;
    logic reset_seen;
    logic [5:0] consumed;
    logic [7:0] index;
    logic [2:0] state;
    // Header and lane-local landing registers limit the read bus fanout.
    // All copies sample the same cycle of the three-clock queue RAM.
    (* DONT_TOUCH="true" *) logic [31:0] read_word;
    always_ff @(posedge clk) read_word<=rd_data;
    (* DONT_TOUCH="true" *) logic [31:0] lane_word[0:7];
    genvar reader_lane;
    generate for(reader_lane=0;reader_lane<8;reader_lane=reader_lane+1) begin: landing
        always_ff @(posedge clk) lane_word[reader_lane]<=rd_data;
    end endgenerate
    assign rd_addr=(WORD_COUNT==80) ? {1'b0,consumed[4:0],index[6:0]} : {consumed[4:0],index};
    wire [5:0] next_consumed=consumed+1;
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            publish_meta<=0; publish_sync<=0; reset_sync<=0; reset_seen<=0;
            consumed<=0; consumed_gray<=0; index<=0; state<=0; pending<=0;
            plan_tag<=0; segment_id<=0; reference_offset<=0; until_offset<=0;
            source_epoch<=0; source_model_id<=0; config_crc<=0; sample_rate_msps<=0;
            delay_q48<=0; delay_rate_q48<=0; phase_u64<=0; phase_rate_i64<=0;
        end else begin
            publish_meta<=published_gray; publish_sync<=publish_meta;
            reset_sync<={reset_sync[0],reset_toggle};
            if(reset_sync[1]!=reset_seen) begin
                reset_seen<=reset_sync[1]; consumed<=0; consumed_gray<=0;
                pending<=0; state<=0; index<=0;
            end else begin
                if(take) pending<=0;
                case(state)
                    0: if(!pending && consumed_gray!=publish_sync) begin index<=0; state<=1; end
                    1: state<=2; // BRAM array
                    2: state<=3; // BRAM output register
                    3: state<=4; // registered bank mux
                    4: state<=5; // local landing register
                    5: begin
                        case(index)
                            2: plan_tag[31:0]<=read_word; 3: plan_tag[63:32]<=read_word;
                            4: segment_id[31:0]<=read_word; 5: segment_id[63:32]<=read_word;
                            6: reference_offset[31:0]<=read_word; 7: reference_offset[63:32]<=read_word;
                            8: until_offset[31:0]<=read_word; 9: until_offset[63:32]<=read_word;
                            10: source_epoch[31:0]<=read_word; 11: source_epoch[63:32]<=read_word;
                            12: source_model_id[31:0]<=read_word; 13: source_model_id[63:32]<=read_word;
                            14: config_crc<=read_word; 15: sample_rate_msps<=read_word;
                            default: begin end
                        endcase
                        for(integer c=0;c<8;c=c+1) begin
                            if(index==16+SOURCE_BANK*64+c*8) delay_q48[c*64+:32]<=lane_word[c];
                            if(index==17+SOURCE_BANK*64+c*8) delay_q48[c*64+32+:32]<=lane_word[c];
                            if(index==18+SOURCE_BANK*64+c*8) delay_rate_q48[c*64+:32]<=lane_word[c];
                            if(index==19+SOURCE_BANK*64+c*8) delay_rate_q48[c*64+32+:32]<=lane_word[c];
                            if(index==20+SOURCE_BANK*64+c*8) phase_u64[c*64+:32]<=lane_word[c];
                            if(index==21+SOURCE_BANK*64+c*8) phase_u64[c*64+32+:32]<=lane_word[c];
                            if(index==22+SOURCE_BANK*64+c*8) phase_rate_i64[c*64+:32]<=lane_word[c];
                            if(index==23+SOURCE_BANK*64+c*8) phase_rate_i64[c*64+32+:32]<=lane_word[c];
                        end
                        if(index==WORD_COUNT-1) begin
                            pending<=1; consumed<=next_consumed;
                            consumed_gray<=(next_consumed>>1)^next_consumed; state<=0;
                        end else begin index<=index+1; state<=1; end
                    end
                    default: state<=0;
                endcase
            end
        end
    end
endmodule

// Two-cycle modulo-2^64 adder. Carry generation crosses four registered 16-bit
// groups, rather than placing a 64-bit carry chain in one 322-MHz cycle.
module science_add64_pipeline (
    input wire clk,
    input wire [63:0] a,b,
    output logic [63:0] sum
);
    logic [16:0] partial [0:3];
    logic [3:0] propagate;
    wire [3:0] carry;
    assign carry[0]=1'b0;
    assign carry[1]=partial[0][16];
    assign carry[2]=partial[1][16] || (propagate[1] && partial[0][16]);
    assign carry[3]=partial[2][16] || (propagate[2] && partial[1][16]) ||
        (propagate[2] && propagate[1] && partial[0][16]);
    genvar g;
    generate for(g=0;g<4;g=g+1) begin: word
        always_ff @(posedge clk) begin
            partial[g]<={1'b0,a[g*16+:16]}+{1'b0,b[g*16+:16]};
            propagate[g]<=&(a[g*16+:16]^b[g*16+:16]);
            sum[g*16+:16]<=partial[g][15:0]+carry[g];
        end
    end endgenerate
endmodule

module science_compare64_pipeline (
    input wire clk,
    input wire [63:0] a,b,
    output logic equal,greater
);
    logic [3:0] eq,gt;
    genvar g;
    generate for(g=0;g<4;g=g+1) begin: word
        always_ff @(posedge clk) begin
            eq[g]<=a[g*16+:16]==b[g*16+:16];
            gt[g]<=a[g*16+:16]>b[g*16+:16];
        end
    end endgenerate
    always_ff @(posedge clk) begin
        equal<=&eq;
        greater<=gt[3] || (eq[3]&&gt[2]) || (eq[3]&&eq[2]&&gt[1]) ||
            (eq[3]&&eq[2]&&eq[1]&&gt[0]);
    end
endmodule

// F-model executor. Values are prepared one spectrum in advance; the coarse
// delay address decode has an entire 4096-sample frame to settle. All state
// advances on accepted DATA frames, never on wall-clock or transport arrival.
module science_f_model #(parameter [63:0] SEGMENT_TICKS=64'd640000000, parameter integer ABSOLUTE_TIME=0) (
    input wire clk, rst_n, arm_toggle, cancel_toggle, reset_toggle,
    input wire time_valid,
    input wire [63:0] target_origin_sample0,
    input wire frame_accept, input wire [63:0] frame_sample0,
    input wire pending,
    input wire [63:0] next_tag, next_id, next_ref, next_until, next_epoch, next_source_id,
    input wire [31:0] next_crc, next_rate,
    input wire [511:0] next_delay, next_delay_rate, next_phase, next_phase_rate,
    output logic take,
    output logic armed, active, expired, time_invalid,
    output logic [63:0] origin_sample0,
    output logic [63:0] model_id, model_tag, source_epoch, source_model_id,
    output wire [63:0] reference_sample0, valid_until_sample0,
    output wire model_ready,
    output logic [31:0] config_crc,
    output wire [255:0] delay_q16,
    output wire [511:0] phase_u64,
    output logic coarse_changed
);
    (* ASYNC_REG="TRUE" *) logic [1:0] arm_sync, cancel_sync, reset_sync;
    logic arm_seen, cancel_seen, reset_seen, have_model, waiting_next;
    logic [63:0] relative_time, relative_ref, relative_until;
    logic [63:0] last_sample0;
    // This payload is consulted only after a qualified frame sets active.
    // Capturing every frame boundary keeps the 64-bit time comparison off
    // its wide CE tree; rejected frames still latch the same fault state.
    always_ff @(posedge clk) if(frame_accept) last_sample0<=frame_sample0;
    logic [31:0] rate;
    logic signed [63:0] delays[0:7], delay_steps[0:7];
    logic [63:0] phases[0:7], phase_steps[0:7];
    wire [63:0] delay_next[0:7],phase_next[0:7];
    logic signed [31:0] codes[0:7];
    logic signed [15:0] coarse_codes[0:7], previous_coarse[0:7];
    logic [63:0] frame_ticks;
    logic [3:0] pending_age;
    logic [2:0] prepare_age;
    (* max_fanout=32 *) logic load_pending,advance_pending;
    logic next_shape_valid,next_contiguous;
    logic same_tag,same_epoch,same_crc,same_rate,next_rate160,next_rate_valid;
    logic next_zero_ref,next_at_relative,next_at_boundary;
    wire descriptor_ready=pending && pending_age>=8;
    wire [63:0] next_expected_until,relative_next,sample_next;
    wire duration_equal,duration_positive,id_greater;
    science_add64_pipeline duration_add(.clk(clk),.a(next_ref),.b(SEGMENT_TICKS),.sum(next_expected_until));
    science_compare64_pipeline duration_cmp(.clk(clk),.a(next_until),.b(next_expected_until),.equal(duration_equal),.greater());
    science_compare64_pipeline duration_order(.clk(clk),.a(next_until),.b(next_ref),.equal(),.greater(duration_positive));
    science_compare64_pipeline id_order(.clk(clk),.a(next_id),.b(model_id),.equal(),.greater(id_greater));
    science_add64_pipeline relative_add(.clk(clk),.a(relative_time),.b(frame_ticks),.sum(relative_next));
    science_add64_pipeline sample_add(.clk(clk),.a(last_sample0),.b(frame_ticks),.sum(sample_next));
    science_add64_pipeline reference_add(.clk(clk),.a(origin_sample0),.b(relative_ref),.sum(reference_sample0));
    science_add64_pipeline until_add(.clk(clk),.a(origin_sample0),.b(relative_until),.sum(valid_until_sample0));
    wire accepted_time_matches=frame_sample0==(active ? sample_next : (ABSOLUTE_TIME ? relative_ref : origin_sample0));
    assign model_ready=armed && have_model && !waiting_next && !expired && !time_invalid && time_valid &&
        prepare_age==0 && frame_sample0>=(ABSOLUTE_TIME ? relative_ref : origin_sample0) && (!frame_accept || accepted_time_matches);
    // Queue payloads are immutable while pending. Eight clocks qualify all
    // descriptor pipelines, including a just-completed final BRAM word.
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            pending_age<=0; next_shape_valid<=0; next_contiguous<=0;
            same_tag<=0;same_epoch<=0;same_crc<=0;same_rate<=0;
            next_rate160<=0;next_rate_valid<=0;
            next_zero_ref<=0;next_at_relative<=0;next_at_boundary<=0;
        end else begin
            if(!pending || take) pending_age<=0;
            else if(pending_age!=15) pending_age<=pending_age+1'b1;
            same_tag<=next_tag==model_tag;same_epoch<=next_epoch==source_epoch;
            same_crc<=next_crc==config_crc;same_rate<=next_rate==rate;
            next_rate160<=next_rate==160;next_rate_valid<=next_rate==160 || next_rate==320;
            next_shape_valid<=next_rate_valid && next_id!=0 && next_epoch!=0 && duration_equal && duration_positive;
            next_contiguous<=(same_tag || ABSOLUTE_TIME) && same_epoch && same_crc && same_rate && id_greater && (!ABSOLUTE_TIME || next_source_id==source_model_id);
            next_zero_ref<=next_ref==0;
            next_at_relative<=next_ref==relative_time;
            next_at_boundary<=next_ref==relative_until;
        end
    end
    function automatic signed [31:0] quantize(input signed [63:0] d);
        begin quantize=$signed(d[63:32])+((d[31] && (!d[63] || |d[30:0])) ? 32'sd1 : 32'sd0); end
    endfunction
    function automatic signed [15:0] coarse(input signed [31:0] d);
        begin coarse=$signed(d[31:16])+((d[15] && (!d[31] || |d[14:0])) ? 16'sd1 : 16'sd0); end
    endfunction
    genvar g;
    generate for(g=0;g<8;g=g+1) begin : lane
        // Local decision registers drive only this lane's payload CE. The
        // extra control stage is inside the existing five-clock preparation
        // window; no accepted frame moves and no arithmetic is approximated.
        (* DONT_TOUCH="true" *) logic load_lane,advance_lane,snapshot_lane;
        always_ff @(posedge clk or negedge rst_n) begin
            if(!rst_n) begin
                load_lane<=0;advance_lane<=0;snapshot_lane<=0;
                delays[g]<=0;delay_steps[g]<=0;phases[g]<=0;phase_steps[g]<=0;
                previous_coarse[g]<=0;
            end else begin
                load_lane<=0;advance_lane<=0;snapshot_lane<=0;
                if(reset_sync[1]==reset_seen && cancel_sync[1]==cancel_seen && !expired && !time_invalid) begin
                    load_lane<=load_pending;
                    advance_lane<=advance_pending && !load_pending;
                    snapshot_lane<=frame_accept && armed && time_valid && frame_sample0>=origin_sample0 &&
                        !waiting_next && have_model && prepare_age==0 && accepted_time_matches;
                end
                if(load_lane) begin
                    delays[g]<=$signed(next_delay[g*64+:64]);
                    delay_steps[g]<=next_rate160 ? (next_delay_rate[g*64+:64]<<13) : (next_delay_rate[g*64+:64]<<12);
                    phases[g]<=next_phase[g*64+:64];
                    phase_steps[g]<=next_rate160 ? (next_phase_rate[g*64+:64]<<13) : (next_phase_rate[g*64+:64]<<12);
                end else if(advance_lane) begin
                    delays[g]<=delay_next[g];phases[g]<=phase_next[g];
                end
                // codes remain unchanged until the later payload/rounding
                // stages. This captures exactly the accepted frame's coarse.
                if(snapshot_lane) previous_coarse[g]<=coarse_codes[g];
            end
        end
        science_add64_pipeline delay_add(.clk(clk),.a(delays[g]),.b(delay_steps[g]),.sum(delay_next[g]));
        science_add64_pipeline phase_add(.clk(clk),.a(phases[g]),.b(phase_steps[g]),.sum(phase_next[g]));
        // The existing five-clock preparation window covers both rounding
        // stages before any frame may consume them. Do not combine Q48->Q16
        // and integer rounding with the streaming ring/metadata decisions.
        always_ff @(posedge clk) begin
            codes[g]<=quantize(delays[g]);
            coarse_codes[g]<=coarse(codes[g]);
        end
        assign delay_q16[g*32+:32]=codes[g];
        assign phase_u64[g*64+:64]=phases[g];
    end endgenerate
    logic coarse_changed_next;
    always_comb begin
        coarse_changed_next=0;
        for(integer c=0;c<8;c=c+1)
            if(previous_coarse[c]!=coarse_codes[c]) coarse_changed_next=1;
    end
    // Parameter arithmetic settles inside prepare_age, before a frame may be
    // accepted. Register the transition flag there rather than combining its
    // rounding/carry logic with the streaming frame metadata selection.
    always_ff @(posedge clk or negedge rst_n)
        if(!rst_n) coarse_changed<=0;
        else coarse_changed<=coarse_changed_next;
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            arm_sync<=0; cancel_sync<=0; reset_sync<=0; arm_seen<=0; cancel_seen<=0; reset_seen<=0;
            take<=0; armed<=0; active<=0; expired<=0; time_invalid<=0; have_model<=0; waiting_next<=0;
            origin_sample0<=0; relative_time<=0; relative_ref<=0; relative_until<=0; rate<=320;
            frame_ticks<=4096;prepare_age<=5;
            load_pending<=0;advance_pending<=0;
            model_id<=0; model_tag<=0;
            source_epoch<=0; source_model_id<=0; config_crc<=0;
        end else begin
            arm_sync<={arm_sync[0],arm_toggle}; cancel_sync<={cancel_sync[0],cancel_toggle}; reset_sync<={reset_sync[0],reset_toggle};
            take<=0;
            load_pending<=0;advance_pending<=0;
            if(prepare_age!=0) prepare_age<=prepare_age-1'b1;
            if(reset_sync[1]!=reset_seen) begin
                reset_seen<=reset_sync[1]; have_model<=0; waiting_next<=0; armed<=0; active<=0; expired<=0; time_invalid<=0;
                relative_time<=0; origin_sample0<=0; arm_seen<=arm_sync[1]; cancel_seen<=cancel_sync[1];
                prepare_age<=5;
            end else if(cancel_sync[1]!=cancel_seen) begin
                cancel_seen<=cancel_sync[1]; armed<=0; active<=0; time_invalid<=1;
            end else if(!expired && !time_invalid) begin
                // Register the control decision before it fans out to lane
                // state. Identity and local payload settle inside prepare_age;
                // no spectrum can consume a partially prepared model.
                if(load_pending) begin
                    have_model<=1;waiting_next<=0;model_id<=next_id;model_tag<=next_tag;
                    relative_ref<=next_ref;relative_until<=next_until;
                    if(ABSOLUTE_TIME)relative_time<=next_ref;
                    source_epoch<=next_epoch;source_model_id<=next_source_id;
                    config_crc<=next_crc;rate<=next_rate;
                    frame_ticks<=next_rate160 ? 64'd8192 : 64'd4096;prepare_age<=5;
                end

                if(arm_sync[1]!=arm_seen) begin
                    arm_seen<=arm_sync[1]; armed<=1; origin_sample0<=ABSOLUTE_TIME ? 64'd0 : target_origin_sample0;prepare_age<=5;
                end
                if(armed && !time_valid) begin time_invalid<=1; active<=0; armed<=0; end
                if((!have_model || waiting_next) && descriptor_ready && !take && next_shape_valid &&
                   ((!have_model && (next_zero_ref || ABSOLUTE_TIME)) || (have_model && next_at_relative && next_contiguous))) begin
                    load_pending<=1;take<=1;prepare_age<=5;
                end
                if(frame_accept && armed && time_valid && frame_sample0>=(ABSOLUTE_TIME ? relative_ref : origin_sample0)) begin
                    if(waiting_next) begin expired<=1; active<=0; armed<=0; end
                    else if(!have_model || prepare_age!=0 || !accepted_time_matches) begin
                        time_invalid<=1; active<=0; armed<=0;
                    end else begin
                        active<=1;
                        relative_time<=relative_next;prepare_age<=5;
                        if(relative_next==relative_until) begin
                            if(descriptor_ready && !take && next_shape_valid && next_at_boundary && next_contiguous) begin
                                take<=1;load_pending<=1;
                            end else begin waiting_next<=1; end
                        end else begin
                            advance_pending<=1;
                        end
                    end
                end
            end
        end
    end
endmodule
`default_nettype wire
