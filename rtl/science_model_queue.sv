`default_nettype none
// 32 immutable, jointly validated source/F models. The two memories have
// independent consumer clocks. Slots become reusable only after BOTH readers
// copied them into their local pending banks. Gray pointers cross clock domains.
// A batch is invisible until PUBLISH; an interrupted partial write cannot run.
module science_model_queue #(parameter integer SEPARATE_OUTPUT_CLOCK=0) (
    input wire clk, rst_n,
    input wire wr_en, input wire [7:0] wr_addr,
    input wire [31:0] wr_data, input wire [3:0] wr_strb,
    input wire [7:0] rd_addr, output logic [31:0] rd_data,
    input wire f_clk, source_clk, adc_clk, output_clk,
    input wire [12:0] f_rd_addr, source_rd_addr,
    output logic [31:0] f_rd_data, source_rd_data,
    input wire [5:0] f_consumed_gray, source_consumed_gray,
    output logic [5:0] published_gray,
    output logic arm_toggle, cancel_toggle, reset_toggle,
    input wire [63:0] f_origin, f_active_id, f_output_id, f_frame_sample0, adc_sample0,
    output logic [63:0] target_origin_sample0,
    input wire f_active, f_expired, f_time_invalid, source_expired, source_time_invalid
);
    (* ASYNC_REG="TRUE" *) logic [5:0] f_meta, f_sync, source_meta, source_sync;
    (* ASYNC_REG="TRUE" *) logic [4:0] state_meta, state_sync;
    // Domain-local snapshots stay immutable until the next request. ACK crosses
    // after the complete bundle is captured; control reads never sample a live
    // multi-bit counter, even when its low word carries into the high word.
    logic [63:0] origin_sync, active_sync, output_sync, frame_sync, adc_sync;
    logic snapshot_request, snapshot_busy, snapshot_valid;
    (* ASYNC_REG="TRUE" *) logic [1:0] f_snapshot_req, adc_snapshot_req;
    (* ASYNC_REG="TRUE" *) logic [1:0] f_snapshot_ack_sync, adc_snapshot_ack_sync;
    logic [63:0] held_origin, held_active, held_output, held_frame, held_adc;
    logic f_snapshot_ack, adc_snapshot_ack;
    (* ASYNC_REG="TRUE" *) logic [1:0] output_snapshot_req,output_snapshot_ack_sync;
    logic output_snapshot_ack;
    wire snapshot_output_clk=SEPARATE_OUTPUT_CLOCK ? output_clk : f_clk;
    always_ff @(posedge snapshot_output_clk or negedge rst_n)
        if(!rst_n) begin output_snapshot_req<=0;output_snapshot_ack<=0;held_output<=0;end
        else begin
            output_snapshot_req<={output_snapshot_req[0],snapshot_request};
            if(output_snapshot_req[1]!=output_snapshot_ack) begin
                held_output<=f_output_id;output_snapshot_ack<=output_snapshot_req[1];
            end
        end
    logic [2:0] held_f_state, snapshot_f_state;
    logic [31:0] snapshot_sequence;
    logic [5:0] published, staged, publish_target;
    logic publishing;
    wire [5:0] published_next=published+6'd1;
    logic [7:0] loaded;
    logic loading, armed, cancelled;
    logic [31:0] crc, expected_crc, errors;
    logic [31:0] magic, version, fs, header_config_crc, plan_config_crc, plan_rate;
    logic [63:0] header_tag, header_id, header_ref, header_until, header_epoch;
    logic [63:0] plan_tag, until_offset, last_id, source_epoch;
    function automatic [5:0] from_gray(input [5:0] g);
        integer i;
        begin from_gray[5]=g[5]; for(i=4;i>=0;i=i-1) from_gray[i]=from_gray[i+1]^g[i]; end
    endfunction
    function automatic [31:0] crc_word(input [31:0] previous, input [31:0] word);
        reg [31:0] value; integer j;
        begin value=previous^word;
            for(j=0;j<32;j=j+1) value=(value>>1)^(32'hedb88320 & {32{value[0]}});
            crc_word=value;
        end
    endfunction
    wire [5:0] f_consumed=from_gray(f_sync), source_consumed=from_gray(source_sync);
    wire [5:0] f_used=staged-f_consumed, source_used=staged-source_consumed;
    wire full=f_used>=32 || source_used>=32;
    wire terminal=cancelled || |state_sync[4:1];
    wire write_word=wr_en && wr_strb==4'hf && wr_addr==8'h08 && loading && loaded<144 && !terminal && !full;
    wire [12:0] write_address={staged[4:0],loaded};
    science_model_memory f_memory(.wr_clk(clk),.wr_en(write_word),
        .wr_addr(write_address),.wr_data(wr_data),.rd_clk(f_clk),
        .rd_addr(f_rd_addr),.rd_data(f_rd_data));
    science_model_memory source_memory(.wr_clk(clk),.wr_en(write_word),
        .wr_addr(write_address),.wr_data(wr_data),.rd_clk(source_clk),
        .rd_addr(source_rd_addr),.rd_data(source_rd_data));
    always_ff @(posedge f_clk or negedge rst_n) begin
        if(!rst_n) begin
            f_snapshot_req<=0; f_snapshot_ack<=0;
            held_origin<=0; held_active<=0; held_frame<=0; held_f_state<=0;
        end else begin
            f_snapshot_req<={f_snapshot_req[0],snapshot_request};
            if(f_snapshot_req[1]!=f_snapshot_ack) begin
                held_origin<=f_origin; held_active<=f_active_id; held_frame<=f_frame_sample0;
                held_f_state<={f_time_invalid,f_expired,f_active}; f_snapshot_ack<=f_snapshot_req[1];
            end
        end
    end
    always_ff @(posedge adc_clk or negedge rst_n) begin
        if(!rst_n) begin adc_snapshot_req<=0; adc_snapshot_ack<=0; held_adc<=0; end
        else begin
            adc_snapshot_req<={adc_snapshot_req[0],snapshot_request};
            if(adc_snapshot_req[1]!=adc_snapshot_ack) begin held_adc<=adc_sample0; adc_snapshot_ack<=adc_snapshot_req[1]; end
        end
    end
    always_comb begin
        rd_data=0;
        case(rd_addr)
            8'h00: rd_data={23'd0,publishing,snapshot_valid,snapshot_busy,cancelled,|state_sync[4:3],|state_sync[2:1],state_sync[0],armed,published!=0};
            8'h0c: rd_data={24'd0,loaded};
            8'h10: rd_data=~crc;
            8'h14: rd_data=expected_crc;
            8'h18: rd_data={26'd0,published};
            8'h1c: rd_data={26'd0,f_consumed};
            8'h20: rd_data={26'd0,source_consumed};
            8'h24: rd_data=errors;
            8'h28: rd_data=origin_sync[31:0];
            8'h2c: rd_data=origin_sync[63:32];
            8'h30: rd_data=active_sync[31:0];
            8'h34: rd_data=active_sync[63:32];
            8'h38: rd_data=output_sync[31:0];
            8'h3c: rd_data=output_sync[63:32];
            8'h40: rd_data=until_offset[31:0];
            8'h44: rd_data=until_offset[63:32];
            8'h48: rd_data=plan_tag[31:0];
            8'h4c: rd_data=plan_tag[63:32];
            8'h50: rd_data=32'h53434d31;
            8'h54: rd_data={26'd0,staged};
            8'h58: rd_data={26'd0,f_used};
            8'h5c: rd_data={26'd0,source_used};
            8'h60: rd_data=target_origin_sample0[31:0];
            8'h64: rd_data=target_origin_sample0[63:32];
            8'h68: rd_data=frame_sync[31:0];
            8'h6c: rd_data=frame_sync[63:32];
            8'h70: rd_data=adc_sync[31:0];
            8'h74: rd_data=adc_sync[63:32];
            8'h78: rd_data={29'd0,snapshot_f_state};
            8'h7c: rd_data=snapshot_sequence;
            default: rd_data=0;
        endcase
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            f_meta<=0; f_sync<=0; source_meta<=0; source_sync<=0; state_meta<=0; state_sync<=0;
            target_origin_sample0<=0; frame_sync<=0; adc_sync<=0;
            origin_sync<=0; active_sync<=0; output_sync<=0;
            snapshot_request<=0; snapshot_busy<=0; snapshot_valid<=0; snapshot_f_state<=0; snapshot_sequence<=0;
            f_snapshot_ack_sync<=0; adc_snapshot_ack_sync<=0; output_snapshot_ack_sync<=0;
            published<=0; published_gray<=0; staged<=0; publish_target<=0; publishing<=0; loaded<=0; loading<=0; armed<=0; cancelled<=0;
            arm_toggle<=0; cancel_toggle<=0; reset_toggle<=0;
            crc<=32'hffffffff; expected_crc<=0; errors<=0; magic<=0; version<=0; fs<=0;
            header_tag<=0; header_id<=0; header_ref<=0; header_until<=0; header_epoch<=0;
            header_config_crc<=0; plan_config_crc<=0; plan_rate<=0;
            plan_tag<=0; until_offset<=0; last_id<=0; source_epoch<=0;
        end else begin
            f_meta<=f_consumed_gray; f_sync<=f_meta;
            source_meta<=source_consumed_gray; source_sync<=source_meta;
            state_meta<={source_time_invalid,f_time_invalid,source_expired,f_expired,f_active}; state_sync<=state_meta;
            output_snapshot_ack_sync<={output_snapshot_ack_sync[0],output_snapshot_ack};
            f_snapshot_ack_sync<={f_snapshot_ack_sync[0],f_snapshot_ack};
            adc_snapshot_ack_sync<={adc_snapshot_ack_sync[0],adc_snapshot_ack};
            if(snapshot_busy && output_snapshot_ack_sync[1]==snapshot_request && f_snapshot_ack_sync[1]==snapshot_request && adc_snapshot_ack_sync[1]==snapshot_request) begin
                origin_sync<=held_origin; active_sync<=held_active; output_sync<=held_output; frame_sync<=held_frame; adc_sync<=held_adc;
                snapshot_f_state<=held_f_state; snapshot_busy<=0; snapshot_valid<=1; snapshot_sequence<=snapshot_sequence+1;
            end
            // Each visible pointer update changes one Gray bit. A validated
            // batch is released only after PUBLISH, one immutable slot/clock.
            if(publishing) begin
                published<=published_next; published_gray<=(published_next>>1)^published_next;
                if(published_next==publish_target) publishing<=0;
            end
            if(wr_en) begin
                if(wr_strb!=4'hf) errors<=errors+1;
                else if(wr_addr==8'h04 && wr_data==32) begin
                    if(!snapshot_busy) begin snapshot_request<=!snapshot_request; snapshot_busy<=1; snapshot_valid<=0; end
                    else errors<=errors+1;
                end else if(wr_addr==8'h04 && wr_data==8) begin
                    cancel_toggle<=!cancel_toggle; cancelled<=1; loading<=0; publishing<=0;
                end else if(wr_addr==8'h04 && wr_data==16 && !state_sync[0]) begin
                    reset_toggle<=!reset_toggle; published<=0; published_gray<=0; staged<=0; publish_target<=0; publishing<=0;
                    loaded<=0; loading<=0; armed<=0; cancelled<=0; until_offset<=0; last_id<=0;
                    plan_tag<=0; source_epoch<=0; plan_config_crc<=0; plan_rate<=0;
                end else if(terminal) errors<=errors+1;
                else case(wr_addr)
                    8'h04: case(wr_data)
                        1: if(!loading && !full && !publishing) begin loading<=1; loaded<=0; crc<=32'hffffffff; end
                           else errors<=errors+1;
                        2: if(loading && loaded==144 && expected_crc==~crc && magic==32'h53434d31 && version==1 &&
                              (fs==160 || fs==320) && header_ref==until_offset &&
                              header_until>header_ref && header_until-header_ref==64'd640000000 &&
                              header_id>last_id && header_epoch!=0 &&
                              (last_id==0 || (header_tag==plan_tag && header_epoch==source_epoch &&
                               header_config_crc==plan_config_crc && fs==plan_rate))) begin
                            staged<=staged+1; loading<=0; plan_tag<=header_tag;
                            until_offset<=header_until; last_id<=header_id; source_epoch<=header_epoch;
                            plan_config_crc<=header_config_crc; plan_rate<=fs;
                        end else errors<=errors+1;
                        3: if(!loading && !publishing && staged!=published) begin
                            publish_target<=staged; publishing<=1;
                        end else errors<=errors+1;
                        4: if(!armed && !loading && !publishing && published==32 && until_offset==64'd20480000000 && target_origin_sample0>adc_sync) begin
                            armed<=1; arm_toggle<=!arm_toggle;
                        end else errors<=errors+1;
                        default: errors<=errors+1;
                    endcase
                    8'h08: if(write_word) begin
                        loaded<=loaded+1; crc<=crc_word(crc,wr_data);
                        case(loaded)
                            0: magic<=wr_data; 1: version<=wr_data;
                            2: header_tag[31:0]<=wr_data; 3: header_tag[63:32]<=wr_data;
                            4: header_id[31:0]<=wr_data; 5: header_id[63:32]<=wr_data;
                            6: header_ref[31:0]<=wr_data; 7: header_ref[63:32]<=wr_data;
                            8: header_until[31:0]<=wr_data; 9: header_until[63:32]<=wr_data;
                            10: header_epoch[31:0]<=wr_data; 11: header_epoch[63:32]<=wr_data;
                            14: header_config_crc<=wr_data; 15: fs<=wr_data;
                            default: begin end
                        endcase
                    end else errors<=errors+1;
                    8'h14: expected_crc<=wr_data;
                    8'h60: if(!armed) target_origin_sample0[31:0]<=wr_data; else errors<=errors+1;
                    8'h64: if(!armed) target_origin_sample0[63:32]<=wr_data; else errors<=errors+1;
                    default: errors<=errors+1;
                endcase
            end
        end
    end
endmodule
// Three-clock read latency: registered 1K BRAM banks, then a registered
// bank mux. Avoid an 8K deep BRAM cascade in the 322-MHz read cycle. Writes
// are unpublished until the queue CRC/Gray-pointer transaction completes.
module science_model_memory (
    input wire wr_clk,wr_en,
    input wire [12:0] wr_addr,
    input wire [31:0] wr_data,
    input wire rd_clk,
    input wire [12:0] rd_addr,
    output logic [31:0] rd_data
);
    wire [31:0] bank_data[0:7];
    logic [2:0] select0,select1;
    always_ff @(posedge rd_clk) begin
        select0<=rd_addr[12:10];select1<=select0;
        rd_data<=bank_data[select1];
    end
    genvar b;
    generate for(b=0;b<8;b=b+1) begin: bank
        (* ram_style="block",cascade_height=1 *) logic [31:0] memory[0:1023];
        logic [31:0] ram_data,registered_data;
        always_ff @(posedge wr_clk)
            if(wr_en && wr_addr[12:10]==b) memory[wr_addr[9:0]]<=wr_data;
        always_ff @(posedge rd_clk) begin
            ram_data<=memory[rd_addr[9:0]];
            registered_data<=ram_data;
        end
        assign bank_data[b]=registered_data;
    end endgenerate
endmodule
`default_nettype wire
