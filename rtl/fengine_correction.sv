`default_nettype none

// Fixed-correction register aperture. Bundled configuration is held until the
// first valid new spectrum acknowledges it; coefficient writes use the inactive
// bank only. The reflected CRC is zlib.crc32 over little-endian 32-bit words.
module feng_correction_registers (
    input wire clk, rst_n,
    input wire wr_en, input wire [7:0] wr_addr, input wire [31:0] wr_data,
    input wire [3:0] wr_strb,
    input wire [7:0] rd_addr, output logic [31:0] rd_data,
    output logic request,
    output logic [255:0] delay_bank,
    output logic [63:0] model_id, model_tag,
    output logic [31:0] config_crc,
    output logic coeff_write, output logic coeff_bank,
    output logic [15:0] coeff_index, output logic [17:0] coeff_data,
    input wire ack, input wire [63:0] effective_sample0,
    input wire [255:0] clip_counts,
    output logic snapshot_request, input wire snapshot_ack
);
    (* ASYNC_REG = "TRUE" *) logic [1:0] ack_sync;
    (* ASYNC_REG = "TRUE" *) logic [1:0] snapshot_sync;
    logic loading, fault;
    logic [31:0] index_reg, loaded, crc, expected_crc, shadow_crc, errors;
    logic [63:0] shadow_tag, expected_id;
    logic [255:0] shadow_delay, shadow_phase, active_phase;
    logic [63:0] effective_meta, effective_sync;
    logic [255:0] clips_meta, clips_sync;
    wire busy = ack_sync[1] != request;
    function automatic [31:0] crc_word(input [31:0] previous, input [31:0] word);
        reg [31:0] value;
        integer bit_index;
        begin
            value = previous ^ word;
            for (bit_index=0;bit_index<32;bit_index=bit_index+1)
                value = (value >> 1) ^ (32'hedb88320 & {32{value[0]}});
            crc_word = value;
        end
    endfunction
    integer i;
    logic legal_delays;
    always_comb begin
        legal_delays = 1;
        for (integer j=0;j<8;j=j+1)
            if ($signed(shadow_delay[j*32+:32]) > 32'sd268369920 ||
                $signed(shadow_delay[j*32+:32]) < -32'sd268369920) legal_delays = 0;
        rd_data = 0;
        case (rd_addr)
            8'h00: rd_data = {27'd0, snapshot_sync[1] != snapshot_request, !fault && !busy, fault, loading, busy};
            8'h08: rd_data = index_reg;
            8'h10: rd_data = loaded;
            8'h14: rd_data = ~crc;
            8'h18: rd_data = expected_crc;
            8'h1c: rd_data = shadow_crc;
            8'h20: rd_data = shadow_tag[31:0];
            8'h24: rd_data = shadow_tag[63:32];
            8'h28: rd_data = model_id[31:0];
            8'h2c: rd_data = model_id[63:32];
            8'h30: rd_data = effective_sync[31:0];
            8'h34: rd_data = effective_sync[63:32];
            8'h38: rd_data = errors;
            8'he0: rd_data = config_crc;
            8'he4: rd_data = model_tag[31:0];
            8'he8: rd_data = model_tag[63:32];
            8'hec: rd_data = expected_id[31:0];
            8'hf0: rd_data = expected_id[63:32];
            8'hf4: rd_data = 32'h0001_0010;
            default: begin
                for (integer j=0;j<8;j=j+1) begin
                    if (rd_addr == 8'h40+j*4) rd_data = shadow_delay[j*32+:32];
                    if (rd_addr == 8'h60+j*4) rd_data = delay_bank[j*32+:32];
                    if (rd_addr == 8'h80+j*4) rd_data = shadow_phase[j*32+:32];
                    if (rd_addr == 8'ha0+j*4) rd_data = active_phase[j*32+:32];
                    if (rd_addr == 8'hc0+j*4) rd_data = clips_sync[j*32+:32];
                end
            end
        endcase
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            request<=0; delay_bank<=0; model_id<=0; model_tag<=0; config_crc<=0;
            coeff_write<=0; coeff_bank<=1; coeff_index<=0; coeff_data<=0;
            ack_sync<=0; loading<=0; fault<=0; index_reg<=0; loaded<=0;
            crc<=32'hffffffff; expected_crc<=0; shadow_crc<=0; shadow_tag<=0;
            expected_id<=0; errors<=0; shadow_delay<=0; shadow_phase<=0; active_phase<=0;
            effective_meta<=0; effective_sync<=0; clips_meta<=0; clips_sync<=0;
            snapshot_request<=0; snapshot_sync<=0;
        end else begin
            ack_sync <= {ack_sync[0],ack};
            snapshot_sync <= {snapshot_sync[0],snapshot_ack};
            effective_meta<=effective_sample0; effective_sync<=effective_meta;
            clips_meta<=clip_counts; clips_sync<=clips_meta;
            coeff_write<=0;
            if (wr_en) begin
                if (wr_strb != 4'hf || busy || fault) begin
                    errors<=errors+1;
                end else case (wr_addr)
                    8'h04: begin
                        if (wr_data == 1) begin
                            loading<=1; index_reg<=0; loaded<=0; crc<=32'hffffffff;
                            coeff_bank<=!model_id[0];
                        end else if (wr_data == 2 && loading && loaded == 65536 &&
                                     expected_crc == ~crc && expected_id == model_id && legal_delays &&
                                     model_id != 64'hffffffffffffffff) begin
                            delay_bank<=shadow_delay; active_phase<=shadow_phase;
                            model_tag<=shadow_tag; config_crc<=shadow_crc;
                            model_id<=model_id+1; request<=!request; loading<=0;
                        end else if (wr_data == 4) begin
                            loading<=0; loaded<=0;
                        end else begin
                            errors<=errors+1;
                        end
                    end
                    8'h0c: begin
                        if (loading && index_reg < 65536 && wr_data[31:18] == 0) begin
                            coeff_write<=1; coeff_index<=index_reg[15:0]; coeff_data<=wr_data[17:0];
                            index_reg<=index_reg+1; loaded<=loaded+1;
                            crc<=crc_word(crc,{14'd0,wr_data[17:0]});
                        end else errors<=errors+1;
                    end
                    8'h18: expected_crc<=wr_data;
                    8'h1c: shadow_crc<=wr_data;
                    8'h20: shadow_tag[31:0]<=wr_data;
                    8'h24: shadow_tag[63:32]<=wr_data;
                    8'hec: expected_id[31:0]<=wr_data;
                    8'hf0: expected_id[63:32]<=wr_data;
                    8'hf8: if (wr_data == 1 && snapshot_sync[1] == snapshot_request)
                        snapshot_request<=!snapshot_request;
                        else errors<=errors+1;
                    default: for (i=0;i<8;i=i+1) begin
                        if (wr_addr == 8'h40+i*4) shadow_delay[i*32+:32]<=wr_data;
                        if (wr_addr == 8'h80+i*4) shadow_phase[i*32+:32]<=wr_data;
                    end
                endcase
            end
        end
    end
endmodule

module feng_correction_snapshot (
    input wire clk, rst_n, request,
    input wire [255:0] live_counts,
    output logic ack, output logic [255:0] held_counts
);
    (* ASYNC_REG="TRUE" *) logic [1:0] req_sync;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin req_sync<=0; ack<=0; held_counts<=0; end
        else begin
            req_sync<={req_sync[0],request};
            if (req_sync[1] != ack) begin held_counts<=live_counts; ack<=req_sync[1]; end
        end
    end
endmodule

// Elastic ingress cuts the distributed FIFO read mux from all frame-time
// comparisons. Borrow lookahead keeps each subtractor at 16 bits; sample0
// remains the original raw-320-MHz timestamp, including modulo-64-bit wrap.
module feng_correction_ingress (
    input wire clk, rst_n, clear,
    input wire [1:0] sample_rate_mode,
    input wire [1023:0] s_data, input wire [63:0] s_sample0,
    input wire s_valid, output wire s_ready,
    output logic [1023:0] m_data,
    output logic [63:0] m_sample0, m_reference_sample0,
    output logic m_valid, input wire m_ready
);
    wire [15:0] offset=sample_rate_mode==1 ? 16'd8200 : 16'd4100;
    wire [16:0] low={1'b0,s_sample0[15:0]}-{1'b0,offset};
    wire [63:0] reference_time;
    assign reference_time[15:0]=low[15:0];
    genvar word;
    generate for(word=1;word<4;word=word+1) begin : subtract_word
        wire decrement;
        if(word==1) begin : first_upper
            assign decrement=low[16];
        end else begin : later_upper
            assign decrement=low[16] && s_sample0[16+:(word-1)*16]==0;
        end
        assign reference_time[word*16+:16]=s_sample0[word*16+:16]-{15'd0,decrement};
    end endgenerate
    assign s_ready=!m_valid || m_ready;
    always_ff @(posedge clk) if(s_ready) begin
        m_data<=s_data; m_sample0<=s_sample0; m_reference_sample0<=reference_time;
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) m_valid<=0;
        else if(clear) m_valid<=0;
        else if(s_ready) m_valid<=s_valid;
    end
endmodule

// Start the SPEC frame grid from a real sample at the queued reference.
// If START arrived too late, the first later frame on that grid reaches
// the existing model time check and fails closed.
module feng_spec_start_grid (
    input wire clk, rst_n, clear, model_armed,
    input wire rate160,
    input wire [63:0] reference_tick, sample0,
    input wire s_valid, output wire s_ready,
    output wire m_valid, input wire m_ready
);
    logic opened;
    wire same_residue = sample0[11:0] == reference_tick[11:0] &&
                        (!rate160 || sample0[12] == reference_tick[12]);
    wire forward_beat = !model_armed || opened ||
                        (same_residue && sample0 >= reference_tick);
    assign s_ready = !forward_beat || m_ready;
    assign m_valid = s_valid && forward_beat;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) opened <= 1'b0;
        else if (clear) opened <= 1'b0;
        else if (s_valid && s_ready && forward_beat) opened <= 1'b1;
    end
endmodule

// Four interleaved time banks per ADC provide four independent time samples
// each accepted cycle. Minimum physical lookback is five samples, avoiding
// read/write collisions even when the relative delay is -4095 samples.
module feng_coarse_delay #(parameter integer EXTRA_W=1344, parameter integer PREPARED_REFERENCE=0, parameter integer STATIC_METADATA=0) (
    input wire clk, rst_n, clear,
    input wire integrity_new_observation,
    output wire [511:0] integrity_record,
    input wire request,
    input wire dynamic_selected, dynamic_valid,
    input wire [EXTRA_W-1:0] dynamic_extra,
    input wire [EXTRA_W-1:0] static_extra,
    input wire [63:0] static_source_epoch,
    output wire frame_accept, output wire [63:0] frame_sample0,
    input wire [255:0] cfg_delay,
    input wire [63:0] cfg_id, cfg_tag,
    input wire [31:0] cfg_crc,
    input wire [1:0] sample_rate_mode,
    input wire [1023:0] s_data, input wire [63:0] s_sample0,
    input wire [63:0] s_reference_sample0,
    input wire s_valid, output wire s_ready,
    output wire [1023:0] m_data, output wire [63:0] m_sample0,
    output wire [EXTRA_W-1:0] m_extra,
    output wire m_valid, input wire m_ready
);
    localparam integer WAIT_SAMPLES=4100;
    // The bundled configuration is held until FFT ACK. Four request stages
    // leave both decode registers stable before a boundary may select them.
    (* ASYNC_REG = "TRUE" *) logic [3:0] req_sync;
    logic accepted_request;
    logic signed [13:0] decoded_coarse[0:7], active_coarse[0:7];
    logic [11:0] decoded_offset[0:7][0:3], active_offset[0:7][0:3];
    logic decoded_positive, active_positive;
    logic [63:0] active_id, active_tag, active_effective;
    logic [31:0] active_crc;
    logic [13:0] warm_samples;
    logic primed, history_done;
    logic [11:0] write_word;
    logic valid0, valid1, valid2, aligned_valid;
    logic [1023:0] aligned_data;
    logic [63:0] aligned_sample0;
    logic [EXTRA_W-1:0] aligned_extra;
    wire aligned_ready;
    // A two-entry FIFO cuts the PFB READY -> ring address/metadata path.
    // It preserves one accepted beat per cycle; READY depends only on local
    // registered occupancy, never combinationally on downstream READY.
    // Capacity two needs exactly two count bits. The generic five-bit default
    // left unreachable upper bits on the high-fanout ring advance/CE path.
    axis512_register_slice #(.DATA_W(1088+EXTRA_W),.KEEP_W(8),.DEPTH(2),.COUNT_W(2)) u_output_fifo (
        .clk(clk),.rst_n(rst_n),.clear(clear),
        .s_axis_tdata({aligned_extra,aligned_sample0,aligned_data}),
        .s_axis_tkeep(8'hff),.s_axis_tvalid(aligned_valid),.s_axis_tlast(1'b0),
        .s_axis_tready(aligned_ready),.m_axis_tdata({m_extra,m_sample0,m_data}),
        .m_axis_tkeep(),.m_axis_tvalid(m_valid),.m_axis_tlast(),.m_axis_tready(m_ready)
    );
    (* max_fanout=64 *) wire advance=!aligned_valid || aligned_ready;
    assign s_ready=advance;
    wire fire=s_valid && s_ready;
    wire integrity_invalid,integrity_fault;
    wire [63:0] integrity_session;
    generate if(EXTRA_W>=1408)begin: integrity_identity
        assign integrity_session=STATIC_METADATA ? static_extra[1344+:64] : 64'd0;
    end else begin: legacy_integrity_identity
        assign integrity_session=64'd0;
    end endgenerate
    feng_time_integrity #(.STAGE(1)) u_time_integrity (
        .clk(clk),.rst_n(rst_n),.clear(clear),.new_observation(integrity_new_observation),
        .enable(1'b1),.accept(fire),.sample0(s_sample0),
        .stride(sample_rate_mode==1 ? 16'd8 : 16'd4),.external_fault(1'b0),
        .detail({18'd0,sample_rate_mode,write_word}),
        .model_id(dynamic_selected===1'b1 ? dynamic_extra[63:0] : cfg_id),
        .receive_session_id(integrity_session),
        .sync_generation(64'd0),.invalid(integrity_invalid),.fault(integrity_fault),.record(integrity_record));
    wire issue=fire && primed;
    wire first_output=warm_samples == WAIT_SAMPLES;
    // WAIT is four modulo 4096. Configuration selection is independent of
    // fire/READY; only the state update is qualified by the accepted beat.
    wire boundary=write_word[9:0] == 10'd1;
    (* max_fanout=64 *) wire select_new=primed && boundary && (dynamic_selected === 1'b1 || req_sync[3]!=accepted_request);
    wire selected_positive=select_new ? decoded_positive : active_positive;
    wire [11:0] logical_phase={write_word[9:0],2'b00}-12'd4;
    wire signed [13:0] coarse[0:7];
    wire [1023:0] bank_q;
    logic [31:0] zero_mask;
    logic [31:0] zero0, zero1, zero2;
    logic [1:0] shifts0[0:7], shifts1[0:7], shifts2[0:7];
    logic [EXTRA_W-1:0] extra0, extra1, extra2;
    logic refresh0;
    // Split the 64-bit timestamp subtraction at bit 32. Computing the first
    // wholly valid time directly (input - 4) also avoids serial 64-bit adders.
    wire [13:0] time_offset=sample_rate_mode == 1 ? 14'd8200 : 14'd4100;
    assign frame_sample0=PREPARED_REFERENCE ? s_reference_sample0 : s_sample0-time_offset;
    assign frame_accept=issue && boundary;
    logic [EXTRA_W-1:0] held_dynamic_extra;
    wire use_dynamic=dynamic_selected === 1'b1;
    wire [EXTRA_W-1:0] selected_dynamic_extra=boundary ? dynamic_extra : held_dynamic_extra;
    wire [13:0] effective_offset=(first_output && selected_positive) ?
        (sample_rate_mode == 1 ? 14'd8 : 14'd4) : time_offset;
    wire [32:0] low_time={1'b0,s_sample0[31:0]}-{19'd0,time_offset};
    wire [32:0] low_effective={1'b0,s_sample0[31:0]}-{19'd0,effective_offset};
    logic [31:0] time_hi0, time_lo0, effective_lo0;
    logic time_borrow0, effective_borrow0;
    logic [63:0] sample0_1, sample0_2;
    wire [63:0] effective_time1={time_hi0-{31'd0,effective_borrow0},effective_lo0};
    function automatic signed [13:0] integer_delay(input signed [31:0] code);
        reg signed [13:0] whole;
        begin
            whole=code >>> 16;
            // The arithmetic integer part is floor(code). Ties for negative
            // values keep that floor; positive ties increment it.
            integer_delay=whole + ((code[31] ? code[15:0]>16'h8000 : code[15]) ? 14'sd1 : 14'sd0);
        end
    endfunction
    genvar a,b;
    generate for (a=0;a<8;a=a+1) begin : adc
        assign coarse[a]=select_new ? decoded_coarse[a] : active_coarse[a];
        // 1025 + floor((coarse + bank)/4). Only a 12-bit subtraction remains
        // in the streaming read-address path; rounding is done before apply.
        wire [11:0] decoded_base=12'd1025+decoded_coarse[a][13:2];
        for (b=0;b<4;b=b+1) begin : time_bank
            wire [2:0] phase_sum={1'b0,decoded_coarse[a][1:0]}+b[2:0];
            always_ff @(posedge clk) begin
                decoded_offset[a][b]<=decoded_base+{11'd0,phase_sum[2]};
            end
            // 32 independent 4K banks fit in the device's otherwise unused
            // UltraRAM. This releases 128 BRAM36 sites for the PFB/CDC paths.
            (* ram_style="ultra" *) reg [31:0] memory[0:4095];
            logic [11:0] read_address;
            logic [31:0] read_q, read_pipe;
            wire [11:0] offset=select_new ? decoded_offset[a][b] : active_offset[a][b];
            always_ff @(posedge clk) if (advance) begin
                if (fire) memory[write_word]<=s_data[b*256+a*32+:32];
                if (issue) read_address<=write_word-offset;
                if (valid0) read_q<=memory[read_address];
                // A separate RAM output register leaves the four-way sample
                // selection outside the BRAM clock-to-output path.
                if (valid1) read_pipe<=read_q;
            end
            assign bank_q[(a*4+b)*32+:32]=read_pipe;
        end
    end endgenerate
    always_comb begin
        zero_mask=0;
        for (integer j=0;j<8;j=j+1)
            for (integer k=0;k<4;k=k+1)
                if (!history_done && coarse[j]>0 &&
                    {1'b0,logical_phase[11:2],k[1:0]} < $unsigned(coarse[j]))
                    zero_mask[k*8+j]=1;
    end
    integer i,j;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            req_sync<=0; accepted_request<=0; decoded_positive<=0; active_positive<=0;
            active_id<=0; active_tag<=0; active_effective<=0; active_crc<=0;
            warm_samples<=0; primed<=0; history_done<=0; write_word<=0;
            valid0<=0; valid1<=0; valid2<=0; aligned_valid<=0;
            zero0<=0; zero1<=0; zero2<=0; refresh0<=0;
            for (i=0;i<8;i=i+1) begin
                decoded_coarse[i]<=0; active_coarse[i]<=0;
                shifts0[i]<=0; shifts1[i]<=0; shifts2[i]<=0;
                for (j=0;j<4;j=j+1) active_offset[i][j]<=12'd1025;
            end
        end else begin
            req_sync<={req_sync[2:0],request};
            for (i=0;i<8;i=i+1) decoded_coarse[i]<=integer_delay($signed(cfg_delay[i*32+:32]));
            decoded_positive<=($signed(decoded_coarse[0])>0 || $signed(decoded_coarse[1])>0 ||
                $signed(decoded_coarse[2])>0 || $signed(decoded_coarse[3])>0 ||
                $signed(decoded_coarse[4])>0 || $signed(decoded_coarse[5])>0 ||
                $signed(decoded_coarse[6])>0 || $signed(decoded_coarse[7])>0);
            if (clear) begin
                warm_samples<=0; primed<=0; history_done<=0; write_word<=0;
                valid0<=0; valid1<=0; valid2<=0; aligned_valid<=0;
            end else if (advance) begin
                valid0<=issue; valid1<=valid0; valid2<=valid1; aligned_valid<=valid2;
                if (fire) begin
                    write_word<=write_word+12'd1;
                    if (!history_done) warm_samples<=warm_samples+14'd4;
                    if (warm_samples==WAIT_SAMPLES-4) primed<=1;
                    if (warm_samples==WAIT_SAMPLES+4096-4) history_done<=1;
                end
                if (issue && select_new) begin
                    accepted_request<=req_sync[3]; active_positive<=decoded_positive;
                    active_id<=cfg_id; active_tag<=cfg_tag; active_crc<=cfg_crc;
                    for (i=0;i<8;i=i+1) begin
                        active_coarse[i]<=decoded_coarse[i];
                        for (j=0;j<4;j=j+1) active_offset[i][j]<=decoded_offset[i][j];
                    end
                end
                if (issue) begin
                    refresh0<=!use_dynamic && (select_new || first_output);
                    zero0<=zero_mask;
                    for (i=0;i<8;i=i+1) shifts0[i]<=coarse[i][1:0];
                end
                if (valid0) begin
                    if (refresh0) active_effective<=effective_time1;
                    zero1<=zero0;
                    for (i=0;i<8;i=i+1) shifts1[i]<=shifts0[i];
                end
                if (valid1) begin
                    zero2<=zero1;
                    for (i=0;i<8;i=i+1) shifts2[i]<=shifts1[i];
                end
            end
        end
    end
    // Only valid/control state is reset. Wide metadata and sample registers
    // are overwritten before their valid bit can reach the output, including
    // after a clear with a stalled beat. Keep their enables local to advance.
    always_ff @(posedge clk) if(advance) begin
        if(issue && boundary && use_dynamic) held_dynamic_extra<=dynamic_extra;
        if(issue) begin
            time_hi0<=s_sample0[63:32];time_lo0<=low_time[31:0];time_borrow0<=low_time[32];
            effective_lo0<=low_effective[31:0];effective_borrow0<=low_effective[32];
            extra0<=STATIC_METADATA ? static_extra : {EXTRA_W{1'b0}};
            if(EXTRA_W>=512) begin
                extra0[383:320]<=64'hffffffffffffffff;
                extra0[447:384]<=static_source_epoch;
            end
            extra0[63:0]<=select_new ? cfg_id : active_id;
            extra0[127:64]<=select_new ? cfg_tag : active_tag;
            extra0[223:192]<=select_new ? cfg_crc : active_crc;
            extra0[255:224]<=STATIC_METADATA ? static_extra[255:224] : 32'd1;
            if(use_dynamic) begin
                extra0<=selected_dynamic_extra;
            end
            // The accepted-word ring cannot represent a missing physical
            // interval. Preserve the raw tag, but never label its compressed
            // history as science. A new observation is required to recover.
            if(integrity_invalid)
                extra0[255:224]<=((use_dynamic ? selected_dynamic_extra[255:224] :
                    STATIC_METADATA ? static_extra[255:224] : 32'd1)&~32'd1)|32'd64;
        end
        if(valid0) begin
            sample0_1<={time_hi0-{31'd0,time_borrow0},time_lo0};
            extra1<=extra0;
            // History checks depend on the selected coarse parameters. Merge
            // their already registered mask here, not in the model-selection
            // cycle. zero0 and extra0 advance together under backpressure.
            if(zero0!=0) extra1[255:224]<=(extra0[255:224]&~32'd1)|32'd4;
            if(!extra0[1280]) extra1[191:128]<=refresh0 ? effective_time1 : active_effective;
        end
        if(valid1) begin sample0_2<=sample0_1;extra2<=extra1;end
        if(valid2) begin
            aligned_sample0<=sample0_2;aligned_extra<=extra2;
            for(integer adc_idx=0;adc_idx<8;adc_idx=adc_idx+1)
                for(integer sample_idx=0;sample_idx<4;sample_idx=sample_idx+1)
                    aligned_data[sample_idx*256+adc_idx*32+:32]<=zero2[sample_idx*8+adc_idx] ? 32'd0 :
                        bank_q[(adc_idx*4+((sample_idx-shifts2[adc_idx])&3))*32+:32];
        end
    end

endmodule

// Always-ready, eight-complex-value FFT output pipeline. Every data cell carries
// its own immutable model/time sideband, including across model transitions.
module feng_spectral_rotate #(parameter integer SIDE_W=320) (
    input wire cfg_clk, input wire coeff_write, coeff_bank,
    input wire [15:0] coeff_index, input wire [17:0] coeff_data,
    input wire clk, rst_n, clear,
    input wire request, input wire [63:0] cfg_id,
    output logic ack, output logic [63:0] effective_sample0,
    output logic [255:0] clip_counts,
    input wire [255:0] s_data, input wire [11:0] s_bin,
    input wire [SIDE_W-1:0] s_side, input wire s_valid, s_last,
    input wire dynamic_mode, input wire [143:0] dynamic_re, dynamic_im,
    output logic [255:0] m_data, output logic [11:0] m_bin,
    output logic [SIDE_W-1:0] m_side, output logic m_valid, m_last
);
    (* ASYNC_REG="TRUE" *) logic [1:0] req_sync;
    // Ingress -> RAM read -> RAM output -> operands -> products -> sums ->
    // rounded -> output. The RAM landing stage separates clock-to-output and
    // coefficient selection, preserving one complex vector per clock.
    (* max_fanout=32 *) logic [6:0] valid_pipe;
    logic [6:0] last_pipe;
    logic [11:0] bin_pipe[0:6];
    logic [SIDE_W-1:0] sides[0:6];
    logic [12:0] coeff_address;
    logic unity0, unity1, unity2, dynamic0, dynamic1, dynamic2;
    logic [143:0] dynamic_re0, dynamic_re1, dynamic_re2, dynamic_im0, dynamic_im1, dynamic_im2;
    logic [255:0] data0, data1, data2;
    // Dynamic effective time is observed at the first parameter-window VALID
    // bin zero, not assumed equal to the segment reference. The combinational
    // bypass gives bin zero exactly the same identity as all following bins.
    logic dynamic_key_seen, dynamic_effective_seen;
    logic [63:0] dynamic_id_seen, dynamic_epoch_seen, dynamic_tag_seen, dynamic_effective;
    logic [127:0] dynamic_context_seen;
    logic save_effective_pending,held_effective0,first_effective0,effective_dynamic0;
    logic [63:0] effective_value0;
    wire use_dynamic=dynamic_mode === 1'b1;
    wire [63:0] input_source_epoch;
    wire [127:0] input_context;
    generate if(SIDE_W>=1920) begin : receiver_identity
        assign input_context=s_side[1408+:128];
    end else begin : legacy_receiver_identity
        assign input_context=128'd0;
    end endgenerate
    generate if(SIDE_W>=512) begin : source_identity
        assign input_source_epoch=s_side[511:448];
    end else begin : legacy_identity
        assign input_source_epoch=64'd0;
    end endgenerate
    wire same_dynamic_key=dynamic_key_seen && dynamic_id_seen==s_side[127:64] &&
        dynamic_epoch_seen==input_source_epoch && dynamic_tag_seen==s_side[191:128] &&
        dynamic_context_seen==input_context;
    wire first_dynamic_valid=s_bin==0 && s_side[319:288]==32'd1;
    // Snapshot the key decision independently from the 64-bit time mux.
    // A pending first-bin write bypasses the held value for the very next bin.
    wire [63:0] live_effective=save_effective_pending ? sides[0][63:0] : dynamic_effective;
    always_ff @(posedge clk)begin
        held_effective0<=same_dynamic_key && dynamic_effective_seen;
        first_effective0<=first_dynamic_valid;effective_dynamic0<=use_dynamic;
        effective_value0<=live_effective;
        if(save_effective_pending)dynamic_effective<=sides[0][63:0];
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            dynamic_key_seen<=0;dynamic_effective_seen<=0;dynamic_id_seen<=0;
            dynamic_epoch_seen<=0;dynamic_tag_seen<=0;dynamic_context_seen<=0;save_effective_pending<=0;
        end else if(clear) begin dynamic_key_seen<=0;dynamic_effective_seen<=0;save_effective_pending<=0; end
        else begin
            save_effective_pending<=0;
            if(s_valid) begin
                if(!use_dynamic) begin dynamic_key_seen<=0;dynamic_effective_seen<=0; end
                else begin
                    dynamic_key_seen<=1;dynamic_id_seen<=s_side[127:64];dynamic_epoch_seen<=input_source_epoch;dynamic_tag_seen<=s_side[191:128];
                    dynamic_context_seen<=input_context;
                    if(!same_dynamic_key) dynamic_effective_seen<=0;
                    if(first_dynamic_valid && (!same_dynamic_key || !dynamic_effective_seen)) begin
                        dynamic_effective_seen<=1;save_effective_pending<=1;
                    end
                end
            end
        end
    end
    logic signed [15:0] in_i[0:7], in_q[0:7];
    logic signed [17:0] real_q[0:7], imag_q[0:7], re[0:7], im[0:7];
    logic signed [17:0] real_hold[0:7], imag_hold[0:7];
    logic signed [33:0] ir[0:7], qi[0:7], ii[0:7], qr[0:7];
    logic signed [34:0] sum_i[0:7], sum_q[0:7];
    logic signed [19:0] rounded_i[0:7], rounded_q[0:7];
    function automatic signed [19:0] symmetric_round(input signed [34:0] value);
        begin
            // Arithmetic integer part is floor(value/65536). Increment above
            // half, and at positive half; a negative exact half keeps floor.
            symmetric_round=$signed({value[34],value[34:16]})+
                ((value[15] && (!value[34] || |value[14:0])) ? 20'sd1 : 20'sd0);
        end
    endfunction
    function automatic [16:0] clip_integer(input signed [19:0] value);
        begin
            if (value[19:15] != {5{value[15]}})
                clip_integer={1'b1,value[19] ? 16'h8000 : 16'h7fff};
            else clip_integer={1'b0,value[15:0]};
        end
    endfunction
    wire [7:0] clipped;
    genvar g;
    generate for (g=0;g<8;g=g+1) begin : lane
        (* ram_style="block",cascade_height=1 *) reg signed [17:0] real_table[0:8191];
        (* ram_style="block",cascade_height=1 *) reg signed [17:0] imag_table[0:8191];
        always_ff @(posedge cfg_clk) if (coeff_write && coeff_index[15:13] == g) begin
            if (!coeff_index[0]) real_table[{coeff_bank,coeff_index[12:1]}]<=coeff_data;
            else imag_table[{coeff_bank,coeff_index[12:1]}]<=coeff_data;
        end
        always_ff @(posedge clk) begin
            if (valid_pipe[0]) begin
                real_q[g]<=real_table[coeff_address];
                imag_q[g]<=imag_table[coeff_address];
            end
            if (valid_pipe[1]) begin
                real_hold[g]<=real_q[g];imag_hold[g]<=imag_q[g];
            end
            if (valid_pipe[2]) begin
                re[g]<=dynamic2 ? $signed(dynamic_re2[g*18+:18]) : unity2 ? 18'sd65536 : real_hold[g];
                im[g]<=dynamic2 ? $signed(dynamic_im2[g*18+:18]) : unity2 ? 18'sd0 : imag_hold[g];
                in_i[g]<=$signed(data2[g*32+:16]); in_q[g]<=$signed(data2[g*32+16+:16]);
            end
            if (valid_pipe[3]) begin
                ir[g]<=in_i[g]*re[g]; qi[g]<=in_q[g]*im[g];
                ii[g]<=in_i[g]*im[g]; qr[g]<=in_q[g]*re[g];
            end
            if (valid_pipe[4]) begin
                sum_i[g]<=$signed({ir[g][33],ir[g]})-$signed({qi[g][33],qi[g]});
                sum_q[g]<=$signed({ii[g][33],ii[g]})+$signed({qr[g][33],qr[g]});
            end
            if (valid_pipe[5]) begin
                rounded_i[g]<=symmetric_round(sum_i[g]);
                rounded_q[g]<=symmetric_round(sum_q[g]);
            end
        end
        wire [16:0] result_i=clip_integer(rounded_i[g]), result_q=clip_integer(rounded_q[g]);
        assign clipped[g]=result_i[16] | result_q[16];
        logic [1:0] clip_increment;
        wire [32:0] next_count={1'b0,clip_counts[g*32+:32]}+{31'd0,clip_increment};
        always_ff @(posedge clk) if(valid_pipe[6])
            m_data[g*32+:32]<={result_q[15:0],result_i[15:0]};
        always_ff @(posedge clk or negedge rst_n) begin
            if (!rst_n) begin
                clip_counts[g*32+:32]<=0; clip_increment<=0;
            end else if (clear) begin clip_counts[g*32+:32]<=0; clip_increment<=0; end
            else begin
                clip_increment<=valid_pipe[6] ? {1'b0,result_i[16]}+{1'b0,result_q[16]} : 2'd0;
                // Count the registered component flags on the next clock;
                // rounding and the saturating 32-bit increment never cascade.
                if (clip_increment!=0) clip_counts[g*32+:32]<=next_count[32] ? 32'hffffffff : next_count[31:0];
            end
        end
    end endgenerate
    integer j;
    // Valid bits flush the pipeline; the wide immutable context does not need
    // a reset/clear tree and always advances alongside its corresponding beat.
    always_ff @(posedge clk) begin
        if (s_valid) begin
            coeff_address<={s_side[64],s_bin}; data0<=s_data;
            unity0<=s_side[127:64] == 0;
            dynamic0<=dynamic_mode === 1'b1; dynamic_re0<=dynamic_re; dynamic_im0<=dynamic_im;
        end
        if (valid_pipe[0]) begin data1<=data0; unity1<=unity0; dynamic1<=dynamic0; dynamic_re1<=dynamic_re0; dynamic_im1<=dynamic_im0; end
        if (valid_pipe[1]) begin data2<=data1; unity2<=unity1; dynamic2<=dynamic1; dynamic_re2<=dynamic_re1; dynamic_im2<=dynamic_im1; end
        bin_pipe[0]<=s_bin; sides[0]<=s_side;
        for (j=1;j<7;j=j+1) begin bin_pipe[j]<=bin_pipe[j-1]; sides[j]<=sides[j-1]; end
        if(effective_dynamic0)sides[1][255:192]<=held_effective0 ? effective_value0 :
            first_effective0 ? sides[0][63:0] : 64'd0;
        m_bin<=bin_pipe[6];m_side<=sides[6];
        if(valid_pipe[6] && |clipped) m_side[319:288]<=sides[6][319:288] | 32'd8;
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            valid_pipe<=0; last_pipe<=0; m_valid<=0; m_last<=0;
            req_sync<=0; ack<=0; effective_sample0<=0;
        end else begin
            req_sync<={req_sync[0],request};
            if (clear) begin valid_pipe<=0; last_pipe<=0; m_valid<=0; m_last<=0; end
            else begin
                valid_pipe<={valid_pipe[5:0],s_valid}; last_pipe<={last_pipe[5:0],s_last};
                m_valid<=valid_pipe[6]; m_last<=last_pipe[6];
                if (valid_pipe[6] && bin_pipe[6] == 0 && sides[6][288] &&
                    sides[6][127:64] == cfg_id) begin
                    effective_sample0<=sides[6][255:192]; ack<=req_sync[1];
                end
            end
        end
    end
endmodule
// Calibration is never scientific. After the marker ends, count accepted
// effective input beats through the full lookback; wall-clock stalls do not
// consume history. PFB subsequently propagates this validity with its window.
module feng_source_validity_guard #(parameter integer HOLD_BEATS=32768, parameter integer EXTRA_W=1344)(
    input wire clk,rst_n,calibrating,accepted,
    input wire [EXTRA_W-1:0] s_extra,output wire [EXTRA_W-1:0] m_extra
);
    (* ASYNC_REG="TRUE" *) logic [1:0] cal_sync;
    logic [15:0] remaining;
    wire invalid=cal_sync[1] || remaining!=0;
    assign m_extra={s_extra[EXTRA_W-1:256],invalid ? ((s_extra[255:224]&~32'd1)|32'd2) : s_extra[255:224],s_extra[223:0]};
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin cal_sync<=0;remaining<=0;end
        else begin
            cal_sync<={cal_sync[0],calibrating===1'b1};
            if(cal_sync[1]) remaining<=HOLD_BEATS;
            else if(accepted && remaining!=0) remaining<=remaining-1'b1;
        end
    end
endmodule
`default_nettype wire
