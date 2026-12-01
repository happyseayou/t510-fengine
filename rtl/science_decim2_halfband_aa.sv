`default_nettype none

module science_decim2_halfband_aa #(
    parameter integer NINPUT = 8,
    parameter integer SUBSAMPLES_PER_BEAT = 4,
    parameter integer SAMPLE_W = 32,
    parameter integer USER_W = 32,
    parameter integer SAMPLE0_W = 64
) (
    input  wire                                           clk,
    input  wire                                           rst_n,
    input  wire                                           clear,
    input  wire                                           enable,
    input  wire                                           align_pair_phase,
    input  wire                                           pair_phase,
    input  wire [NINPUT*SUBSAMPLES_PER_BEAT*SAMPLE_W-1:0] s_axis_tdata,
    input  wire [USER_W-1:0]                              s_axis_tuser,
    input  wire [SAMPLE0_W-1:0]                           s_axis_sample0,
    input  wire                                           s_axis_tvalid,
    input  wire                                           s_axis_tlast,
    output wire                                           s_axis_tready,
    output wire [NINPUT*SUBSAMPLES_PER_BEAT*SAMPLE_W-1:0] m_axis_tdata,
    output wire [USER_W-1:0]                              m_axis_tuser,
    output wire [SAMPLE0_W-1:0]                           m_axis_sample0,
    output wire                                           m_axis_tvalid,
    output wire                                           m_axis_tlast,
    input  wire                                           m_axis_tready,
    output wire                                           aa_active,
    output wire                                           aa_primed,
    output wire [31:0]                                    aa_coeff_version,
    output logic [31:0]                                   output_beat_count,
    output logic [31:0]                                   dropped_beat_count
);

    localparam integer SUB_W = NINPUT * SAMPLE_W;
    localparam integer DATA_W = NINPUT * SUBSAMPLES_PER_BEAT * SAMPLE_W;
    localparam integer TAPS = 55;
    localparam integer GROUP_DELAY = 27;
    localparam integer TERMS = 15;
    localparam integer HIST_DEPTH = 58;
    // Prime to the next narrow-path beat residue after all 55 taps are real.
    // This preserves the established sample0 % 8 == 4 release contract.
    localparam integer PRIME_SAMPLES = 61;
    localparam integer COEFF_FRAC = 17;
    localparam integer PROD_W = 33;
    // Exact fixed-coefficient bound: 32768 * (65536 + 2*74948)
    // = 7059275776 < 2^33. Every tree subset fits signed 34 bits.
    localparam integer ACC_W = 34;
    localparam integer PIPE_STAGES = 6; // three product clocks + four sum levels
    localparam signed [17:0] CENTER_COEFF = 18'sd65536;
    localparam [31:0] COEFF_VERSION = 32'hAA16_0055;

    logic [SUB_W-1:0] history [0:HIST_DEPTH-1];
    logic [7:0] valid_samples;

    // Two filtered samples are produced from every accepted four-sample
    // input beat.  Each component has one center product and fourteen
    // symmetric-pair products.
    wire signed [PROD_W-1:0] product_pipe [0:1][0:NINPUT-1][0:1][0:TERMS-1];
    // Keep the exact 34-bit tree and its four CE stages, but put the adders
    // in spare DSP ALUs. Fabric carry chains were the placed CLB hot spot.
    (* use_dsp="yes" *) logic signed [ACC_W-1:0] sum_l1 [0:1][0:NINPUT-1][0:1][0:7];
    (* use_dsp="yes" *) logic signed [ACC_W-1:0] sum_l2 [0:1][0:NINPUT-1][0:1][0:3];
    (* use_dsp="yes" *) logic signed [ACC_W-1:0] sum_l3 [0:1][0:NINPUT-1][0:1][0:1];
    (* use_dsp="yes" *) logic signed [ACC_W-1:0] sum_l4 [0:1][0:NINPUT-1][0:1];

    logic [PIPE_STAGES:0] pipe_valid;
    logic [USER_W-1:0] pipe_tuser [0:PIPE_STAGES];
    logic [SAMPLE0_W-1:0] pipe_sample0 [0:PIPE_STAGES];
    logic pipe_tlast [0:PIPE_STAGES];

    logic [SUB_W-1:0] half_sub0;
    logic [SUB_W-1:0] half_sub1;
    logic [USER_W-1:0] half_tuser;
    logic [SAMPLE0_W-1:0] half_sample0;
    logic half_tlast;
    logic half_valid;

    logic [DATA_W-1:0] pending_tdata;
    logic [USER_W-1:0] pending_tuser;
    logic [SAMPLE0_W-1:0] pending_sample0;
    logic pending_tlast;
    logic pending_valid;

    wire pipeline_ce = !pending_valid || m_axis_tready;
    wire input_fire = enable && s_axis_tvalid && s_axis_tready;
    wire [7:0] valid_samples_next =
        (valid_samples >= PRIME_SAMPLES[7:0]) ?
            valid_samples :
            (valid_samples + 8'd4);
    wire filtered_input_valid =
        input_fire && (valid_samples_next >= PRIME_SAMPLES[7:0]);

    assign s_axis_tready = enable && pipeline_ce;
    assign m_axis_tdata = pending_tdata;
    assign m_axis_tuser = pending_tuser;
    assign m_axis_sample0 = pending_sample0;
    assign m_axis_tlast = pending_tlast;
    assign m_axis_tvalid = pending_valid;
    assign aa_active = enable;
    assign aa_primed = enable && (valid_samples >= PRIME_SAMPLES[7:0]);
    assign aa_coeff_version = COEFF_VERSION;

    function automatic [SUB_W-1:0] sub_sample(
        input logic [DATA_W-1:0] data,
        input integer idx
    );
        begin
            sub_sample = data[idx*SUB_W +: SUB_W];
        end
    endfunction

    function automatic signed [17:0] coeff_for_odd_offset(
        input integer offset_abs
    );
        begin
            case (offset_abs)
                1:  coeff_for_odd_offset =  18'sd41510;
                3:  coeff_for_odd_offset = -18'sd13284;
                5:  coeff_for_odd_offset =  18'sd7343;
                7:  coeff_for_odd_offset = -18'sd4631;
                9:  coeff_for_odd_offset =  18'sd3043;
                11: coeff_for_odd_offset = -18'sd2006;
                13: coeff_for_odd_offset =  18'sd1301;
                15: coeff_for_odd_offset = -18'sd817;
                17: coeff_for_odd_offset =  18'sd490;
                19: coeff_for_odd_offset = -18'sd277;
                21: coeff_for_odd_offset =  18'sd144;
                23: coeff_for_odd_offset = -18'sd67;
                25: coeff_for_odd_offset =  18'sd27;
                27: coeff_for_odd_offset = -18'sd8;
                default: coeff_for_odd_offset = 18'sd0;
            endcase
        end
    endfunction

    function automatic signed [15:0] round_sat_q17(
        input signed [ACC_W-1:0] acc
    );
        logic signed [ACC_W:0] extended;
        logic signed [ACC_W:0] scaled;
        begin
            extended = {acc[ACC_W-1], acc};
            if (extended < 0) begin
                scaled = -(((-extended) + 35'sd65536) >>> COEFF_FRAC);
            end else begin
                scaled = (extended + 35'sd65536) >>> COEFF_FRAC;
            end
            if (scaled > 35'sd32767) begin
                round_sat_q17 = 16'sd32767;
            end else if (scaled < -35'sd32768) begin
                round_sat_q17 = -16'sd32768;
            end else begin
                round_sat_q17 = scaled[15:0];
            end
        end
    endfunction

    function automatic [SUB_W-1:0] filtered_subsample(input integer pos);
        integer lane;
        logic signed [15:0] i_out;
        logic signed [15:0] q_out;
        logic [SUB_W-1:0] result;
        begin
            result = {SUB_W{1'b0}};
            for (lane = 0; lane < NINPUT; lane = lane + 1) begin
                i_out = round_sat_q17(sum_l4[pos][lane][0]);
                q_out = round_sat_q17(sum_l4[pos][lane][1]);
                result[lane*SAMPLE_W +: SAMPLE_W] = {q_out, i_out};
            end
            filtered_subsample = result;
        end
    endfunction

    genvar product_pos,product_lane,product_comp,product_term;
    generate
        for(product_pos=0;product_pos<2;product_pos=product_pos+1) begin : g_product_pos
            for(product_lane=0;product_lane<NINPUT;product_lane=product_lane+1) begin : g_product_lane
                for(product_comp=0;product_comp<2;product_comp=product_comp+1) begin : g_product_comp
                    for(product_term=0;product_term<TERMS;product_term=product_term+1) begin : g_product_term
                        localparam integer CENTER=GROUP_DELAY+3-2*product_pos;
                        localparam integer OFFSET=2*product_term-1;
                        localparam integer LEFT_INDEX=product_term==0 ? CENTER : CENTER-OFFSET;
                        localparam signed [17:0] COEFF=product_term==0 ? CENTER_COEFF : coeff_for_odd_offset(OFFSET);
                        wire signed [15:0] left,right;
                        wire [SUB_W-1:0] left_sub,right_sub;
                        if(LEFT_INDEX<4) begin : current_left
                            assign left_sub=s_axis_tdata[(3-LEFT_INDEX)*SUB_W+:SUB_W];
                        end else begin : historical_left
                            assign left_sub=history[LEFT_INDEX-4];
                        end
                        assign left=left_sub[product_lane*SAMPLE_W+product_comp*16+:16];
                        if(product_term==0) begin : center
                            assign right=16'sd0;
                        end else begin : symmetric
                            assign right_sub=history[CENTER+OFFSET-4];
                            assign right=right_sub[product_lane*SAMPLE_W+product_comp*16+:16];
                        end
                        science_aa_pair_product #(.COEFF(COEFF)) u_product(
                            .clk(clk),.ce(pipeline_ce),.a(left),.b(right),
                            .product(product_pipe[product_pos][product_lane][product_comp][product_term]));
                    end
                end
            end
        end
    endgenerate

    // Data has no reset semantics. Priming requires 61 accepted samples,
    // beyond the entire 55-tap window; valid state flushes every pipeline.
    always_ff @(posedge clk) if(input_fire) begin
        history[0]<=sub_sample(s_axis_tdata,3);history[1]<=sub_sample(s_axis_tdata,2);
        history[2]<=sub_sample(s_axis_tdata,1);history[3]<=sub_sample(s_axis_tdata,0);
        for(integer tap=4;tap<HIST_DEPTH;tap=tap+1) history[tap]<=history[tap-4];
    end
    always_ff @(posedge clk) begin : payload_pipeline
        integer pos,lane,comp,group;
        if(pipeline_ce) begin
            for (pos = 0; pos < 2; pos = pos + 1) begin
                for (lane = 0; lane < NINPUT; lane = lane + 1) begin
                    for (comp = 0; comp < 2; comp = comp + 1) begin
                        for (group = 0; group < 8; group = group + 1) begin
                            if ((2 * group + 1) < TERMS) begin
                                sum_l1[pos][lane][comp][group] <=
                                    $signed(product_pipe[pos][lane][comp][2*group]) +
                                    $signed(product_pipe[pos][lane][comp][2*group+1]);
                            end else begin
                                sum_l1[pos][lane][comp][group] <=
                                    $signed(product_pipe[pos][lane][comp][2*group]);
                            end
                        end
                        for (group = 0; group < 4; group = group + 1) begin
                            sum_l2[pos][lane][comp][group] <=
                                $signed(sum_l1[pos][lane][comp][2*group]) +
                                $signed(sum_l1[pos][lane][comp][2*group+1]);
                        end
                        for (group = 0; group < 2; group = group + 1) begin
                            sum_l3[pos][lane][comp][group] <=
                                $signed(sum_l2[pos][lane][comp][2*group]) +
                                $signed(sum_l2[pos][lane][comp][2*group+1]);
                        end
                        sum_l4[pos][lane][comp] <=
                            $signed(sum_l3[pos][lane][comp][0]) +
                            $signed(sum_l3[pos][lane][comp][1]);
                    end
                end
            end

            if(pipe_valid[PIPE_STAGES]) begin
                if(!half_valid) begin
                    half_sub0<=filtered_subsample(0);half_sub1<=filtered_subsample(1);
                end else begin
                    pending_tdata<={filtered_subsample(1),filtered_subsample(0),half_sub1,half_sub0};
                end
            end
        end
    end

    always_ff @(posedge clk or negedge rst_n) begin
        integer stage;
        if (!rst_n) begin
            valid_samples <= 8'd0;
            pipe_valid <= {(PIPE_STAGES+1){1'b0}};
            for (stage = 0; stage <= PIPE_STAGES; stage = stage + 1) begin
                pipe_tuser[stage] <= {USER_W{1'b0}};
                pipe_sample0[stage] <= {SAMPLE0_W{1'b0}};
                pipe_tlast[stage] <= 1'b0;
            end

            half_tuser <= {USER_W{1'b0}};
            half_sample0 <= {SAMPLE0_W{1'b0}};
            half_tlast <= 1'b0;
            half_valid <= 1'b0;

            pending_tuser <= {USER_W{1'b0}};
            pending_sample0 <= {SAMPLE0_W{1'b0}};
            pending_tlast <= 1'b0;
            pending_valid <= 1'b0;
            output_beat_count <= 32'd0;
            dropped_beat_count <= 32'd0;
        end else if (clear || !enable) begin
            valid_samples <= 8'd0;
            pipe_valid <= {(PIPE_STAGES+1){1'b0}};
            half_valid <= 1'b0;
            pending_valid <= 1'b0;
            output_beat_count <= 32'd0;
            dropped_beat_count <= 32'd0;
        end else begin
            if (s_axis_tvalid && !s_axis_tready) begin
                dropped_beat_count <= dropped_beat_count + 32'd1;
            end

            if (pipeline_ce) begin
                if (pending_valid && m_axis_tready) begin
                    pending_valid <= 1'b0;
                end

                pipe_valid[0] <= filtered_input_valid;
                pipe_tuser[0] <= s_axis_tuser;
                // sample0 denotes the signal sample represented by the FIR
                // output.  GROUP_DELAY is filter delay, not extra RTL latency.
                pipe_sample0[0] <= s_axis_sample0;
                pipe_tlast[0] <= s_axis_tlast;
                for (stage = 1; stage <= PIPE_STAGES; stage = stage + 1) begin
                    pipe_valid[stage] <= pipe_valid[stage-1];
                    pipe_tuser[stage] <= pipe_tuser[stage-1];
                    pipe_sample0[stage] <= pipe_sample0[stage-1];
                    pipe_tlast[stage] <= pipe_tlast[stage-1];
                end

                if (input_fire) valid_samples <= valid_samples_next;

                if (pipe_valid[PIPE_STAGES]) begin
                    if (!half_valid) begin
                        // Each raw beat supplies two filtered samples.
                        // Begin the first pair on the model's beat parity.
                        if (!align_pair_phase || pipe_sample0[PIPE_STAGES][2] == pair_phase) begin
                            half_tuser <= pipe_tuser[PIPE_STAGES];
                            half_sample0 <= pipe_sample0[PIPE_STAGES];
                            half_tlast <= pipe_tlast[PIPE_STAGES];
                            half_valid <= 1'b1;
                        end
                    end else begin
                        pending_tuser <= half_tuser;
                        pending_sample0 <= half_sample0;
                        pending_tlast <=
                            half_tlast || pipe_tlast[PIPE_STAGES];
                        pending_valid <= 1'b1;
                        output_beat_count <= output_beat_count + 32'd1;
                        half_valid <= 1'b0;
                    end
                end
            end
        end
    end

endmodule

// Three clock-enabled stages: pre-adder AD, multiplier M and output P.
// The 13 nontrivial coefficients use the pre-adder of the same multiplier
// DSP. Center/shift-only terms use fabric with exactly the same CE latency.
module science_aa_pair_product #(
    parameter signed [17:0] COEFF=18'sd41510
) (
    input wire clk,ce,
    input wire signed [15:0] a,b,
    output wire signed [32:0] product
);
    generate if(COEFF==18'sd65536 || COEFF==-18'sd8) begin : cheap
        wire signed [16:0] pair=$signed({a[15],a})+$signed({b[15],b});
        (* use_dsp="no" *) logic signed [32:0] stages[0:2];
        always_ff @(posedge clk) if(ce) begin
            stages[0]<=pair*COEFF;stages[1]<=stages[0];stages[2]<=stages[1];
        end
        assign product=stages[2];
    end else begin : multiply
`ifdef T510_SIM_AA_MODEL
        wire signed [16:0] pair=$signed({a[15],a})+$signed({b[15],b});
        logic signed [32:0] stages[0:2];
        always_ff @(posedge clk) if(ce) begin
            stages[0]<=pair*COEFF;stages[1]<=stages[0];stages[2]<=stages[1];
        end
        assign product=stages[2];
