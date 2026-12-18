`default_nettype none
// Eight continuous analytic tones, four raw samples per 80-MHz clock.
// Source advance Q16.48 + RF-centre turns Q0.64 retain T510_TRACKING_V1.
// Frequency selection: 0=+20 MHz, 1=-20 MHz, 2=+40 MHz (RF centre 200 MHz).
// Ten-clock scheduling-to-output latency, including physical Q lookahead.
module science_dac_source #(
    parameter SINE_FILE="rtl/science_source_tone_quarter.mem"
) (
    input wire clk,rst_n,enable,output_enable,mode_wideband,
    input wire [1:0] iq_mode,frequency_select,
    input wire calibration_marker,
    input wire [15:0] rms_adu, // legacy name; actual complex-voltage peak ADU
    input wire [63:0] raw_sample0,source_epoch,
    input wire model_load,
    input wire [63:0] reference_sample0,valid_until_sample0,
    input wire [511:0] delay_q48_vec,delay_rate_q48_vec,phase_u64_vec,phase_rate_i64_vec,
    input wire sink_ready,
    output logic [1023:0] m_data,
    output logic [63:0] m_sample0,m_source_epoch,
    output logic m_valid,m_history_short,m_expired,fault,
    output logic [255:0] saturation_count_vec,
    output logic [63:0] invalid_sample_count,sink_refusal_count
);
    logic [63:0] epoch_seen,prior_raw,deadline;
    logic have_raw,model_present;
    wire clear=!rst_n || source_epoch!=epoch_seen;
    wire bad_load=model_load && reference_sample0!=raw_sample0;
    logic signed [63:0] delay_now[0:7],delay_rate[0:7];
    logic [63:0] phase_now[0:7],phase_rate[0:7];
    logic [63:0] carrier_phases[0:7][0:3],slow_phases[0:7][0:3];
    logic [63:0] carrier_step[0:7],slow_step[0:7];
    logic range_bad;
    wire [7:0] delay_invalid;
    genvar guard_lane;
    generate for(guard_lane=0;guard_lane<8;guard_lane=guard_lane+1) begin: DELAY_GUARD
        science_source_delay_guard guard(
            .delay_q48(model_load ? delay_q48_vec[guard_lane*64+:64] : delay_now[guard_lane]),
            .rate_q48(model_load ? delay_rate_q48_vec[guard_lane*64+:64] : delay_rate[guard_lane]),
            .invalid(delay_invalid[guard_lane]));
    end endgenerate
    logic [14:0] marker_state;
    logic marker_half;
    always_ff @(posedge clk) begin
        if(clear || !calibration_marker || !enable) begin marker_state<=15'h7fff;marker_half<=0;end
        else begin
            marker_half<=!marker_half;
            if(marker_half) marker_state<={marker_state[13:0],marker_state[14]^marker_state[13]};
        end
    end
    function automatic [63:0] delay_turns(input signed [63:0] value,input [1:0] frequency);
        begin
            case(frequency)
                0:delay_turns=value<<12;
                1:delay_turns=-(value<<12);
                2:delay_turns=value<<13;
                default:delay_turns=0;
            endcase
        end
    endfunction
    function automatic [63:0] carrier_turns(input [63:0] n,input [1:0] frequency);
        begin
            case(frequency)
                0:carrier_turns=n<<60;
                1:carrier_turns=-(n<<60);
                2:carrier_turns=n<<61;
                default:carrier_turns=0;
            endcase
        end
    endfunction
    always_comb begin
        range_bad=mode_wideband || frequency_select==3 || |delay_invalid;
        for(integer ch=0;ch<8;ch=ch+1) begin
            carrier_phases[ch][0]=carrier_turns(raw_sample0,frequency_select)+
                delay_turns(model_load ? delay_q48_vec[ch*64+:64] : delay_now[ch],frequency_select);
            carrier_step[ch]=carrier_turns(64'd1,frequency_select)+
                delay_turns(model_load ? delay_rate_q48_vec[ch*64+:64] : delay_rate[ch],frequency_select);
            carrier_phases[ch][1]=carrier_phases[ch][0]+carrier_step[ch];
            carrier_phases[ch][2]=carrier_phases[ch][0]+(carrier_step[ch]<<1);
            carrier_phases[ch][3]=carrier_phases[ch][0]+(carrier_step[ch]<<1)+carrier_step[ch];
            slow_phases[ch][0]=(model_load ? phase_u64_vec[ch*64+:64] : phase_now[ch])^
                ((calibration_marker && marker_state[14]) ? 64'h8000000000000000 : 64'd0);
            slow_step[ch]=model_load ? phase_rate_i64_vec[ch*64+:64] : phase_rate[ch];
            slow_phases[ch][1]=slow_phases[ch][0]+slow_step[ch];
            slow_phases[ch][2]=slow_phases[ch][0]+(slow_step[ch]<<1);
            slow_phases[ch][3]=slow_phases[ch][0]+(slow_step[ch]<<1)+slow_step[ch];
        end
    end
    always_ff @(posedge clk) begin
        if(clear) begin
            epoch_seen<=source_epoch;prior_raw<=raw_sample0;have_raw<=0;model_present<=0;deadline<=0;fault<=0;
            for(integer ch=0;ch<8;ch=ch+1) begin delay_now[ch]<=0;delay_rate[ch]<=0;phase_now[ch]<=0;phase_rate[ch]<=0;end
        end else if(enable) begin
            prior_raw<=raw_sample0;have_raw<=1;
            if((have_raw && raw_sample0!=prior_raw+4) || bad_load || range_bad) fault<=1;
            if(model_load && !bad_load) begin
                model_present<=1;deadline<=valid_until_sample0;
                for(integer ch=0;ch<8;ch=ch+1) begin
                    delay_rate[ch]<=delay_rate_q48_vec[ch*64+:64];phase_rate[ch]<=phase_rate_i64_vec[ch*64+:64];
                    delay_now[ch]<=$signed(delay_q48_vec[ch*64+:64])+($signed(delay_rate_q48_vec[ch*64+:64])<<<2);
                    phase_now[ch]<=phase_u64_vec[ch*64+:64]+(phase_rate_i64_vec[ch*64+:64]<<2);
                end
            end else for(integer ch=0;ch<8;ch=ch+1) begin
                delay_now[ch]<=delay_now[ch]+(delay_rate[ch]<<<2);phase_now[ch]<=phase_now[ch]+(phase_rate[ch]<<2);
            end
        end
    end
    logic [63:0] sample_pipe[0:7],epoch_pipe[0:7];
    logic [15:0] amplitude_pipe[0:4];
    logic [1:0] mode_pipe[0:9];
    logic [7:0] valid_pipe,short_pipe,expired_pipe;
    wire expired_now=raw_sample0+3>=(model_load ? valid_until_sample0 : deadline);
    always_ff @(posedge clk) begin
        sample_pipe[0]<=raw_sample0;epoch_pipe[0]<=source_epoch;amplitude_pipe[0]<=rms_adu;mode_pipe[0]<=iq_mode;
        for(integer t=1;t<8;t=t+1) begin sample_pipe[t]<=sample_pipe[t-1];epoch_pipe[t]<=epoch_pipe[t-1];end
        for(integer t=1;t<5;t=t+1) amplitude_pipe[t]<=amplitude_pipe[t-1];
        for(integer t=1;t<10;t=t+1) mode_pipe[t]<=mode_pipe[t-1];
        if(clear) begin valid_pipe<=0;short_pipe<=8'hff;expired_pipe<=0;end
        else begin
            valid_pipe<={valid_pipe[6:0],enable && (model_present||model_load) && !fault && !bad_load && !range_bad && !expired_now};
            short_pipe<={short_pipe[6:0],!(model_present||model_load)};
            expired_pipe<={expired_pipe[6:0],expired_now};
        end
    end
    logic [1023:0] analytic_data,previous_data;
    logic [63:0] analytic_sample0,analytic_epoch,previous_sample0,previous_epoch,preceding_epoch;
    logic analytic_valid,analytic_short,analytic_expired,previous_valid,previous_short,previous_expired;
    logic preceding_valid,preceding_short,preceding_expired;
    logic [63:0] analytic_clip_bits,previous_clip_bits;
    logic [7:0] preceding_q_clipped;
    logic [15:0] preceding_q[0:7];
    function automatic [15:0] clamp16(input signed [19:0] value);
        begin clamp16=value>32767 ? 16'h7fff : value< -32768 ? 16'h8000 : value[15:0];end
    endfunction
    genvar g,k;
    generate for(g=0;g<8;g=g+1) begin: INPUT_LANE
        for(k=0;k<4;k=k+1) begin: SUBSAMPLE
            logic [63:0] carrier,slow,angle;
            wire signed [17:0] cs,sn;
            always_ff @(posedge clk) begin carrier<=carrier_phases[g][k];slow<=slow_phases[g][k];angle<=carrier+slow;end
            science_tone_lookup #(.FILE(SINE_FILE)) cosine(.clk(clk),.phase(angle+64'h4000000000000000),.voltage(cs));
            science_tone_lookup #(.FILE(SINE_FILE)) sine(.clk(clk),.phase(angle),.voltage(sn));
            logic signed [35:0] product_i,product_q;
            logic [31:0] voltage_pipe[0:1];
            logic [1:0] clips[0:1];
            wire signed [19:0] ri,rq;
            science_round_q16 round_i(.value(product_i),.rounded(ri));
            science_round_q16 round_q(.value(product_q),.rounded(rq));
            always_ff @(posedge clk) begin
                product_i<=cs*$signed({1'b0,amplitude_pipe[4]});product_q<=sn*$signed({1'b0,amplitude_pipe[4]});
                voltage_pipe[0]<={clamp16(rq),clamp16(ri)};
                clips[0]<={(rq>32767||rq< -32768),(ri>32767||ri< -32768)};
                for(integer t=1;t<2;t=t+1) begin voltage_pipe[t]<=voltage_pipe[t-1];clips[t]<=clips[t-1];end
                analytic_data[g*128+k*32+:32]<=voltage_pipe[1];
                analytic_clip_bits[g*8+k*2+:2]<=clips[1];
            end
        end
    end endgenerate
    always_ff @(posedge clk) begin
        analytic_sample0<=sample_pipe[7];analytic_epoch<=epoch_pipe[7];
        analytic_valid<=!clear && valid_pipe[7];analytic_short<=clear || short_pipe[7];analytic_expired<=expired_pipe[7];
    end
    integer oa,ob,oc;
    reg signed [16:0] out_q;
    reg out_good,out_q_clipped;
    always_ff @(posedge clk) begin
        if(clear) begin
            previous_data<=0;previous_sample0<=0;previous_epoch<=0;
            previous_valid<=0;previous_short<=0;previous_expired<=0;
            preceding_valid<=0;preceding_short<=0;preceding_expired<=0;preceding_epoch<=0;
            m_data<=0;m_sample0<=0;m_source_epoch<=0;m_valid<=0;
            m_history_short<=0;m_expired<=0;saturation_count_vec<=0;
            invalid_sample_count<=0;sink_refusal_count<=0;
            previous_clip_bits<=0;preceding_q_clipped<=0;
            for(oa=0;oa<8;oa=oa+1) preceding_q[oa]<=0;
        end else begin
            previous_data<=analytic_data;previous_sample0<=analytic_sample0;previous_epoch<=analytic_epoch;
            previous_clip_bits<=analytic_clip_bits;
            previous_valid<=analytic_valid;previous_short<=analytic_short;previous_expired<=analytic_expired;
            preceding_valid<=previous_valid;preceding_short<=previous_short;
            preceding_expired<=previous_expired;preceding_epoch<=previous_epoch;
            m_sample0<=previous_sample0;m_source_epoch<=previous_epoch;
            out_good=previous_valid &&
                (mode_pipe[9]!=2 || (analytic_valid && analytic_epoch==previous_epoch)) &&
                (mode_pipe[9]!=3 || (preceding_valid && preceding_epoch==previous_epoch));
            m_valid<=out_good;
            m_history_short<=previous_short || (mode_pipe[9]==2 && analytic_short) ||
                (mode_pipe[9]==3 && preceding_short);
            m_expired<=previous_expired || (mode_pipe[9]==2 && analytic_expired) ||
                (mode_pipe[9]==3 && preceding_expired);
            if(previous_short || previous_expired || (previous_valid&&!out_good)) invalid_sample_count<=invalid_sample_count+4;
            if(out_good&&!sink_ready) sink_refusal_count<=sink_refusal_count+4;
            for(oa=0;oa<8;oa=oa+1) begin
                preceding_q[oa]<=previous_data[oa*128+3*32+16 +: 16];
                preceding_q_clipped[oa]<=previous_clip_bits[oa*8+7];
                oc=0;
                for(ob=0;ob<4;ob=ob+1) begin
                    if(mode_pipe[9]==2) begin
                        if(ob<3) out_q=-$signed({previous_data[oa*128+(ob+1)*32+31],previous_data[oa*128+(ob+1)*32+16 +: 16]});
                        else out_q=-$signed({analytic_data[oa*128+31],analytic_data[oa*128+16 +: 16]});
                        out_q_clipped=ob<3 ? previous_clip_bits[oa*8+(ob+1)*2+1] : analytic_clip_bits[oa*8+1];
                    end else if(mode_pipe[9]==3) begin
                        if(ob==0) out_q=-$signed({preceding_q[oa][15],preceding_q[oa]});
                        else out_q=-$signed({previous_data[oa*128+(ob-1)*32+31],previous_data[oa*128+(ob-1)*32+16 +: 16]});
                        out_q_clipped=ob==0 ? preceding_q_clipped[oa] : previous_clip_bits[oa*8+(ob-1)*2+1];
                    end else begin
                        out_q=$signed(previous_data[oa*128+ob*32+16 +: 16]);
                        out_q_clipped=previous_clip_bits[oa*8+ob*2+1];
                    end
                    // Mute only the final registered IQ. Keep history and diagnostics live.
                    if(out_good && output_enable) begin
                        m_data[oa*128+ob*32 +: 16]<=previous_data[oa*128+ob*32 +: 16];
                        m_data[oa*128+ob*32+16 +: 16]<=out_q>32767 ? 16'h7fff : out_q[15:0];
                    end else m_data[oa*128+ob*32 +: 32]<=0;
                    if(out_good) begin
                        if(out_q>32767) oc=oc+1;
                        if(previous_clip_bits[oa*8+ob*2]) oc=oc+1;
                        if(out_q_clipped) oc=oc+1;
                    end
                end
                if(out_good) saturation_count_vec[oa*32 +: 32]<=saturation_count_vec[oa*32 +: 32]+oc;
            end
        end
    end
endmodule

// Check the complete four-sample beat with explicit two's-complement widths.
// Avoid mixed signed/unsigned comparisons after loop unrolling: the production
// mapped design previously classified the all-zero warmup model as out of range.
// 66 bits retain delay + 3*rate even at both signed-64 endpoints.
module science_source_delay_guard (
    input wire [63:0] delay_q48,rate_q48,
    output wire invalid
);
    localparam [65:0] DELAY_LIMIT={2'b00,64'h0fff000000000000};
    localparam [63:0] RATE_LIMIT=64'h0000000400000000;
    wire [65:0] delay_ext={{2{delay_q48[63]}},delay_q48};
    wire [65:0] rate_ext={{2{rate_q48[63]}},rate_q48};
    wire [65:0] last_delay=delay_ext+(rate_ext<<1)+rate_ext;
    // A linear sequence reaches both extrema at its endpoints. Each sum
    // fits in 66 bits even for arbitrary signed-64 inputs. In unsigned
    // two's complement the forbidden interval is (limit, 2**width-limit).
    function automatic outside_delay(input [65:0] value);
        outside_delay = value > DELAY_LIMIT && value < (66'd0-DELAY_LIMIT);
    endfunction
    assign invalid=(rate_q48 > RATE_LIMIT && rate_q48 < (64'd0-RATE_LIMIT)) ||
                   outside_delay(delay_ext) || outside_delay(last_delay);
endmodule

// Round to nearest, ties away from zero. The high slice is floor(value/65536),
// including for negative inputs. Add one above half, or at a positive tie.
// Only the integer field needs a carry chain.
module science_round_q16(input wire signed [35:0] value, output wire signed [19:0] rounded);
    wire increment=value[15] && ((|value[14:0]) || !value[35]);
    assign rounded=value[35:16]+{19'd0,increment};
endmodule

// Synchronous endpoint-aware quarter-wave ROM -> difference product -> rounded
// interpolation. Q16 coefficients, 1024 intervals, 16 fractional phase bits.
module science_tone_lookup #(parameter FILE="rtl/science_source_tone_quarter.mem")(
    input wire clk,input wire [63:0] phase,output logic signed [17:0] voltage
);
    (* rom_style="block" *) logic signed [17:0] table_q[0:1023];
    initial $readmemh(FILE,table_q);
    wire [10:0] index={1'b0,phase[61:52]};
    wire [10:0] a=phase[62] ? 11'd1024-index : index;
    wire [10:0] b=phase[62] ? 11'd1023-index : index+11'd1;
    logic signed [17:0] qa,qb,base;
    logic peak_a,peak_b,negative,negative_d;
    logic [15:0] fraction;
    wire signed [17:0] va=peak_a ? 18'sd65536 : qa,vb=peak_b ? 18'sd65536 : qb;
    // Keep the subtraction self-contained at its exact width. Context-widening
    // it inside the multiply otherwise infers a 36-bit subtractor/two DSPs.
    wire signed [18:0] difference=$signed({vb[17],vb})-$signed({va[17],va});
    logic signed [35:0] product;
    wire signed [19:0] rounded;
    science_round_q16 round_interpolant(.value(product),.rounded(rounded));
    wire signed [19:0] result=$signed(base)+rounded;
    always_ff @(posedge clk) begin
        qa<=table_q[a[9:0]];qb<=table_q[b[9:0]];peak_a<=a[10];peak_b<=b[10];
        fraction<=phase[51:36];negative<=phase[63];
        product<=difference*$signed({1'b0,fraction});
        base<=va;negative_d<=negative;
        voltage<=negative_d ? -result : result;
    end
endmodule

// Production lookup and complete one-input anti-alias mapping witness.
module science_source_memory_probe (
    input wire clk,input wire [63:0] phase,output wire signed [17:0] voltage,
    input wire aa_rst_n,aa_clear,aa_enable,aa_valid,aa_output_ready,
    input wire [127:0] aa_input,input wire [63:0] aa_time,input wire [31:0] aa_user,
    output wire aa_input_ready,aa_output_valid,aa_output_last,
    output wire [127:0] aa_output,output wire [63:0] aa_output_time,
    output wire [31:0] aa_output_user,aa_outputs,aa_drops,
    input wire [63:0] guard_delay,guard_rate,output wire guard_invalid
);
    // Keep only the OOC witness boundary stable for its mapped simulation.
    // Production DELAY_GUARD instances retain normal whole-design optimization.
    (* keep_hierarchy="yes" *) science_source_delay_guard guard(.delay_q48(guard_delay),.rate_q48(guard_rate),.invalid(guard_invalid));
    science_tone_lookup lookup(.clk(clk),.phase(phase),.voltage(voltage));
    science_decim2_halfband_aa #(.NINPUT(1)) aa (
        .clk(clk),.rst_n(aa_rst_n),.clear(aa_clear),.enable(aa_enable),
        .align_pair_phase(1'b0),.pair_phase(1'b0),
        .s_axis_tdata(aa_input),.s_axis_tuser(aa_user),.s_axis_sample0(aa_time),
        .s_axis_tlast(1'b0),.s_axis_tvalid(aa_valid),.s_axis_tready(aa_input_ready),
        .m_axis_tdata(aa_output),.m_axis_tuser(aa_output_user),.m_axis_sample0(aa_output_time),
        .m_axis_tlast(aa_output_last),.m_axis_tvalid(aa_output_valid),.m_axis_tready(aa_output_ready),
        .aa_active(),.aa_primed(),.aa_coeff_version(),.output_beat_count(aa_outputs),.dropped_beat_count(aa_drops)
    );
endmodule

`default_nettype wire
