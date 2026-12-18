`default_nettype none
// AXI-lite register adapter and DAC-clock model executor. The control bank is
// held immutable through request/ack; snapshots are copied only after the
// return handshake. No unsynchronised live multiword counter reads.
module science_source_controller #(
    parameter [63:0] MIN_MAP_LEAD_TICKS=64'd320000000,
    parameter integer ABSOLUTE_TIME=0
) (
    input wire ctrl_clk,ctrl_rst_n,
    input wire wr_en,input wire [7:0] wr_addr,input wire [31:0] wr_data,input wire [3:0] wr_strb,
    input wire [7:0] rd_addr,output logic [31:0] rd_data,
    input wire dac_clk,dac_rst_n,
    input wire [5:0] published_gray,
    input wire arm_toggle,cancel_toggle,reset_toggle,
    output wire [5:0] consumed_gray,
    output wire [12:0] model_rd_addr,input wire [31:0] model_rd_data,
    input wire sink_ready,
    output wire [1023:0] data,
    output wire [63:0] data_sample0,data_epoch,
    output wire data_valid,history_short,
    output wire selected,
    output wire calibrating,
    output logic active,expired,time_invalid,
    output logic [63:0] raw_counter,
    output wire [255:0] applied_identity,
    output wire [255:0] saturation_counts,
    output logic [63:0] invalid_start_adc,invalid_until_adc,
    output logic saturated
);
    localparam [31:0] FORMAT=32'h53524332;
    localparam [31:0] COEFF_ID=32'h544f4e31;
    // Commands: 1 configure/warm, 2 disable, 4 snapshot, 8 future start,
    // 16 qualify time map without resetting the source epoch or waveform.
    logic [31:0] shadow_flags,shadow_rms,shadow_uncertainty;
    logic [63:0] shadow_epoch,shadow_target_adc,shadow_offset,shadow_map_id,shadow_sky_map_id;
    // SRC2: 128 unmutes, 256 mutes all eight channels. Snapshot bit 10.
    logic [8:0] command;
    logic output_enable;
    logic signed [31:0] shadow_frequency=32'sd20000000;
    logic request_toggle,ack_toggle;
    (* ASYNC_REG="TRUE" *) logic [1:0] ack_sync,req_sync;
    logic ack_seen,req_seen,busy;
    logic [31:0] ctrl_errors,dac_errors;
    logic [31:0] snap_dac [0:47],snap_ctrl [0:47];
    integer cr;
    always_ff @(posedge ctrl_clk or negedge ctrl_rst_n) begin
        if(!ctrl_rst_n) begin
            shadow_frequency<=32'sd20000000;shadow_flags<=0;shadow_rms<=2048;shadow_uncertainty<=0;
            shadow_epoch<=1;shadow_target_adc<=0;shadow_offset<=0;shadow_map_id<=0;shadow_sky_map_id<=0;
            command<=0;request_toggle<=0;ack_sync<=0;ack_seen<=0;busy<=0;ctrl_errors<=0;
            for(cr=0;cr<48;cr=cr+1) snap_ctrl[cr]<=0;
        end else begin
            ack_sync<={ack_sync[0],ack_toggle};
            if(ack_sync[1]!=ack_seen) begin
                ack_seen<=ack_sync[1];busy<=0;
                for(cr=0;cr<48;cr=cr+1) snap_ctrl[cr]<=snap_dac[cr];
            end
            if(wr_en) begin
                if(wr_strb!=4'hf || busy) ctrl_errors<=ctrl_errors+1;
                else case(wr_addr)
                    8'h04: if(wr_data==1 || wr_data==2 || wr_data==4 || wr_data==8 || wr_data==16 || wr_data==32 || wr_data==64 || wr_data==128 || wr_data==256) begin
                        command<=wr_data[8:0];request_toggle<=!request_toggle;busy<=1;
                    end else ctrl_errors<=ctrl_errors+1;
                    8'h10: shadow_flags<=wr_data;
                    8'h14: shadow_rms<=wr_data;
                    8'h18: shadow_epoch[31:0]<=wr_data;
                    8'h1c: shadow_epoch[63:32]<=wr_data;
                    8'h20: shadow_target_adc[31:0]<=wr_data;
                    8'h24: shadow_target_adc[63:32]<=wr_data;
                    8'h28: shadow_offset[31:0]<=wr_data;
                    8'h2c: shadow_offset[63:32]<=wr_data;
                    8'h30: shadow_map_id[31:0]<=wr_data;
                    8'h34: shadow_map_id[63:32]<=wr_data;
                    8'h38: shadow_uncertainty<=wr_data;
                    8'h3c: shadow_frequency<=wr_data;
                    8'hf8: shadow_sky_map_id[31:0]<=wr_data;
                    8'hfc: shadow_sky_map_id[63:32]<=wr_data;
                    default: ctrl_errors<=ctrl_errors+1; // fixed frequency/seeds are read-only
                endcase
            end
        end
    end
    always_comb begin
        rd_data=0;
        case(rd_addr)
            8'h00:rd_data=FORMAT;
            8'h04:rd_data={30'd0,ack_seen,busy};
            8'h08:rd_data=snap_ctrl[0];
            8'h0c:rd_data=ctrl_errors+snap_ctrl[1];
            8'h10:rd_data=shadow_flags;
            8'h14:rd_data=shadow_rms;
            8'h18:rd_data=shadow_epoch[31:0];8'h1c:rd_data=shadow_epoch[63:32];
            8'h20:rd_data=shadow_target_adc[31:0];8'h24:rd_data=shadow_target_adc[63:32];
            8'h28:rd_data=shadow_offset[31:0];8'h2c:rd_data=shadow_offset[63:32];
            8'h30:rd_data=shadow_map_id[31:0];8'h34:rd_data=shadow_map_id[63:32];
            8'h38:rd_data=shadow_uncertainty;
            8'h3c:rd_data=snap_ctrl[42];
            8'h40:rd_data=32'h00007fff;8'h44:rd_data=32'd8;
            8'h48:rd_data=32'h00006000;8'h4c:rd_data=32'd0;
            8'h50:rd_data=snap_ctrl[2];8'h54:rd_data=snap_ctrl[3];
            8'h58:rd_data=snap_ctrl[4];8'h5c:rd_data=snap_ctrl[5];
            8'h60:rd_data=snap_ctrl[6];8'h64:rd_data=snap_ctrl[7];
            8'h68:rd_data=snap_ctrl[8];8'h6c:rd_data=snap_ctrl[9];
            8'h70:rd_data=snap_ctrl[10];8'h74:rd_data=snap_ctrl[11];
            8'h78:rd_data=32'd40;
            8'h7c:rd_data=COEFF_ID;
            8'ha0:rd_data=snap_ctrl[20];8'ha4:rd_data=snap_ctrl[21];8'ha8:rd_data=snap_ctrl[22];
            8'hac:rd_data=snap_ctrl[23];8'hb0:rd_data=snap_ctrl[24];
            8'hb4:rd_data=snap_ctrl[25];8'hb8:rd_data=snap_ctrl[26];
            8'hbc:rd_data=snap_ctrl[27];8'hc0:rd_data=snap_ctrl[28];
            8'hc4:rd_data=snap_ctrl[29];8'hc8:rd_data=snap_ctrl[30];
            8'hcc:rd_data=snap_ctrl[31];8'hd0:rd_data=snap_ctrl[32];
            8'hd4:rd_data=snap_ctrl[33];8'hd8:rd_data=snap_ctrl[34];
            8'hdc:rd_data=snap_ctrl[35];8'he0:rd_data=snap_ctrl[36];
            8'he4:rd_data=snap_ctrl[37];8'he8:rd_data=snap_ctrl[38];
            8'hec:rd_data=snap_ctrl[39];8'hf0:rd_data=snap_ctrl[40];
            8'hf4:rd_data=snap_ctrl[41];
            8'hf8:rd_data=snap_ctrl[43];8'hfc:rd_data=snap_ctrl[44];
            default:begin
                if(rd_addr>=8'h80 && rd_addr<=8'h9c && rd_addr[1:0]==0)
                    rd_data=snap_ctrl[12+((rd_addr-8'h80)>>2)];
            end
        endcase
    end

    wire pending;
    wire [63:0] next_tag,next_id,next_ref,next_until,next_epoch,next_source_id;
    wire [31:0] next_crc,next_rate;
    wire [511:0] next_delay,next_delay_rate,next_phase,next_phase_rate;
    wire take;
    science_model_reader #(.SOURCE_BANK(ABSOLUTE_TIME ? 0 : 1),.WORD_COUNT(ABSOLUTE_TIME ? 80 : 144)) reader(
        .clk(dac_clk),.rst_n(dac_rst_n),.reset_toggle(reset_toggle),
        .published_gray(published_gray),.consumed_gray(consumed_gray),
        .rd_addr(model_rd_addr),.rd_data(model_rd_data),.take(take),.pending(pending),
        .plan_tag(next_tag),.segment_id(next_id),.reference_offset(next_ref),.until_offset(next_until),
        .source_epoch(next_epoch),.source_model_id(next_source_id),.config_crc(next_crc),.sample_rate_msps(next_rate),
        .delay_q48(next_delay),.delay_rate_q48(next_delay_rate),.phase_u64(next_phase),.phase_rate_i64(next_phase_rate));
    logic enabled,wide,mapping_valid,armed,marker;
    logic [1:0] frequency;
    logic [1:0] iq;
    logic [15:0] amplitude;
    logic [63:0] epoch,target_adc,source_offset,map_id,sky_map_id,origin,until_offset,segment_id,tag,source_id;
    logic [63:0] absolute_until;
    wire [63:0] prepared_until;
    logic [3:0] pending_age;
    logic compatible_cached;
    wire [63:0] negative_target,source_interval;
    science_add64_pipeline target_negate(.clk(dac_clk),.a(~target_adc),.b(64'd1),.sum(negative_target));
    science_add64_pipeline interval_subtract(.clk(dac_clk),.a(next_until),.b(negative_target),.sum(source_interval));
    science_add64_pipeline deadline_add(.clk(dac_clk),.a(origin),.b(ABSOLUTE_TIME ? source_interval : next_until),.sum(prepared_until));
    logic [31:0] map_uncertainty;
    wire signed [65:0] candidate_origin=$signed({2'b00,shadow_target_adc})-
        $signed({{2{source_offset[63]}},source_offset});
    logic [2:0] warm_load_count;
    (* ASYNC_REG="TRUE" *) logic [1:0] arm_sync,cancel_sync,reset_sync;
    logic arm_seen,cancel_seen,reset_seen;
    wire boundary=armed && !expired && !time_invalid &&
        ((!active && raw_counter==origin) || (active && raw_counter==absolute_until));
    wire compatible=pending && pending_age>=8 && compatible_cached;
    always_ff @(posedge dac_clk or negedge dac_rst_n) begin
        if(!dac_rst_n) begin pending_age<=0;compatible_cached<=0;end
        else begin
            if(!pending || take) pending_age<=0;
            else if(pending_age!=15) pending_age<=pending_age+1'b1;
            compatible_cached<=next_epoch==epoch && (next_rate==160 || next_rate==320) &&
                next_ref==(active ? until_offset : (ABSOLUTE_TIME ? target_adc : 0)) && next_until>next_ref &&
                (!active || (next_tag==tag && next_id>segment_id)) && (!ABSOLUTE_TIME || next_source_id==sky_map_id);
        end
    end
    assign take=boundary && compatible;
    wire warm_load=warm_load_count==1;
    wire producer_fault,producer_expired;
    assign applied_identity={58'd0,(!data_valid || history_short),producer_fault,saturated,time_invalid,expired,active,sky_map_id,epoch,segment_id};
    wire [63:0] invalid_samples,sink_refusals;
    assign selected=enabled;
    assign calibrating=marker;
    science_dac_source producer(
        .clk(dac_clk),.rst_n(dac_rst_n),.enable(enabled && !expired && !time_invalid),
        .output_enable(output_enable),.mode_wideband(wide),.iq_mode(iq),.frequency_select(frequency),.calibration_marker(marker),.rms_adu(amplitude),.raw_sample0(raw_counter),.source_epoch(epoch),
        .model_load(warm_load || take),.reference_sample0(raw_counter),
        .valid_until_sample0(take ? prepared_until : 64'hffffffffffffffff),
        .delay_q48_vec(warm_load ? 512'd0 : next_delay),.delay_rate_q48_vec(warm_load ? 512'd0 : next_delay_rate),
        .phase_u64_vec(warm_load ? 512'd0 : next_phase),.phase_rate_i64_vec(warm_load ? 512'd0 : next_phase_rate),
        .sink_ready(sink_ready),.m_data(data),.m_sample0(data_sample0),.m_source_epoch(data_epoch),
        .m_valid(data_valid),.m_history_short(history_short),.m_expired(producer_expired),.fault(producer_fault),
        .saturation_count_vec(saturation_counts),.invalid_sample_count(invalid_samples),.sink_refusal_count(sink_refusals));
    integer ds;
    always_ff @(posedge dac_clk or negedge dac_rst_n) begin
        if(!dac_rst_n) begin
            req_sync<=0;req_seen<=0;ack_toggle<=0;dac_errors<=0;
            output_enable<=0;enabled<=0;wide<=0;marker<=0;frequency<=0;iq<=2;amplitude<=2048;epoch<=0;
            target_adc<=0;source_offset<=0;map_id<=0;sky_map_id<=0;origin<=0;map_uncertainty<=0;
            mapping_valid<=0;armed<=0;active<=0;expired<=0;time_invalid<=0;raw_counter<=0;
            invalid_start_adc<=0;invalid_until_adc<=0;saturated<=0;
            warm_load_count<=0;until_offset<=0;absolute_until<=0;segment_id<=0;tag<=0;source_id<=0;
            arm_sync<=0;cancel_sync<=0;reset_sync<=0;arm_seen<=0;cancel_seen<=0;reset_seen<=0;
            for(ds=0;ds<48;ds=ds+1) snap_dac[ds]<=0;
        end else begin
            raw_counter<=raw_counter+4;
            req_sync<={req_sync[0],request_toggle};
            arm_sync<={arm_sync[0],arm_toggle};cancel_sync<={cancel_sync[0],cancel_toggle};reset_sync<={reset_sync[0],reset_toggle};
            if(warm_load_count!=0) warm_load_count<=warm_load_count-1'b1;
            // The producer observes a new epoch one DAC edge after configure.
            // Ignore its previous epoch's counters while that reset propagates.
            if(warm_load_count==0 && |saturation_counts) saturated<=1;
            // Preserve close invalid intervals as one conservative union.
            // A previous interval may be replaced only after 131072 ticks,
            // longer than current 160-MHz PFB history plus coarse lookback.
            if(active && data_epoch==epoch && data_sample0>=origin &&
               (!data_valid || history_short || !sink_ready)) begin
                if(invalid_until_adc==0 || data_sample0+source_offset>invalid_until_adc+131072)
                    invalid_start_adc<=data_sample0+source_offset;
                invalid_until_adc<=data_sample0+source_offset+4;
            end
            if(req_sync[1]!=req_seen) begin
                req_seen<=req_sync[1];ack_toggle<=!ack_toggle;
                case(command)
                    1: if(!armed && !active && shadow_flags[31:5]==0 && shadow_flags[3:2]!=1 &&
                          !shadow_flags[1] && (shadow_frequency==20000000 || shadow_frequency== -20000000 || shadow_frequency==40000000) &&
                          shadow_rms>0 && shadow_rms<=8192 && shadow_epoch!=0 &&
                          shadow_epoch!=epoch) begin
                        output_enable<=0;enabled<=shadow_flags[0];wide<=shadow_flags[1];iq<=shadow_flags[3:2];amplitude<=shadow_rms[15:0];
                        epoch<=shadow_epoch;warm_load_count<=3;mapping_valid<=0;marker<=0;sky_map_id<=0;
                        frequency<=shadow_frequency== -20000000 ? 1 : shadow_frequency==40000000 ? 2 : 0;
                        expired<=0;time_invalid<=0;segment_id<=0;tag<=0;source_id<=0;until_offset<=0;
                        invalid_start_adc<=0;invalid_until_adc<=0;saturated<=0;
                    end else dac_errors<=dac_errors+1;
                    2:begin output_enable<=0;marker<=0;enabled<=0;armed<=0;active<=0;mapping_valid<=0;end
                    4:begin end
                    8: if(enabled && !marker && !armed && !active && !expired && !time_invalid && mapping_valid &&
                          (!ABSOLUTE_TIME || shadow_sky_map_id!=0) &&
                          candidate_origin[65:64]==0 && candidate_origin[1:0]==0 &&
                          candidate_origin[63:0]>raw_counter &&
                          candidate_origin[63:0]-raw_counter>=MIN_MAP_LEAD_TICKS) begin
                        target_adc<=shadow_target_adc;
                        origin<=candidate_origin[63:0];sky_map_id<=shadow_sky_map_id;
                    end else dac_errors<=dac_errors+1;
                    16: if(enabled && !armed && !active && !expired && !time_invalid &&
                           shadow_flags[4] && shadow_map_id!=0 && shadow_uncertainty<=4 && shadow_offset[1:0]==0) begin
                        source_offset<=shadow_offset;map_id<=shadow_map_id;
                        map_uncertainty<=shadow_uncertainty;mapping_valid<=1;
                        target_adc<=0;origin<=0;sky_map_id<=0; // changed physical map requires a new future target
                    end else dac_errors<=dac_errors+1;
                    32: if(enabled && !armed && !active && !expired && !time_invalid) begin marker<=1;mapping_valid<=0;end
                        else dac_errors<=dac_errors+1;
                    64: if(enabled && !armed && !active && !expired && !time_invalid) marker<=0;
                        else dac_errors<=dac_errors+1;
                    128: if(enabled && !expired && !time_invalid && !producer_fault)
                             output_enable<=1;
                         else dac_errors<=dac_errors+1;
                    256: output_enable<=0;
                    default:dac_errors<=dac_errors+1;
                endcase
                // The response is a coherent pre-command snapshot. Host must
                // issue SNAPSHOT after ACK to obtain post-command state.
                snap_dac[0]<={21'd0,output_enable,marker,producer_fault,history_short,data_valid,mapping_valid,time_invalid,expired,active,armed,enabled};
                snap_dac[1]<=dac_errors;snap_dac[2]<=raw_counter[31:0];snap_dac[3]<=raw_counter[63:32];
                snap_dac[4]<=segment_id[31:0];snap_dac[5]<=segment_id[63:32];snap_dac[6]<=tag[31:0];snap_dac[7]<=tag[63:32];
                snap_dac[8]<=invalid_samples[31:0];snap_dac[9]<=invalid_samples[63:32];
                snap_dac[10]<=sink_refusals[31:0];snap_dac[11]<=sink_refusals[63:32];
                for(ds=0;ds<8;ds=ds+1) snap_dac[12+ds]<=saturation_counts[ds*32+:32];
                snap_dac[20]<={29'd0,producer_fault,history_short,data_valid};
                snap_dac[21]<=data_sample0[31:0];snap_dac[22]<=data_sample0[63:32];
                snap_dac[23]<=origin[31:0];snap_dac[24]<=origin[63:32];
                snap_dac[25]<=epoch[31:0];snap_dac[26]<=epoch[63:32];
                snap_dac[27]<=target_adc[31:0];snap_dac[28]<=target_adc[63:32];
                snap_dac[29]<=source_offset[31:0];snap_dac[30]<=source_offset[63:32];
                snap_dac[31]<=map_id[31:0];snap_dac[32]<=map_id[63:32];
                snap_dac[33]<=map_uncertainty;snap_dac[34]<={12'd0,amplitude,iq,wide,enabled};
                snap_dac[35]<=source_id[31:0];snap_dac[36]<=source_id[63:32];
                snap_dac[37]<=invalid_start_adc[31:0];snap_dac[38]<=invalid_start_adc[63:32];
                snap_dac[39]<=invalid_until_adc[31:0];snap_dac[40]<=invalid_until_adc[63:32];
                snap_dac[41]<={31'd0,saturated};
                snap_dac[42]<=frequency==1 ? -32'sd20000000 : frequency==2 ? 32'sd40000000 : 32'sd20000000;
                snap_dac[43]<=sky_map_id[31:0];snap_dac[44]<=sky_map_id[63:32];
            end
            if(expired || time_invalid || reset_sync[1]!=reset_seen || cancel_sync[1]!=cancel_seen)
                output_enable<=0;
            if(reset_sync[1]!=reset_seen) begin
                reset_seen<=reset_sync[1];armed<=0;active<=0;expired<=0;time_invalid<=0;
                mapping_valid<=0;sky_map_id<=0;until_offset<=0;segment_id<=0;tag<=0;
                if(enabled) warm_load_count<=3;
                arm_seen<=arm_sync[1];cancel_seen<=cancel_sync[1];
            end else if(cancel_sync[1]!=cancel_seen) begin
                cancel_seen<=cancel_sync[1];armed<=0;active<=0;time_invalid<=1;
            end else begin
                if(arm_sync[1]!=arm_seen) begin
                    arm_seen<=arm_sync[1];
                    if(enabled && !marker && mapping_valid && map_id!=0 && map_uncertainty<=4 && pending && next_ref==(ABSOLUTE_TIME ? target_adc : 0) && next_epoch==epoch &&
                       (!ABSOLUTE_TIME || (sky_map_id!=0 && next_source_id==sky_map_id)) &&
                       origin>raw_counter && origin-raw_counter>=16 && !expired && !time_invalid)
                        armed<=1;
                    else begin time_invalid<=1;dac_errors<=dac_errors+1;end
                end
                if(boundary) begin
                    if(compatible) begin
                        active<=1;until_offset<=next_until;absolute_until<=prepared_until;
                        segment_id<=next_id;tag<=next_tag;source_id<=ABSOLUTE_TIME ? next_id : next_source_id;
                    end else begin expired<=1;active<=0;armed<=0;end
                end else if(armed && ((!active&&raw_counter>origin)||(active&&raw_counter>absolute_until))) begin
                    expired<=1;active<=0;armed<=0;
                end
                if(enabled && producer_fault && warm_load_count==0 &&
                   !(req_sync[1]!=req_seen && command==1)) begin
                    time_invalid<=1;active<=0;armed<=0;
                end
            end
        end
    end
endmodule
`default_nettype wire