`else
        wire [47:0] p;
        DSP48E2 #(
            .ACASCREG(0),.AREG(0),.ADREG(1),.DREG(0),
            .BCASCREG(0),.BREG(0),.MREG(1),.PREG(1),
            .ALUMODEREG(0),.CARRYINREG(0),.CARRYINSELREG(0),.CREG(0),
            .INMODEREG(0),.OPMODEREG(0),.AMULTSEL("AD"),.PREADDINSEL("A"),
            .USE_MULT("MULTIPLY"),.USE_SIMD("ONE48")
        ) u_dsp (
            .CLK(clk),.A({{14{a[15]}},a}),.D({{11{b[15]}},b}),.B(COEFF),
            .C(48'd0),.ACIN(30'd0),.BCIN(18'd0),.PCIN(48'd0),
            .ALUMODE(4'b0000),.INMODE(5'b00100),.OPMODE(9'b000000101),
            .CARRYINSEL(3'd0),.CARRYIN(1'b0),.CARRYCASCIN(1'b0),.MULTSIGNIN(1'b0),
            .CEA1(ce),.CEA2(ce),.CEAD(ce),.CEB1(ce),.CEB2(ce),.CEC(ce),.CED(ce),
            .CEM(ce),.CEP(ce),.CEALUMODE(1'b0),.CECARRYIN(1'b0),.CECTRL(1'b0),.CEINMODE(1'b0),
            .RSTA(1'b0),.RSTB(1'b0),.RSTC(1'b0),.RSTD(1'b0),.RSTM(1'b0),.RSTP(1'b0),
            .RSTALLCARRYIN(1'b0),.RSTALUMODE(1'b0),.RSTCTRL(1'b0),.RSTINMODE(1'b0),
            .P(p),.ACOUT(),.BCOUT(),.PCOUT(),.CARRYCASCOUT(),.CARRYOUT(),
            .MULTSIGNOUT(),.OVERFLOW(),.UNDERFLOW(),.PATTERNBDETECT(),.PATTERNDETECT(),.XOROUT()
        );
        assign product=p[32:0];
`endif
    end endgenerate
endmodule

`default_nettype wire
