`default_nettype none
// Eight analytic complex DAC voltages, four samples/channel/80-MHz clock.
// Positive delay_q48 is SOURCE ADVANCE in 320-MHz samples, signed Q16.48.
// phase_u64 is RF-centre phase in unsigned Q0.64 turns (modulo one turn).
// Both rates are increments PER RAW SAMPLE, not per clock or per spectrum.
// model_load is synchronous: reference_sample0 MUST equal raw_sample0.
// The scheduler evaluates the segment at this load tick before issuing it.
// Updates do not reset the carrier or PRBS. Only reset/source_epoch changes do.
// Channel-major m_data: channel*128 + sample*32 + {Q[31:16],I[15:0]}.
// Fixed latency = 10 clock periods (40 raw ticks) from scheduling capture to
// output. m_sample0 is the capture tick, not an uncalibrated physical ADC time.
// No backpressure: DAC time never stalls; sink refusal is explicitly counted.
module science_dac_source #(
    parameter FIR_FILE = "rtl/science_source_fir.mem",
    parameter FRACTION_FILE = "rtl/science_source_fraction_wide.mem",
    parameter SINE_FILE = "rtl/science_source_sine_quarter.mem",
    parameter integer COMMON_WAIT = 4100,
    parameter integer RING_LOG2 = 14
) (
    input wire clk,
    input wire rst_n,
    input wire enable,
    input wire mode_wideband,
    input wire [1:0] iq_mode, // 0 analytic, 2 inverted Q advanced one sample, 3 retarded
    input wire [15:0] rms_adu,
    input wire [63:0] raw_sample0,
    input wire [63:0] source_epoch,
    input wire model_load,
    input wire [63:0] reference_sample0,
    input wire [63:0] valid_until_sample0,
    input wire [511:0] delay_q48_vec,
    input wire [511:0] delay_rate_q48_vec,
    input wire [511:0] phase_u64_vec,
    input wire [511:0] phase_rate_i64_vec,
    input wire sink_ready,
    output logic [1023:0] m_data,
    output logic [63:0] m_sample0,
    output logic [63:0] m_source_epoch,
    output logic m_valid,
    output logic m_history_short,
    output logic m_expired,
    output logic fault,
    output logic [255:0] saturation_count_vec,
    output logic [63:0] invalid_sample_count,
    output logic [63:0] sink_refusal_count
);
    localparam integer PIPE = 9;
    localparam signed [63:0] DELAY_LIMIT = 64'sh0fff000000000000;
    // Four subsamples share one interpolation bank read. This bound limits
    // the additional envelope-delay error to 3/16384 sample (0.00824 deg at
    // 40 MHz). Carrier and slow phase remain evaluated per individual sample.
    localparam signed [63:0] RATE_LIMIT = 64'sh0000000400000000;
    localparam [62:0] SEED_I = 63'h4a639d2e19b75c31;
    localparam [62:0] SEED_Q = 63'h719e05bda2463c57;

    logic [63:0] epoch_seen;
    wire new_epoch = source_epoch != epoch_seen;
    wire clear = !rst_n || new_epoch;
    wire noise_enable=enable && mode_wideband;
    logic [63:0] prior_raw;
    logic have_raw, model_present;
    logic [63:0] deadline;
    logic signed [63:0] delay_now [0:7], delay_rate [0:7];
    logic [63:0] phase_now [0:7];
    logic signed [63:0] phase_rate [0:7];
    wire bad_load = model_load && reference_sample0 != raw_sample0;
    wire expired_now = !model_present || raw_sample0+64'd3 >= deadline;
    logic signed [63:0] d_tick [0:7][0:3];
    logic [63:0] p_tick [0:7][0:3];
    logic [7:0] range_checks,range_registered;
    wire range_bad=|range_registered;
    integer c,s;
    always_comb begin
        range_checks = 8'd0;
        for (integer ch=0;ch<8;ch=ch+1) begin
            if ((model_load ? $signed(delay_rate_q48_vec[ch*64 +: 64]) : delay_rate[ch])>RATE_LIMIT ||
                (model_load ? $signed(delay_rate_q48_vec[ch*64 +: 64]) : delay_rate[ch])< -RATE_LIMIT)
                range_checks[ch]=1'b1;
            for (integer ss=0;ss<4;ss=ss+1) begin
                d_tick[ch][ss] = (model_load ? $signed(delay_q48_vec[ch*64 +: 64]) : delay_now[ch])
                    + (model_load ? $signed(delay_rate_q48_vec[ch*64 +: 64]) : delay_rate[ch])*ss;
                p_tick[ch][ss] = (model_load ? phase_u64_vec[ch*64 +: 64] : phase_now[ch])
                    + (model_load ? $signed(phase_rate_i64_vec[ch*64 +: 64]) : phase_rate[ch])*ss;
                if (d_tick[ch][ss] > DELAY_LIMIT || d_tick[ch][ss] < -DELAY_LIMIT)
                    range_checks[ch] = 1'b1;
            end
        end
    end
    // The first validity pipeline stage is qualified by these local checks on
    // the following clock, before any corresponding DAC sample can emerge.
    always_ff @(posedge clk) begin
        if(clear) range_registered<=0;
        else range_registered<=range_checks;
    end
    always_ff @(posedge clk) begin
        if (!rst_n || new_epoch) begin
            epoch_seen <= source_epoch;
            prior_raw <= raw_sample0;
            have_raw <= 1'b0;
            model_present <= 1'b0;
            deadline <= 0;
            fault <= 1'b0;
            for (c=0;c<8;c=c+1) begin
                delay_now[c]<=0; delay_rate[c]<=0;
                phase_now[c]<=0; phase_rate[c]<=0;
            end
        end else if (enable) begin
            prior_raw <= raw_sample0;
            have_raw <= 1'b1;
            if ((have_raw && raw_sample0 != prior_raw+4) || bad_load || range_bad)
                fault <= 1'b1;
            if (model_load && !bad_load) begin
                model_present <= 1'b1;
                deadline <= valid_until_sample0;
                for (c=0;c<8;c=c+1) begin
                    delay_rate[c] <= $signed(delay_rate_q48_vec[c*64 +: 64]);
                    phase_rate[c] <= $signed(phase_rate_i64_vec[c*64 +: 64]);
                    delay_now[c] <= $signed(delay_q48_vec[c*64 +: 64]) + ($signed(delay_rate_q48_vec[c*64 +: 64]) <<< 2);
                    phase_now[c] <= phase_u64_vec[c*64 +: 64] + (phase_rate_i64_vec[c*64 +: 64] << 2);
                end
            end else begin
                for (c=0;c<8;c=c+1) begin
                    delay_now[c] <= delay_now[c] + (delay_rate[c] <<< 2);
                    phase_now[c] <= phase_now[c] + (phase_rate[c] <<< 2);
                end
            end
        end
    end

    // Shared deterministic two-component PRBS63. The 256-tap symmetric FIR is
    // a sign-add tree: no 256-tap multiplier bank is duplicated eight times.
    logic [62:0] rng_i,rng_q, rng_i_next,rng_q_next;
    logic [3:0] fresh_i,fresh_q;
    logic [254:0] hist_i,hist_q;
    logic [8:0] noise_age;
    logic signed [31:0] fir_coeff [0:255];
    // Exact odd/quadrant symmetry reduces replicated dual-port sine ROM by 4x.
    logic signed [17:0] sine_coeff [0:4095];
    initial begin
        $readmemh(FIR_FILE,fir_coeff);
        $readmemh(SINE_FILE,sine_coeff);
    end
    always_comb begin
        rng_i_next=rng_i; rng_q_next=rng_q;
        fresh_i=0; fresh_q=0;
        for (integer n=0;n<4;n=n+1) begin
            fresh_i[n]=rng_i_next[62]; fresh_q[n]=rng_q_next[62];
            rng_i_next={rng_i_next[61:0],rng_i_next[62]^rng_i_next[61]};
            rng_q_next={rng_q_next[61:0],rng_q_next[62]^rng_q_next[61]};
        end
    end
    always_ff @(posedge clk) begin
        if (clear) begin
            rng_i<=SEED_I; rng_q<=SEED_Q;
            hist_i<=0; hist_q<=0; noise_age<=0;
        end else if (noise_enable) begin
            rng_i<=rng_i_next; rng_q<=rng_q_next;
            hist_i<={hist_i[250:0],fresh_i[0],fresh_i[1],fresh_i[2],fresh_i[3]};
            hist_q<={hist_q[250:0],fresh_q[0],fresh_q[1],fresh_q[2],fresh_q[3]};
            noise_age<=noise_age>=255 ? 9'd255 : noise_age+9'd4;
        end
    end
    function automatic signed [2:0] noise_sign(input integer sub,input integer tap, input [3:0] fresh, input [254:0] history, input [8:0] age);
        integer back;
        begin
            back=tap-sub-1;
            if (tap<=sub) noise_sign=fresh[sub-tap] ? 3'sd1 : -3'sd1;
            else if (back>=age) noise_sign=3'sd0;
            else noise_sign=history[back] ? 3'sd1 : -3'sd1;
        end
    endfunction
    wire signed [39:0] fir_tree [0:7][0:7][0:127];
    logic [7:0] fir_valid;
    // Only validity needs resetting. Eight valid pipeline stages overwrite all
    // arithmetic state before a ring write; resetting/enabling every data FF
    // would distribute epoch and mode control to tens of thousands of pins.
    always_ff @(posedge clk) begin
        if(clear) fir_valid<=0;
        else fir_valid<={fir_valid[6:0],noise_enable};
    end
    genvar g,k,l;
    generate for(g=0;g<8;g=g+1) begin: FILTER_COMPONENT
        for(k=0;k<128;k=k+1) begin: SIGN_PAIR
            logic signed [39:0] signed_pair;
            assign fir_tree[0][g][k]=signed_pair;
            wire signed [3:0] signs=$signed(noise_sign(g%4,k,(g<4?fresh_i:fresh_q),(g<4?hist_i:hist_q),noise_age))+$signed(noise_sign(g%4,255-k,(g<4?fresh_i:fresh_q),(g<4?hist_i:hist_q),noise_age));
            always_ff @(posedge clk) begin
                case(signs)
                    4'sd2: signed_pair<=$signed(fir_coeff[k])<<<1;
                    4'sd1: signed_pair<=$signed(fir_coeff[k]);
                    -4'sd1: signed_pair<=-$signed(fir_coeff[k]);
                    -4'sd2: signed_pair<=-($signed(fir_coeff[k])<<<1);
                    default: signed_pair<=0;
                endcase
            end
        end
        for(l=1;l<8;l=l+1) begin: SUM_LEVEL
            for(k=0;k<(128>>l);k=k+1) begin: NODE
                // Keep the same one-cycle, modulo-2^40 sum while using a DSP
                // ALU instead of another wide fabric carry chain.
                science_fir_add add(
                    .clk(clk),.a(fir_tree[l-1][g][2*k]),
                    .b(fir_tree[l-1][g][2*k+1]),.sum(fir_tree[l][g][k])
                );
            end
        end
    end endgenerate

    function automatic signed [31:0] round16(input signed [47:0] value);
        reg signed [48:0] magnitude;
        begin
            magnitude=value<0 ? -$signed({value[47],value}) : $signed({value[47],value});
            magnitude=(magnitude+49'sd32768)>>>16;
            round16=value<0 ? -magnitude : magnitude;
        end
    endfunction
    wire [31:0] shared_noise [0:3];
    generate for(g=0;g<4;g=g+1) begin: FILTER_OUT
        wire signed [31:0] ni=round16({{8{fir_tree[7][g][0][39]}},fir_tree[7][g][0]});
        wire signed [31:0] nq=round16({{8{fir_tree[7][g+4][0][39]}},fir_tree[7][g+4][0]});
        assign shared_noise[g]={nq[15:0],ni[15:0]};
    end endgenerate
    logic [RING_LOG2-1:0] write_pointer;
    logic [15:0] filled_samples;
    always_ff @(posedge clk) begin
        if(clear) begin write_pointer<=0;filled_samples<=0;end
        else if(fir_valid[7]) begin
            write_pointer<=write_pointer+4;
            if(filled_samples<16'd16380) filled_samples<=filled_samples+4;
        end
    end

    logic [PIPE-1:0] valid_pipe, short_pipe, expired_pipe;
    logic [63:0] sample_pipe [0:PIPE-1], epoch_pipe [0:PIPE-1];
    logic [15:0] amplitude_pipe [0:PIPE-1];
    logic [PIPE-1:0] wide_pipe;
    logic [7:0] lane_short;
    wire model_ok_now=(model_present || model_load) && !bad_load && !fault &&
        raw_sample0+3 < (model_load ? valid_until_sample0 : deadline);
    integer p;
    always_ff @(posedge clk) begin
        if(clear) begin
            valid_pipe<=0;short_pipe<=0;expired_pipe<=0;wide_pipe<=0;
            for(p=0;p<PIPE;p=p+1) begin sample_pipe[p]<=0;epoch_pipe[p]<=0;amplitude_pipe[p]<=0;end
        end else begin
            valid_pipe<={valid_pipe[PIPE-2:0],enable && model_ok_now};
            valid_pipe[1]<=valid_pipe[0] && !range_bad;
            short_pipe<={short_pipe[PIPE-2:0],enable && mode_wideband && (|lane_short)};
            expired_pipe<={expired_pipe[PIPE-2:0],enable && !model_ok_now};
            expired_pipe[1]<=expired_pipe[0] || (valid_pipe[0] && range_bad);
            wide_pipe<={wide_pipe[PIPE-2:0],mode_wideband};
            sample_pipe[0]<=raw_sample0;epoch_pipe[0]<=source_epoch;amplitude_pipe[0]<=rms_adu;
            for(p=1;p<PIPE;p=p+1) begin
                sample_pipe[p]<=sample_pipe[p-1];epoch_pipe[p]<=epoch_pipe[p-1];amplitude_pipe[p]<=amplitude_pipe[p-1];
            end
        end
    end

    logic signed [66:0] scaled_real [0:7][0:3], scaled_imag [0:7][0:3];
    logic [1023:0] analytic_data, previous_data;
    logic [63:0] analytic_sample0,analytic_epoch,previous_sample0,previous_epoch;
    logic analytic_valid,analytic_short,analytic_expired;
    logic previous_valid,previous_short,previous_expired;
    logic preceding_valid,preceding_short,preceding_expired;
    logic [63:0] preceding_epoch;
    logic [63:0] analytic_clip_bits,previous_clip_bits;
    logic [7:0] preceding_q_clipped;
    logic signed [15:0] preceding_q [0:7];
    logic [1:0] mode_pipe [0:9];
    integer mp;
    always_ff @(posedge clk) begin
        mode_pipe[0]<=iq_mode;
        for(mp=1;mp<10;mp=mp+1) mode_pipe[mp]<=mode_pipe[mp-1];
    end
    // One word contains all sixteen original Q16 coefficients. Two independent
    // synchronous reads let each adjacent pair share the same physical ROM.
    // This replaces 128 variable-index 64K ROM reads, which mapped to LUTs.
    wire [287:0] fraction_codes [0:7];
    generate for(g=0;g<4;g=g+1) begin: FRACTION_PAIR
        science_source_fraction_rom #(.FILE(FRACTION_FILE)) coefficients_rom (
            .clk(clk), .phase_a(d_tick[2*g][0][47:36]),
            .phase_b(d_tick[2*g+1][0][47:36]),
            .coefficients_a(fraction_codes[2*g]),
            .coefficients_b(fraction_codes[2*g+1])
        );
    end endgenerate
    generate for(g=0;g<8;g=g+1) begin: INPUT_LANE
        // Four true dual-port banks: one write and one read per bank per cycle.
        // Each lane has independent coarse advance; no arbitrary multiport RAM.
        logic [31:0] read_bank [0:3];
        logic [1:0] start_bank;
        wire signed [15:0] coarse=$signed(d_tick[g][0][63:48]);
        wire [RING_LOG2-1:0] base=write_pointer-COMMON_WAIT+coarse;
        logic signed [15:0] previous_coarse;
        logic [2:0] settle;
        wire boundary_in_beat=(d_tick[g][0][63:48]!=d_tick[g][3][63:48]);
        assign lane_short[g]=filled_samples<(COMMON_WAIT+4095+256+16) || settle!=0 ||
            coarse!=previous_coarse || boundary_in_beat;
        always_ff @(posedge clk) begin
            if(clear) begin start_bank<=0;previous_coarse<=0;settle<=4;end
            else begin
                start_bank<=base[1:0];previous_coarse<=coarse;
                if(coarse!=previous_coarse || boundary_in_beat) settle<=4;
                else if(settle!=0) settle<=settle-1'b1;
            end
        end
        for(k=0;k<4;k=k+1) begin: BANK
            wire [1:0] displacement=k-base[1:0];
            wire [RING_LOG2-1:0] address=base+displacement;
            science_source_ring_bank #(.ADDR_W(RING_LOG2-2)) storage (
                .clk(clk), .write_enable(fir_valid[7]),
                .write_address(write_pointer[RING_LOG2-1:2]),
                .write_data(shared_noise[k]),
                .read_address(address[RING_LOG2-1:2]), .read_data(read_bank[k])
            );
        end
        wire [31:0] read_sample [0:3];
        for(k=0;k<4;k=k+1) begin: READ_REORDER
            wire [1:0] bank_index=start_bank+k;
            assign read_sample[k]=read_bank[bank_index];
        end
        logic signed [15:0] history_i [0:14],history_q [0:14];
        wire signed [17:0] coefficients [0:15];
        for(l=0;l<16;l=l+1) begin: SHARED_COEFFICIENT
            assign coefficients[l]=fraction_codes[g][l*18 +: 18];
        end
        integer h;
        always_ff @(posedge clk) begin
            // filled_samples/settle withhold validity until all 16 samples are
            // from the current history, so these data registers need no reset.
            for(h=14;h>=4;h=h-1) begin history_i[h]<=history_i[h-4];history_q[h]<=history_q[h-4];end
            for(h=0;h<4;h=h+1) begin history_i[h]<=read_sample[3-h][15:0];history_q[h]<=read_sample[3-h][31:16];end
        end
        for(k=0;k<4;k=k+1) begin: SUBSAMPLE
            logic [63:0] phase_pipe [0:5];
            logic [63:0] slow_phase0;
            integer z;
            always_ff @(posedge clk) begin
                phase_pipe[0]<=((raw_sample0+k)<<60)+(d_tick[g][k]<<12);
                slow_phase0<=p_tick[g][k];
                phase_pipe[1]<=phase_pipe[0]+slow_phase0;
                for(z=2;z<6;z=z+1) phase_pipe[z]<=phase_pipe[z-1];
            end
            logic signed [47:0] sum_i [0:4][0:15],sum_q [0:4][0:15];
            for(l=0;l<16;l=l+1) begin: INTERPOLATE
                wire signed [15:0] xi,xq;
                if(l<=k) begin
                    assign xi=read_sample[k-l][15:0];assign xq=read_sample[k-l][31:16];
                end else begin
                    assign xi=history_i[l-k-1];assign xq=history_q[l-k-1];
                end
                wire signed [17:0] coefficient=coefficients[l];
                always_ff @(posedge clk) begin
                    sum_i[0][l]<=xi*coefficient;sum_q[0][l]<=xq*coefficient;
                end
            end
            for(l=1;l<5;l=l+1) begin: INTERPOLATE_TREE
                for(genvar j=0;j<(16>>l);j=j+1) begin: NODE
                    always_ff @(posedge clk) begin
                        sum_i[l][j]<=sum_i[l-1][2*j]+sum_i[l-1][2*j+1];
                        sum_q[l][j]<=sum_q[l-1][2*j]+sum_q[l-1][2*j+1];
                    end
                end
            end
            // Synchronous ROM reads occupy the final phase pipeline register,
            // permitting block-RAM inference without adding stream latency.
            wire [63:0] rounded_phase=phase_pipe[4]+64'h0002000000000000;
            wire [13:0] sine_index=rounded_phase[63:50];
            wire [13:0] cosine_index=sine_index+14'd4096;
            wire [12:0] sine_fold=sine_index[12] ? 13'd4096-{1'b0,sine_index[11:0]} : {1'b0,sine_index[11:0]};
            wire [12:0] cosine_fold=cosine_index[12] ? 13'd4096-{1'b0,cosine_index[11:0]} : {1'b0,cosine_index[11:0]};
            logic signed [17:0] sine_magnitude,cosine_magnitude;
            logic sine_negative,cosine_negative,sine_peak,cosine_peak;
            wire signed [17:0] sine_unsigned=sine_peak ? 18'sd65536 : sine_magnitude;
            wire signed [17:0] cosine_unsigned=cosine_peak ? 18'sd65536 : cosine_magnitude;
            wire signed [17:0] sn=sine_negative ? -sine_unsigned : sine_unsigned;
            wire signed [17:0] cs=cosine_negative ? -cosine_unsigned : cosine_unsigned;
            always_ff @(posedge clk) begin
                sine_magnitude<=sine_coeff[sine_fold[11:0]];
                cosine_magnitude<=sine_coeff[cosine_fold[11:0]];
                sine_negative<=sine_index[13];cosine_negative<=cosine_index[13];
                sine_peak<=sine_fold[12];cosine_peak<=cosine_fold[12];
            end
            wire signed [31:0] signal_i=wide_pipe[5] ? round16(sum_i[4][0]) : 32'sd512;
            wire signed [31:0] signal_q=wide_pipe[5] ? round16(sum_q[4][0]) : 32'sd0;
            logic signed [49:0] ic,qs,isn,qc;
            wire signed [50:0] real_sum=$signed({ic[49],ic})-$signed({qs[49],qs});
            wire signed [50:0] imag_sum=$signed({isn[49],isn})+$signed({qc[49],qc});
            always_ff @(posedge clk) begin
                ic<=signal_i*cs;qs<=signal_q*sn;isn<=signal_i*sn;qc<=signal_q*cs;
                scaled_real[g][k]<=real_sum*$signed({1'b0,amplitude_pipe[6]});
                scaled_imag[g][k]<=imag_sum*$signed({1'b0,amplitude_pipe[6]});
            end
        end
    end endgenerate
    function automatic signed [42:0] round25(input signed [66:0] value);
        reg signed [67:0] magnitude;
        begin
            magnitude=value<0 ? -$signed({value[66],value}) : $signed({value[66],value});
            magnitude=(magnitude+68'sd16777216)>>>25;
            round25=value<0 ? -magnitude : magnitude;
        end
    endfunction
    function automatic [15:0] clamp16(input signed [42:0] value);
        begin
            if(value>32767) clamp16=16'h7fff;
            else if(value< -32768) clamp16=16'h8000;
            else clamp16=value[15:0];
        end
    endfunction
    integer a,b;
    reg signed [42:0] re,im;
    always_ff @(posedge clk) begin
        if(clear) begin
            analytic_data<=0;analytic_sample0<=0;analytic_epoch<=0;analytic_valid<=0;
            analytic_short<=0;analytic_expired<=0;
            analytic_clip_bits<=0;
        end else begin
            analytic_sample0<=sample_pipe[7];analytic_epoch<=epoch_pipe[7];
            analytic_valid<=valid_pipe[7]&&!short_pipe[7];
            analytic_short<=short_pipe[7];analytic_expired<=expired_pipe[7];
            for(a=0;a<8;a=a+1) begin
                for(b=0;b<4;b=b+1) begin
                    re=round25(scaled_real[a][b]);im=round25(scaled_imag[a][b]);
                    if(valid_pipe[7]&&!short_pipe[7]) begin
                        analytic_data[a*128+b*32 +: 32]<={clamp16(im),clamp16(re)};
                        analytic_clip_bits[a*8+b*2]<=(re>32767||re< -32768);
                        analytic_clip_bits[a*8+b*2+1]<=(im>32767||im< -32768);
                    end else begin
                        analytic_data[a*128+b*32 +: 32]<=0;
                        analytic_clip_bits[a*8+b*2+:2]<=0;
                    end
                end
            end
        end
    end
    // The accepted RFDC mode-2 contract is a true Q advance, including the
    // broadband envelope, not just an extra phase on the 20-MHz carrier.
    // One full beat of lookahead permits Q[n+1] at the beat boundary.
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
                    if(out_good) begin
                        m_data[oa*128+ob*32 +: 16]<=previous_data[oa*128+ob*32 +: 16];
                        m_data[oa*128+ob*32+16 +: 16]<=out_q>32767 ? 16'h7fff : out_q[15:0];
                        if(out_q>32767) oc=oc+1;
                        if(previous_clip_bits[oa*8+ob*2]) oc=oc+1;
                        if(out_q_clipped) oc=oc+1;
                    end else m_data[oa*128+ob*32 +: 32]<=0;
                end
                if(out_good) saturation_count_vec[oa*32 +: 32]<=saturation_count_vec[oa*32 +: 32]+oc;
            end
        end
    end
endmodule

// One memory and one synchronous process per physical bank. A two-dimensional
// array written from separate generated processes is expanded to flip-flops by
// Vivado 2022.2 even when ram_style="ultra" is applied to that array.
// No reset is applied to storage; the producer's history validity masks startup.
module science_source_ring_bank #(
    parameter integer ADDR_W = 12
) (
    input wire clk,
    input wire write_enable,
    input wire [ADDR_W-1:0] write_address,
    input wire [31:0] write_data,
    input wire [ADDR_W-1:0] read_address,
    output logic [31:0] read_data
);
    (* ram_style="ultra" *) logic [31:0] memory [0:(1<<ADDR_W)-1];
    always_ff @(posedge clk) begin
        if(write_enable) memory[write_address]<=write_data;
        read_data<=memory[read_address];
    end
endmodule

module science_source_fraction_rom #(
    parameter FILE = "rtl/science_source_fraction_wide.mem"
) (
    input wire clk,
    input wire [11:0] phase_a,
    input wire [11:0] phase_b,
    output logic [287:0] coefficients_a,
    output logic [287:0] coefficients_b
);
    (* rom_style="block" *) logic [287:0] coefficients [0:4095];
    initial $readmemh(FILE,coefficients);
    always_ff @(posedge clk) begin
        coefficients_a<=coefficients[phase_a];
        coefficients_b<=coefficients[phase_b];
    end
endmodule

// OOC witness also includes one complete production anti-alias input lane.
module science_source_memory_probe (
    input wire clk,
    input wire write_enable,
    input wire [11:0] write_address,
    input wire [31:0] write_data,
    input wire [11:0] read_address,
    output wire [31:0] read_data,
    input wire [11:0] phase_a,
    input wire [11:0] phase_b,
    output wire [287:0] coefficients_a,
    output wire [287:0] coefficients_b,
    input wire signed [39:0] fir_a,fir_b,
    output wire signed [39:0] fir_sum,
    input wire aa_rst_n,aa_clear,aa_enable,aa_valid,aa_output_ready,
    input wire [127:0] aa_input,
    input wire [63:0] aa_time,
    output wire aa_input_ready,aa_output_valid,aa_output_last,
    output wire [127:0] aa_output,
    output wire [63:0] aa_output_time,
    output wire [31:0] aa_output_user,aa_outputs,aa_drops
);
    science_source_ring_bank ring_bank (.*);
    science_source_fraction_rom fraction_rom (.*);
    science_fir_add fir_add(.clk(clk),.a(fir_a),.b(fir_b),.sum(fir_sum));
    science_decim2_halfband_aa #(.NINPUT(1)) aa (
        .clk(clk),.rst_n(aa_rst_n),.clear(aa_clear),.enable(aa_enable),
        .s_axis_tdata(aa_input),.s_axis_tuser(write_data),.s_axis_sample0(aa_time),
        .s_axis_tlast(write_enable),.s_axis_tvalid(aa_valid),.s_axis_tready(aa_input_ready),
        .m_axis_tdata(aa_output),.m_axis_tuser(aa_output_user),.m_axis_sample0(aa_output_time),
        .m_axis_tlast(aa_output_last),.m_axis_tvalid(aa_output_valid),.m_axis_tready(aa_output_ready),
        .aa_active(),.aa_primed(),.aa_coeff_version(),.output_beat_count(aa_outputs),.dropped_beat_count(aa_drops)
    );
endmodule

module science_fir_add (
    input wire clk,
    input wire signed [39:0] a,b,
    output wire signed [39:0] sum
);
    (* use_dsp="yes" *) logic signed [39:0] sum_dsp;
    always_ff @(posedge clk) sum_dsp<=a+b;
    assign sum=sum_dsp;
endmodule
`default_nettype wire
