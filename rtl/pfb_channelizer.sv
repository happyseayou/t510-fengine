// Separate the output FIFO's Gray-decode/subtract/elastic-stage count from
// frame reservation arithmetic. The sampled level adds one clock of age;
// the unchanged 64-beat headroom covers that single-beat uncertainty plus
// the existing decision register. Withdrawing capacity on a reservation
// also prevents a second frame from consuming a stale admission decision.
// Payloads, frame timestamps, FIFO depth and frame size are unchanged.
module feng_output_reservation #(
    parameter integer FIFO_DEPTH=4096,FRAME_BEATS=1024,HEADROOM=64,
    parameter integer COUNT_W=$clog2(FIFO_DEPTH)+1
)(
    input wire clk,rst_n,clear,reserve_frame,retire_beat,
    input wire [COUNT_W-1:0] fifo_words,
    output logic [COUNT_W-1:0] reserved_beats,
    output logic capacity_available
);
    localparam [COUNT_W:0] LIMIT=FIFO_DEPTH-FRAME_BEATS-HEADROOM;
    logic [COUNT_W-1:0] fifo_words_sampled;
    wire [COUNT_W:0] occupied={1'b0,fifo_words_sampled}+{1'b0,reserved_beats};
    always_ff @(posedge clk or negedge rst_n)begin
        if(!rst_n)begin fifo_words_sampled<=0;reserved_beats<=0;capacity_available<=0;end
        else if(clear)begin fifo_words_sampled<=0;reserved_beats<=0;capacity_available<=0;end
        else begin
            fifo_words_sampled<=fifo_words;
            capacity_available<=!reserve_frame && occupied<=LIMIT;
            case({reserve_frame,retire_beat})
                2'b10:reserved_beats<=reserved_beats+FRAME_BEATS;
                2'b01:if(reserved_beats!=0)reserved_beats<=reserved_beats-1'b1;
                2'b11:reserved_beats<=reserved_beats+FRAME_BEATS-1'b1;
                default:begin end
            endcase
        end
    end
`ifndef SYNTHESIS
    always @(posedge clk)if(rst_n && !clear)begin
        if(reserve_frame && !capacity_available)$fatal(1,"PFB frame reserved without admission");
        if(retire_beat && reserved_beats==0)$fatal(1,"PFB output without reserved frame credit");
        if(reserved_beats>FIFO_DEPTH)$fatal(1,"PFB reserved more than physical output capacity");
    end
`endif
endmodule

// Reserve one queue slot when a RAM read is issued, not when its arithmetic
// result arrives. In-flight pipeline cells therefore cannot overrun storage
// if FFT READY stops. Arithmetic runs every clock and carries explicit bubbles.
module feng_pipeline_credit_queue #(parameter integer WIDTH=268,DEPTH=32)(
    input wire clk,rst_n,clear,issue,
    output logic issue_ready,
    input wire enqueue,
    input wire [WIDTH-1:0] input_data,
    output wire [WIDTH-1:0] output_data,
    output wire valid,
    input wire ready
);
    localparam integer AW=$clog2(DEPTH),CW=AW+1;
    logic [AW-1:0] wr_ptr,rd_ptr;
    logic [CW-1:0] queued,reserved;
    (* ram_style="distributed" *) logic [WIDTH-1:0] words[0:DEPTH-1];
    wire pop=valid && ready;
    wire [CW:0] reserved_next={1'b0,reserved}+issue-pop;
    assign valid=queued!=0;
    assign output_data=words[rd_ptr];
    always_ff @(posedge clk)if(enqueue)words[wr_ptr]<=input_data;
    always_ff @(posedge clk or negedge rst_n)begin
        if(!rst_n)begin wr_ptr<=0;rd_ptr<=0;queued<=0;reserved<=0;issue_ready<=1;end
        else if(clear)begin wr_ptr<=0;rd_ptr<=0;queued<=0;reserved<=0;issue_ready<=1;end
        else begin
            if(enqueue)wr_ptr<=wr_ptr+1'b1;
            if(pop)rd_ptr<=rd_ptr+1'b1;
            case({enqueue,pop})
                2'b10:queued<=queued+1'b1;
                2'b01:queued<=queued-1'b1;
                default:begin end
            endcase
            reserved<=reserved_next[CW-1:0];
            issue_ready<=reserved_next<DEPTH;
        end
    end
`ifndef SYNTHESIS
    always @(posedge clk)if(rst_n && !clear)begin
        if(issue && !issue_ready)$fatal(1,"PFB issued without reserved credit");
        if(reserved>DEPTH || queued>reserved || (enqueue && queued==DEPTH && !pop))
            $fatal(1,"PFB credit queue overflow or ownership mismatch");
    end
`endif
endmodule

// Capture may be speculative only while the word is invalid, or on its final
// consumed cell. Valid/ownership state stays in the serializer controller;
// the wide payload CE does not need the global enable/config/READY decode.
module feng_fill_word_payload #(parameter integer DATA_W=1024)(
    input wire clk,word_valid,cell_fire,last_cell,last_frame_cell,prefetch_valid,
    input wire [DATA_W-1:0] input_data,prefetch_data,
    output logic [DATA_W-1:0] word_data
);
    wire load=!word_valid || (cell_fire && last_cell && !last_frame_cell);
    always_ff @(posedge clk) if(load)
        word_data<=word_valid && prefetch_valid ? prefetch_data : input_data;
endmodule

// A frame starts on an accepted 1024-bit word, independently of serializer
// subcell progress. Register the first-word event before it drives wide
// metadata. Bank-local enables and a one-cycle payload delay keep ownership
// exact without a subidx->1408-bit CE cone.
module feng_ingress_frame_metadata #(parameter integer WORDS=1024,SIDE_W=1408)(
    input wire clk,rst_n,clear,accept,
    input wire [SIDE_W-1:0] side,
    output wire [SIDE_W-1:0] frame_side
);
    logic [$clog2(WORDS)-1:0] word_index;
    always_ff @(posedge clk or negedge rst_n)
        if(!rst_n) word_index<=0;
        else if(clear) word_index<=0;
        else if(accept) word_index<=word_index+1'b1;
    genvar b;
    generate for(b=0;b<SIDE_W/64;b=b+1)begin: bank
        logic [63:0] delayed_data,held;
        (* DONT_TOUCH="true" *) logic capture;
        always_ff @(posedge clk or negedge rst_n)
            if(!rst_n) capture<=0;
            else capture<=!clear && accept && word_index==0;
        always_ff @(posedge clk) begin
            delayed_data<=side[b*64+:64];
            if(capture) held<=delayed_data;
        end
        assign frame_side[b*64+:64]=held;
    end endgenerate
endmodule

// Register clipping events before the counter feedback adder. The event valid
// includes advance, so a stalled PFB sample is never counted twice.
module feng_pfb_clip_statistics #(parameter integer LANES=8)(
    input wire clk,rst_n,clear,enabled,event_valid,
    input wire [LANES*2-1:0] component_clip,
    output logic [LANES*32-1:0] counts,
    output logic [31:0] tiles
);
    logic pending,tile_event;
    logic [1:0] increments[0:LANES-1];
    always_ff @(posedge clk or negedge rst_n)begin
        if(!rst_n)begin pending<=0;tile_event<=0;counts<=0;tiles<=0;end
        else begin
            pending<=!clear && enabled && event_valid;
            tile_event<=|component_clip;
            if(clear)tiles<=0;
            else if(pending && tile_event)tiles<=tiles+1'b1;
            if(clear || !enabled)counts<=0;
            else if(pending)begin
                for(integer n=0;n<LANES;n=n+1)
                    if({1'b0,counts[n*32+:32]}+increments[n]>33'hffffffff)
                        counts[n*32+:32]<=32'hffffffff;
                    else counts[n*32+:32]<=counts[n*32+:32]+increments[n];
            end
        end
    end
    always_ff @(posedge clk)
        for(integer n=0;n<LANES;n=n+1)
            increments[n]<={1'b0,component_clip[n*2]}+{1'b0,component_clip[n*2+1]};
endmodule

// Invalid prefetch payload may follow the input speculatively. The existing
// valid bit is set only on a real accepted word and then freezes the payload.
module feng_prefetch_payload #(parameter integer WIDTH=2432, BANK_W=64)(
    input wire clk,rst_n,next_valid,
    output logic valid,
    input wire [WIDTH-1:0] input_data,
    output wire [WIDTH-1:0] data
);
    always_ff @(posedge clk or negedge rst_n)
        if(!rst_n) valid<=0;else valid<=next_valid;
    genvar b;
    generate for(b=0;b<(WIDTH+BANK_W-1)/BANK_W;b=b+1) begin: bank
        localparam integer W=(WIDTH-b*BANK_W<BANK_W) ? WIDTH-b*BANK_W : BANK_W;
        // Identical next-state, not a delayed copy of valid: the word must
        // freeze on the very edge that accepts it, including backpressure.
        (* DONT_TOUCH="true" *) logic occupied;
        logic [W-1:0] payload;
        always_ff @(posedge clk or negedge rst_n)
            if(!rst_n) occupied<=0;else occupied<=next_valid;
        always_ff @(posedge clk) if(!occupied) payload<=input_data[b*BANK_W+:W];
        assign data[b*BANK_W+:W]=payload;
    end endgenerate
endmodule

// Delay the physical RAM write by one clock to localize its control, while
// forwarding the pending write preserves the original asynchronous read.
// Each 64-bit bank has its own control registers: the FFT READY/reset cone
// only drives these registers, not every LUTRAM write-enable in the frame.
module feng_frame_metadata_store #(
    parameter integer WIDTH=1408, ADDR_W=4, BANK_W=64, READ_PORTS=1
)(
    input wire clk,rst_n,clear,wr_en,
    input wire [ADDR_W-1:0] wr_addr,
    input wire [READ_PORTS*ADDR_W-1:0] rd_addr,
    input wire [WIDTH-1:0] wr_data,
    output wire [READ_PORTS*WIDTH-1:0] rd_data
);
    genvar b,r;
    generate for(b=0;b<(WIDTH+BANK_W-1)/BANK_W;b=b+1) begin: bank
        localparam integer W=(WIDTH-b*BANK_W<BANK_W) ? WIDTH-b*BANK_W : BANK_W;
        logic [W-1:0] data;
        always_ff @(posedge clk) data<=wr_data[b*BANK_W+:W];
        for(r=0;r<READ_PORTS;r=r+1) begin: port_copy
            (* ram_style="distributed" *) logic [W-1:0] memory[0:(1<<ADDR_W)-1];
            (* DONT_TOUCH="true" *) logic pending;
            (* DONT_TOUCH="true" *) logic [ADDR_W-1:0] address;
            wire [ADDR_W-1:0] read_address=rd_addr[r*ADDR_W+:ADDR_W];
            always_ff @(posedge clk or negedge rst_n)
                if(!rst_n) pending<=0;
                else pending<=!clear && wr_en;
            always_ff @(posedge clk) begin
                address<=wr_addr;
                if(pending) memory[address]<=data;
            end
            assign rd_data[r*WIDTH+b*BANK_W+:W]=pending && address==read_address ? data : memory[read_address];
        end
    end endgenerate
endmodule

// Parameter-window validity only; no FFT/data arithmetic. Source restarts
// always invalidate a mixed window, including fixed correction ID zero.
module feng_window_metadata #(parameter integer TAPS=8)(
    input wire [TAPS*1344-1:0] frames,
    output logic [1343:0] extra,
    output logic [31:0] invalid_flags
);
    always_comb begin
        extra=frames[0+:1344]; invalid_flags=0;
        for(integer x=0;x<TAPS;x=x+1) begin
            invalid_flags=invalid_flags | (frames[x*1344+224+:32] & ~32'd1);
            if(frames[x*1344+384+:64] != frames[384+:64]) invalid_flags=invalid_flags | 32'd2;
            if(frames[x*1344+:64] != frames[0+:64] &&
               !(frames[x*1344+1280] && frames[1280] &&
                 frames[x*1344+64+:64]==frames[64+:64] &&
                 frames[x*1344+192+:32]==frames[192+:32] &&
                 frames[x*1344+384+:64]==frames[384+:64])) invalid_flags=invalid_flags | 32'd2;
        end
        extra[255:224]=invalid_flags==0 ? 32'd1 : invalid_flags;
    end
endmodule

// Eight frame buffers always rotate in cyclic order. Store one head rather
// than eight independently enabled pointers. The accepted last FFT input
// commits through a local register; pending blocks ingress/read launch
// until the new head is visible, without changing any sample or frame time.
module feng_ring_window_pointers (
    input wire clk,rst_n,clear,advance,
    output wire [23:0] pointers,
    output logic pending
);
    logic [2:0] head;
    always_ff @(posedge clk or negedge rst_n)
        if(!rst_n)begin head<=0;pending<=0;end
        else if(clear)begin head<=0;pending<=0;end
        else begin
            pending<=advance;
            if(pending)head<=head+3'd1;
        end
    generate for(genvar t=0;t<8;t=t+1)begin: tap
        assign pointers[t*3+:3]=head+t[2:0];
    end endgenerate

endmodule

// A window needs only identity/validity from all eight taps. Numeric lane
// parameters are read once from the oldest frame's full descriptor. Each tap
// comparison is registered before the final invalid-union reduction.
module feng_window_check_pipeline #(parameter integer TAPS=8,KEY_W=257)(
    input wire clk,rst_n,clear,capture,
    input wire [TAPS*KEY_W-1:0] keys,
    output logic [31:0] flags,
    output logic ready
);
    logic [1:0] pending;
    logic [TAPS*KEY_W-1:0] captured_keys;
    wire [TAPS-1:0] context_mismatch;
    generate for(genvar t=0;t<TAPS;t=t+1)begin: context_check
        if(KEY_W>257)assign context_mismatch[t]=captured_keys[t*KEY_W+257+:KEY_W-257]!=captured_keys[257+:KEY_W-257];
        else assign context_mismatch[t]=1'b0;
    end endgenerate
    // Payload has no reset or CE; pending qualifies its exact capture edge.
    always_ff @(posedge clk) captured_keys<=keys;
    logic [31:0] tap_flags[0:TAPS-1];
    logic [31:0] merged;
    always_comb begin
        merged=0;
        for(integer t=0;t<TAPS;t=t+1) merged=merged|tap_flags[t];
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin pending<=0;ready<=0;end
        else if(clear) begin pending<=0;ready<=0;end
        else begin
            pending<={pending[0],capture};
            if(pending[1]) ready<=1;
            if(capture) ready<=0;
        end
    end
    always_ff @(posedge clk) begin
        if(pending[0]) begin
            for(integer t=0;t<TAPS;t=t+1) begin
                tap_flags[t]<=captured_keys[t*KEY_W+160+:32]&~32'd1;
                if(context_mismatch[t] || captured_keys[t*KEY_W+192+:64]!=captured_keys[192+:64] ||
                   (captured_keys[t*KEY_W+:64]!=captured_keys[0+:64] &&
                    !(captured_keys[t*KEY_W+256] && captured_keys[256] &&
                      captured_keys[t*KEY_W+64+:64]==captured_keys[64+:64] &&
                      captured_keys[t*KEY_W+128+:32]==captured_keys[128+:32])))
                    tap_flags[t]<=(captured_keys[t*KEY_W+160+:32]&~32'd1)|32'd2;
            end
        end
        if(pending[1]) flags<=merged==0 ? 32'd1 : merged;
    end
endmodule

`ifdef T510_SIM_FFT_MODEL
module t510_fengine_xfft_4096_sim_model (
    input  wire         aclk,
    input  wire         aresetn,
    input  wire [255:0] s_axis_config_tdata,
    input  wire         s_axis_config_tvalid,
    output wire         s_axis_config_tready,
    input  wire [255:0] s_axis_data_tdata,
    input  wire         s_axis_data_tvalid,
    output wire         s_axis_data_tready,
    input  wire         s_axis_data_tlast,
    output logic [255:0] m_axis_data_tdata,
    output logic [23:0]  m_axis_data_tuser,
    output logic         m_axis_data_tvalid,
    input  wire          m_axis_data_tready,
    output logic         m_axis_data_tlast,
    output logic [7:0]   m_axis_status_tdata,
    output logic         m_axis_status_tvalid,
    input  wire          m_axis_status_tready,
    output logic         event_frame_started,
    output logic         event_tlast_unexpected,
    output logic         event_tlast_missing,
    output logic         event_fft_overflow,
    output logic         event_status_channel_halt,
    output logic         event_data_in_channel_halt,
    output logic         event_data_out_channel_halt
);

    logic [11:0] bin_idx = 12'd0;
    // Simulation only. Buffer a full transform before unloading, including
    // across input bubbles; support simultaneous capture and unload.
    logic [255:0] model_data [0:8191];
    logic write_bank, read_bank;
    logic [11:0] unload_idx;
    wire data_output_ready = !m_axis_data_tvalid || m_axis_data_tready;
    wire status_output_ready = !m_axis_status_tvalid || m_axis_status_tready;

    // Simulation-only input readiness control. Delaying the input must not
    // invent a downstream output stall or alter its diagnostic counters.
    wire input_ready_enable = 1'b1;
    assign s_axis_config_tready = status_output_ready;
    assign s_axis_data_tready = data_output_ready && input_ready_enable;

    initial begin
        m_axis_data_tdata = 256'd0;
        m_axis_data_tuser = 24'd0;
        m_axis_data_tvalid = 1'b0;
        m_axis_data_tlast = 1'b0;
        m_axis_status_tdata = 8'd0;
        m_axis_status_tvalid = 1'b0;
        event_frame_started = 1'b0;
        event_tlast_unexpected = 1'b0;
        event_tlast_missing = 1'b0;
        event_fft_overflow = 1'b0;
        event_status_channel_halt = 1'b0;
        event_data_in_channel_halt = 1'b0;
        event_data_out_channel_halt = 1'b0;
    end

    function automatic [31:0] rotate_by_bin(
        input signed [15:0] i_value,
        input signed [15:0] q_value,
        input [11:0] bin
    );
        logic signed [15:0] out_i;
        logic signed [15:0] out_q;
        begin
            case (bin[1:0])
                2'd0: begin out_i = i_value;  out_q = q_value;  end
                2'd1: begin out_i = -q_value; out_q = i_value;  end
                2'd2: begin out_i = -i_value; out_q = -q_value; end
                default: begin out_i = q_value; out_q = -i_value; end
            endcase
            rotate_by_bin = {out_q[15:0], out_i[15:0]};
        end
    endfunction

    function automatic [255:0] model_fft_word(input [255:0] value, input [11:0] bin);
        integer lane;
        logic [255:0] out;
        logic signed [15:0] i_word;
        logic signed [15:0] q_word;
        begin
            out = 256'd0;
            for (lane = 0; lane < 8; lane = lane + 1) begin
                i_word = value[lane*32 +: 16];
                q_word = value[lane*32 + 16 +: 16];
                out[lane*32 +: 32] = rotate_by_bin(i_word, q_word, bin + lane[11:0]);
            end
            model_fft_word = out;
        end
    endfunction

    always @(posedge aclk) begin
        if (!aresetn) begin
            bin_idx <= 12'd0;
            write_bank<=0; read_bank<=0; unload_idx<=0;
            m_axis_data_tdata <= 256'd0;
            m_axis_data_tuser <= 24'd0;
            m_axis_data_tvalid <= 1'b0;
            m_axis_data_tlast <= 1'b0;
            m_axis_status_tdata <= 8'd0;
            m_axis_status_tvalid <= 1'b0;
            event_frame_started <= 1'b0;
            event_tlast_unexpected <= 1'b0;
            event_tlast_missing <= 1'b0;
            event_fft_overflow <= 1'b0;
            event_status_channel_halt <= 1'b0;
            event_data_in_channel_halt <= 1'b0;
            event_data_out_channel_halt <= 1'b0;
        end else begin
        event_frame_started <= 1'b0;
        event_tlast_unexpected <= 1'b0;
        event_tlast_missing <= 1'b0;
        event_fft_overflow <= 1'b0;
        event_status_channel_halt <= !status_output_ready;
        event_data_in_channel_halt <= 1'b0;
        event_data_out_channel_halt <= !data_output_ready;

        if (status_output_ready) begin
            m_axis_status_tvalid <= 1'b0;
            if (s_axis_config_tvalid) begin
                m_axis_status_tdata <= s_axis_config_tdata[7:0];
                m_axis_status_tvalid <= 1'b1;
            end
        end

        if (data_output_ready) begin
            m_axis_data_tvalid <= 1'b0;
            m_axis_data_tlast <= 1'b0;
            if (read_bank != write_bank) begin
                m_axis_data_tdata <= model_data[{read_bank,unload_idx}];
                m_axis_data_tuser <= {12'd0,unload_idx};
                m_axis_data_tvalid <= 1'b1;
                m_axis_data_tlast <= (unload_idx == 12'd4095);
                unload_idx <= unload_idx+1'b1;
                if (&unload_idx) read_bank<=~read_bank;
            end
            if (s_axis_data_tvalid && s_axis_data_tready) begin
                model_data[{write_bank,bin_idx}] <= model_fft_word(s_axis_data_tdata, bin_idx);
                if (&bin_idx) write_bank<=~write_bank;
                event_frame_started <= (bin_idx == 12'd0);
                if (s_axis_data_tlast != (bin_idx == 12'd4095)) begin
                    event_tlast_unexpected <= s_axis_data_tlast;
                    event_tlast_missing <= !s_axis_data_tlast && (bin_idx == 12'd4095);
                end
                bin_idx <= (bin_idx == 12'd4095) ? 12'd0 : (bin_idx + 12'd1);
            end
        end
        end
    end
endmodule
`endif

module t510_fengine_xfft_4096_8lane_streaming (
    input  wire         aclk,
    input  wire         aresetn,
    input  wire [255:0] s_axis_config_tdata,
    input  wire         s_axis_config_tvalid,
    output wire         s_axis_config_tready,
    input  wire [255:0] s_axis_data_tdata,
    input  wire         s_axis_data_tvalid,
    output wire         s_axis_data_tready,
    input  wire         s_axis_data_tlast,
    output wire [255:0] m_axis_data_tdata,
    output wire [23:0]  m_axis_data_tuser,
    output wire         m_axis_data_tvalid,
    input  wire         m_axis_data_tready,
    output wire         m_axis_data_tlast,
    output wire [7:0]   m_axis_status_tdata,
    output wire         m_axis_status_tvalid,
    input  wire         m_axis_status_tready,
    output wire         event_frame_started,
    output wire         event_tlast_unexpected,
    output wire         event_tlast_missing,
    output wire         event_fft_overflow,
    output wire         event_status_channel_halt,
    output wire         event_data_in_channel_halt,
    output wire         event_data_out_channel_halt,
    output wire [7:0]   config_done_debug,
    output wire [7:0]   config_ready_debug
);

    wire [7:0]  lane_cfg_tready;
    wire [7:0]  lane_data_tready;
    wire [7:0]  lane_data_tvalid;
    wire [7:0]  lane_data_tlast;
    wire [7:0]  lane_status_tvalid;
    wire [63:0] lane_status_tdata;
    wire [7:0]  lane_frame_started;
    wire [7:0]  lane_tlast_unexpected;
    wire [7:0]  lane_tlast_missing;
    wire [7:0]  lane_fft_overflow;
    wire [7:0]  lane_data_in_halt;
    wire [7:0]  lane_m_axis_tvalid;
    wire [7:0]  lane_m_axis_tlast;
    wire [191:0] lane_m_axis_tuser;
    wire [7:0]  lane_m_axis_ovflo;
    logic [7:0] lane_cfg_done = 8'd0;
    logic       lane_cfg_seen_valid = 1'b0;
    wire [7:0] lane_cfg_tvalid;
    wire [7:0] lane_cfg_fire;
    wire [7:0] lane_cfg_done_next;
    wire [7:0] lane_aresetn;
    // Register the release barrier too: a combinational eight-lane reduction
    // must not sit on every steady-state READY/VALID path.
    logic all_lanes_released;
    always_ff @(posedge aclk or negedge aresetn)
        if(!aresetn) all_lanes_released<=0;
        else all_lanes_released<=&lane_aresetn;
    wire       lane_cfg_new_transaction = s_axis_config_tvalid && !lane_cfg_seen_valid;
    wire [7:0] lane_cfg_done_base = lane_cfg_new_transaction ? 8'd0 : lane_cfg_done;
    wire all_lane_data_valid = &lane_m_axis_tvalid;
    wire all_lane_status_valid = &lane_status_tvalid;

    assign lane_cfg_tvalid = {8{s_axis_config_tvalid && all_lanes_released}} & ~lane_cfg_done_base;
    assign lane_cfg_fire = lane_cfg_tvalid & lane_cfg_tready;
    assign lane_cfg_done_next = lane_cfg_done_base | lane_cfg_fire;
    assign s_axis_config_tready = all_lanes_released && s_axis_config_tvalid && (&lane_cfg_done_next);
    assign config_done_debug = lane_cfg_done_next;
    assign config_ready_debug = lane_cfg_tready;
    assign s_axis_data_tready = all_lanes_released && (&lane_data_tready);
    assign lane_data_tvalid = {8{s_axis_data_tvalid && s_axis_data_tready}};
    assign lane_data_tlast = {8{s_axis_data_tlast}};

    always_ff @(posedge aclk) begin
        if (!all_lanes_released) begin
            lane_cfg_seen_valid <= 1'b0;
            lane_cfg_done <= 8'd0;
        end else if (!s_axis_config_tvalid) begin
            lane_cfg_seen_valid <= 1'b0;
        end else begin
            lane_cfg_seen_valid <= 1'b1;
            lane_cfg_done <= lane_cfg_done_next;
        end
    end

`ifdef T510_SIM_FAST_IP_CLOCK
    // Testbench-only: omit redundant vendor-model clocks while its reset is
    // held low during coefficient writes. Hardware always uses the real aclk.
    // The bench changes this only at a falling edge and supplies >=16 reset
    // clocks both before pausing and after resuming.
    logic sim_clock_enable = 1'b1;
    wire lane_aclk = aclk && sim_clock_enable;
    integer sim_reset_edges=0;
    always @(posedge lane_aclk)
        if (!aresetn) sim_reset_edges=sim_reset_edges+1;
        else sim_reset_edges=0;
    always @(negedge sim_clock_enable)
        if (aclk !== 1'b0 || aresetn !== 1'b0 || sim_reset_edges < 16)
            $fatal(1,"XFFT simulation pause requires a falling edge and 16 reset clocks");
    always @(posedge sim_clock_enable) begin
        if (aclk !== 1'b0) $fatal(1,"XFFT simulation resume must occur at a falling edge");
        sim_reset_edges=0;
    end
    always @(posedge aresetn)
        if (!sim_clock_enable || sim_reset_edges < 16)
            $fatal(1,"XFFT reset release requires a running clock and 16 reset edges");
    always @(negedge aclk)
        if (!sim_clock_enable && aresetn !== 1'b0)
            $fatal(1,"real XFFT simulation clock may pause only in reset");
`endif
    genvar lane;
    generate
        for (lane = 0; lane < 8; lane = lane + 1) begin : gen_lane_xfft
            // Asynchronous assertion, two-clock synchronous release. Keep
            // eight local final drivers rather than one device-wide reset
            // net reaching every XFFT BRAM. Handshakes wait for all lanes.
            (* ASYNC_REG="TRUE" *) logic reset_release_meta;
            (* ASYNC_REG="TRUE", DONT_TOUCH="true" *) logic local_aresetn;
            always_ff @(posedge aclk or negedge aresetn) begin
                if(!aresetn) begin reset_release_meta<=0;local_aresetn<=0;end
                else begin reset_release_meta<=1;local_aresetn<=reset_release_meta;end
            end
            assign lane_aresetn[lane]=local_aresetn;
            wire [11:0] lane_scale_schedule =
                s_axis_config_tdata[(8 + lane*12) +: 12];
            wire [15:0] lane_config_tdata = {
                3'd0,
                lane_scale_schedule,
                s_axis_config_tdata[lane]
            };
            wire [23:0] lane_tuser;

            t510_fengine_xfft_4096_lane u_lane_xfft (
`ifdef T510_SIM_FAST_IP_CLOCK
                .aclk(lane_aclk),
`else
                .aclk(aclk),
`endif
                .aresetn(local_aresetn),
                .s_axis_config_tdata(lane_config_tdata),
                .s_axis_config_tvalid(lane_cfg_tvalid[lane]),
                .s_axis_config_tready(lane_cfg_tready[lane]),
                .s_axis_data_tdata(s_axis_data_tdata[lane*32 +: 32]),
                .s_axis_data_tvalid(lane_data_tvalid[lane]),
                .s_axis_data_tready(lane_data_tready[lane]),
                .s_axis_data_tlast(lane_data_tlast[lane]),
                .m_axis_data_tdata(m_axis_data_tdata[lane*32 +: 32]),
                .m_axis_data_tuser(lane_tuser),
                .m_axis_data_tvalid(lane_m_axis_tvalid[lane]),
                .m_axis_data_tlast(lane_m_axis_tlast[lane]),
                .m_axis_status_tdata(lane_status_tdata[lane*8 +: 8]),
                .m_axis_status_tvalid(lane_status_tvalid[lane]),
                .event_frame_started(lane_frame_started[lane]),
                .event_tlast_unexpected(lane_tlast_unexpected[lane]),
                .event_tlast_missing(lane_tlast_missing[lane]),
                .event_fft_overflow(lane_fft_overflow[lane]),
                .event_data_in_channel_halt(lane_data_in_halt[lane])
            );

            assign lane_m_axis_tuser[lane*24 +: 24] = lane_tuser;
            assign lane_m_axis_ovflo[lane] = lane_tuser[16];
        end
    endgenerate

    assign m_axis_data_tvalid = all_lanes_released && all_lane_data_valid;
    assign m_axis_data_tlast = lane_m_axis_tlast[0] && (&lane_m_axis_tlast);
    assign m_axis_data_tuser = {
        lane_m_axis_ovflo,
        4'd0,
        lane_m_axis_tuser[11:0]
    };
    assign m_axis_status_tvalid = all_lanes_released && all_lane_status_valid;
    assign m_axis_status_tdata = {
        lane_status_tdata[7*8 +: 8],
        lane_status_tdata[6*8 +: 8],
        lane_status_tdata[5*8 +: 8],
        lane_status_tdata[4*8 +: 8],
        lane_status_tdata[3*8 +: 8],
        lane_status_tdata[2*8 +: 8],
        lane_status_tdata[1*8 +: 8],
        lane_status_tdata[0*8 +: 8]
    };
    assign event_frame_started = lane_frame_started[0];
    assign event_tlast_unexpected = |lane_tlast_unexpected;
    assign event_tlast_missing = |lane_tlast_missing;
    assign event_fft_overflow = |lane_fft_overflow;
    // Realtime XFFT lanes have no output/status TREADY ports.  Capacity is
    // reserved before a frame enters the XFFT, so these wrapper-level events
    // are assertions that the surrounding elastic storage stayed available.
    assign event_status_channel_halt = m_axis_status_tvalid && !m_axis_status_tready;
    assign event_data_in_channel_halt = |lane_data_in_halt;
    assign event_data_out_channel_halt = m_axis_data_tvalid && !m_axis_data_tready;

endmodule

// Fixed 8-tap PFB multiplier pipeline and streaming channelizer.
module t510_pfb_mult_16x18_pipe2 (
    input  wire                clk,
    input  wire                rst_n,
    input  wire                ce,
    input  wire signed [15:0]  sample,
    input  wire signed [17:0]  coeff,
    output wire signed [35:0]  product
);

    wire [29:0] dsp_a = {{14{sample[15]}}, sample};
    wire [47:0] dsp_p;

    DSP48E2 #(
        .ACASCREG(1),
        .ADREG(0),
        .ALUMODEREG(0),
        .AREG(1),
        .BCASCREG(1),
        .BREG(1),
        .CARRYINREG(0),
        .CARRYINSELREG(0),
        .CREG(0),
        .DREG(0),
        .INMODEREG(0),
        .MREG(0),
        .OPMODEREG(0),
        .PREG(1),
        .USE_MULT("MULTIPLY"),
        .USE_SIMD("ONE48")
    ) u_dsp48e2 (
        .ACOUT(),
        .BCOUT(),
        .CARRYCASCOUT(),
        .CARRYOUT(),
        .MULTSIGNOUT(),
        .OVERFLOW(),
        .P(dsp_p),
        .PATTERNBDETECT(),
        .PATTERNDETECT(),
        .PCOUT(),
        .UNDERFLOW(),
        .XOROUT(),
        .A(dsp_a),
        .ACIN(30'd0),
        .ALUMODE(4'b0000),
        .B(coeff),
        .BCIN(18'd0),
        .C(48'd0),
        .CARRYCASCIN(1'b0),
        .CARRYIN(1'b0),
        .CARRYINSEL(3'b000),
        .CEA1(ce),
        .CEA2(ce),
        .CEAD(1'b0),
        .CEALUMODE(1'b0),
        .CEB1(ce),
        .CEB2(ce),
        .CEC(1'b0),
        .CECARRYIN(1'b0),
        .CECTRL(1'b0),
        .CED(1'b0),
        .CEINMODE(1'b0),
        .CEM(1'b0),
        .CEP(ce),
        .CLK(clk),
        .D(27'd0),
        .INMODE(5'b00000),
        .MULTSIGNIN(1'b0),
        .OPMODE(9'b000000101),
        .PCIN(48'd0),
        // Data is qualified by the explicitly reset valid pipeline.  Keeping
        // the DSP data registers out of reset removes a CMAC-domain reset tree
        // from every PFB multiplier without exposing unqualified samples.
        .RSTA(1'b0),
        .RSTALLCARRYIN(1'b0),
        .RSTALUMODE(1'b0),
        .RSTB(1'b0),
        .RSTC(1'b0),
        .RSTCTRL(1'b0),
        .RSTD(1'b0),
        .RSTINMODE(1'b0),
        .RSTM(1'b0),
        .RSTP(1'b0)
    );

    assign product = dsp_p[35:0];

endmodule

// One completed FIR mask per transform. S5 precedes the FFT input credit
// queue; the last S5 sample is known before the first real XFFT output.
// Realtime output cannot stall. Never backpressure it on a metadata fault.
module feng_spectrum_quality (
    input wire clk, rst_n, clear,
    input wire fir_valid, fir_last,
    input wire [15:0] component_clip,
    input wire fft_valid, fft_last,
    input wire [7:0] fft_overflow,
    output wire [15:0] masks,
    output logic fault
);
    logic [7:0] hit, accumulated;
    logic valid_q, last_q;
    // Match the 16-entry frame metadata store. No reset on payload RAM.
    (* ram_style="distributed" *) logic [7:0] completed [0:15];
    logic [4:0] wr, rd;
    wire empty = wr == rd;
    wire full = wr == {~rd[4],rd[3:0]};
    wire push = valid_q && last_q;
    wire pop = fft_valid && fft_last;
    assign masks = {fft_overflow,completed[rd[3:0]]};
    always_ff @(posedge clk) begin
        for(integer i=0;i<8;i=i+1) hit[i] <= |component_clip[2*i+:2];
        last_q <= fir_last;
        if(push) completed[wr[3:0]] <= accumulated | hit;
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            valid_q<=0; accumulated<=0; wr<=0; rd<=0; fault<=0;
        end else if(clear) begin
            valid_q<=0; accumulated<=0; wr<=0; rd<=0; fault<=0;
        end else begin
            valid_q<=fir_valid;
            if(valid_q) accumulated <= last_q ? 8'd0 : accumulated | hit;
            if(push) wr<=wr+1'b1;
            if(pop) rd<=rd+1'b1;
            if((fft_valid && empty) || (push && full && !pop)) fault<=1;
        end
    end
endmodule

module feng_channelizer_4096_streaming #(
    parameter integer DATA_W = 1024,
    parameter integer NINPUT = 8,
    parameter integer NCHAN  = 4096,
    parameter integer EXTRA_W = 1344
) (
    input  wire                 clk,
    input  wire                 rst_n,
    input  wire                 enable,
    input  wire                 clear,
    input  wire [15:0]          cfg_taps,
    input  wire [15:0]          cfg_fft_shift,
    input wire [NINPUT*17-1:0] cfg_gain,
    output logic [NINPUT*32-1:0] gain_clip_counts,
    input  wire [31:0]          cfg_chan0,
    input  wire [15:0]          cfg_chan_count,
    input  wire [15:0]          cfg_time_count,
    input  wire                 coeff_load_start,
    input  wire                 coeff_commit,
    input  wire                 coeff_abort,
    input  wire                 coeff_write,
    input  wire [3:0]           coeff_requested_taps,
    input  wire [14:0]          coeff_index,
    input  wire signed [17:0]   coeff_data,
    input  wire [31:0]          coeff_id,
    output wire [31:0]          coeff_status,
    output logic [31:0]         coeff_loaded_count,
    output logic [31:0]         coeff_active_id,
    output logic [31:0]         coeff_active_checksum,
    output logic [31:0]         coeff_error_count,
    input wire [EXTRA_W-1:0] s_axis_extra,
    output wire [EXTRA_W-1:0] m_axis_extra,
    output wire [17:0] m_axis_quality,
    input wire integrity_new_observation,
    input wire [15:0] integrity_frame_stride,
    output wire [511:0] integrity_fft_record,integrity_pack_record,
    input wire correction_cfg_clk, correction_coeff_write, correction_coeff_bank,
    input wire [15:0] correction_coeff_index,
    input wire [17:0] correction_coeff_data,
    input wire correction_request,
    input wire [63:0] correction_id,
    output wire correction_ack,
    output wire [63:0] correction_effective_sample0,
    output wire [255:0] correction_clip_counts,
    input  wire [DATA_W-1:0]    s_axis_tdata,
    input  wire [63:0]          s_axis_sample0,
    input  wire                 s_axis_tvalid,
    output wire                 s_axis_tready,
    output wire [DATA_W-1:0]    m_axis_tdata,
    output wire [63:0]          m_axis_sample0,
    output wire                 m_axis_tvalid,
    input  wire                 m_axis_tready,
    output wire [31:0]          status,
    output logic [31:0]         frame_count,
    output logic [31:0]         overflow_count,
    output logic [31:0]         data_halt_count,
    output logic [31:0]         xfft_event_count,
    output logic [31:0]         tile_overflow_count,
    output logic [31:0]         xfft_tlast_unexpected_count,
    output logic [31:0]         xfft_tlast_missing_count,
    output logic [31:0]         xfft_fft_overflow_count,
    output logic [31:0]         xfft_data_out_halt_count,
    output logic [31:0]         xfft_status_halt_count,
    output logic [31:0]         capture_backpressure_count,
    output logic [31:0]         frame_sample0_overflow_count,
    output wire [31:0]          input_fifo_level,
    input  wire [31:0]          output_fifo_level,
    output logic [31:0]         peak_chan,
    output logic [31:0]         peak_power,
    output wire [31:0]          packet_chan0,
    output wire [15:0]          packet_chan_count,
    output wire [15:0]          packet_time_count
);

    localparam integer META_W=EXTRA_W+64;
    localparam integer KEY_W=EXTRA_W==1856 ? 609 : 257;
    function automatic [KEY_W-1:0] window_key(input [EXTRA_W-1:0] extra);
        reg [1855:0] padded;
        reg [608:0] full_key;
        begin
            padded=0;padded[EXTRA_W-1:0]=extra;
            full_key={padded[1824+:32],padded[1344+:320],extra[1280],extra[447:384],extra[255:192],extra[127:0]};
            window_key=full_key[KEY_W-1:0];
        end
    endfunction
    localparam integer CELL_W = NINPUT * 32;
    localparam integer PFB_TAPS = 8;
    localparam integer PFB_COEFF_COUNT = NCHAN * PFB_TAPS;
    localparam integer CELLS_PER_BEAT = DATA_W / CELL_W;
    localparam integer PACK_IDX_W = (CELLS_PER_BEAT <= 1) ? 1 : $clog2(CELLS_PER_BEAT);
    localparam integer FRAME_FIFO_DEPTH = 16;
    localparam integer FRAME_FIFO_AW = 4;
    localparam [FRAME_FIFO_AW:0] FRAME_FIFO_DEPTH_COUNT = FRAME_FIFO_DEPTH;
    localparam [FRAME_FIFO_AW:0] FRAME_FIFO_ZERO_COUNT = {(FRAME_FIFO_AW+1){1'b0}};
    localparam integer OUTPUT_FIFO_DEPTH = 4096;
    localparam integer OUTPUT_BEATS_PER_FRAME = NCHAN / CELLS_PER_BEAT;
    localparam integer OUTPUT_FIFO_HEADROOM = 64;
    localparam integer OUTPUT_RESERVATION_LIMIT =
        OUTPUT_FIFO_DEPTH - OUTPUT_BEATS_PER_FRAME - OUTPUT_FIFO_HEADROOM;

    logic [3:0] xfft_reset_count;
    wire xfft_reset_active = (xfft_reset_count != 4'd0);
    // A scheduled observation can clear the science pipeline at the target
    // PPS and intentionally wait until first_sample0 before enabling SPEC.
    // Keep the realtime XFFT lanes in reset throughout that disabled window,
    // matching the reset-to-enable ordering of the proven immediate-start
    // path.  A clear while enabled still receives the existing 15-clock reset
    // stretch from xfft_reset_count.
    wire xfft_aresetn = rst_n && enable && !xfft_reset_active;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n || clear) begin
            xfft_reset_count <= 4'hf;
        end else if (xfft_reset_count != 4'd0) begin
            xfft_reset_count <= xfft_reset_count - 4'd1;
        end
    end

    wire [DATA_W-1:0] fill_word;
    wire [EXTRA_W-1:0] fill_frame_extra;
    wire [EXTRA_W-1:0] prefetch_extra;
    logic [EXTRA_W-1:0] feed_extra_payload;
    wire [EXTRA_W-1:0] feed_extra;
    wire [31:0] feed_window_flags;
    wire feed_metadata_ready;
    assign feed_extra={feed_extra_payload[EXTRA_W-1:256],feed_window_flags,feed_extra_payload[223:0]};
    logic [EXTRA_W-1:0] output_extra;
    wire [63:0]       fill_frame_sample0;
    logic [PACK_IDX_W-1:0] fill_subidx;
    logic              fill_word_valid;
    wire [DATA_W-1:0] prefetch_word;
    wire [63:0]       prefetch_sample0;
    wire prefetch_word_valid;
    logic prefetch_word_valid_next;
    feng_prefetch_payload #(.WIDTH(DATA_W+META_W)) u_prefetch_payload (
        .clk(clk),.rst_n(rst_n),.next_valid(prefetch_word_valid_next),.valid(prefetch_word_valid),
        .input_data({s_axis_extra,s_axis_sample0,s_axis_tdata}),
        .data({prefetch_extra,prefetch_sample0,prefetch_word})
    );
    logic [2:0]        fill_buf;
    logic [11:0]       fill_bin_idx;
    logic fill_final_cell, fill_final_word, fill_first_cell;
    logic [3:0]        valid_frame_count;
    wire [2:0]        win_buf [0:PFB_TAPS-1];
    wire [23:0] window_pointers;
    wire window_commit_pending;
    logic [2:0]        new_frame_buf;
    logic              new_frame_ready;
    logic              shift_pending;
    wire [META_W-1:0] window_metadata_read;
    wire [PFB_TAPS*KEY_W-1:0] window_keys;
    wire [PFB_TAPS*3-1:0] window_metadata_address;
    genvar metadata_tap;
    generate for(metadata_tap=0;metadata_tap<PFB_TAPS;metadata_tap=metadata_tap+1) begin: window_address
        assign win_buf[metadata_tap]=window_pointers[metadata_tap*3+:3];
        assign window_metadata_address[metadata_tap*3+:3]=win_buf[metadata_tap];
    end endgenerate


    logic              feed_active;
    logic [12:0]       feed_read_addr;
    logic [63:0]       feed_sample0;
    (* max_fanout = 64 *) logic read_cmd_valid;
    (* max_fanout = 64 *) logic [11:0] read_cmd_idx;
    logic              read_valid;
    logic [11:0]       read_idx;
    logic              read_dout_valid;
    logic [11:0]       read_dout_idx;
    localparam integer PFB_COMPONENTS = NINPUT * 2;
    logic              pfb_r0_valid;
    logic [11:0]       pfb_r0_idx;
    logic [CELL_W-1:0] pfb_r0_dout [0:PFB_TAPS-1];
    logic signed [17:0] pfb_r0_coeff [0:PFB_TAPS-1];
    logic              pfb_s0_valid;
    logic              pfb_mul_valid;
    logic              pfb_s1_valid;
    logic              pfb_s2_valid;
    logic              pfb_s3_valid;
    logic              pfb_s4_valid;
    logic pfb_gain0_valid, pfb_gain1_valid;
    logic [11:0] pfb_gain0_idx, pfb_gain1_idx;
    logic              pfb_gain_valid;
    logic [11:0]       pfb_gain_idx;
    wire signed [56:0] pfb_gain_product [0:PFB_COMPONENTS-1];
    logic              pfb_s5_valid;
    logic              pfb_s6_valid;
    logic [11:0]       pfb_s0_idx;
    logic [11:0]       pfb_mul_idx;
    logic [11:0]       pfb_s1_idx;
    logic [11:0]       pfb_s2_idx;
    logic [11:0]       pfb_s3_idx;
    logic [11:0]       pfb_s4_idx;
    logic [11:0]       pfb_s5_idx;
    logic [11:0]       pfb_s6_idx;
    logic [CELL_W-1:0] pfb_s0_data [0:PFB_TAPS-1];
    logic signed [17:0] pfb_s0_coeff [0:PFB_TAPS-1];
    wire signed [35:0] pfb_s1_prod [0:PFB_COMPONENTS-1][0:PFB_TAPS-1];
    logic signed [36:0] pfb_s2_pair [0:PFB_COMPONENTS-1][0:3];
    logic signed [37:0] pfb_s3_quad [0:PFB_COMPONENTS-1][0:1];
    logic signed [38:0] pfb_s4_acc [0:PFB_COMPONENTS-1];
    logic [29:0]       pfb_s5_magnitude [0:PFB_COMPONENTS-1];
    logic              pfb_s5_negative [0:PFB_COMPONENTS-1];
    logic [CELL_W-1:0] pfb_s6_cell;
    wire [12:0]       reserved_output_beats;
    wire              output_capacity_available;

    wire [CELL_W-1:0] fill_cell = fill_word[fill_subidx*CELL_W +: CELL_W];
    wire input_word_fire = s_axis_tvalid && s_axis_tready;
    // The oldest RAM is reused while its previous frame is being read.  The
    // real XFFT can hold TREADY low while the input pipeline fills; read issue
    // then stalls, but ingress must not overwrite an unread RAM location.
    // Count actual RAM read commands, not speculative feed addresses.  Waiting
    // until the following clock also avoids same-address read/write collisions.
    logic [12:0] frame_read_count;
    logic [12:0] fill_read_credit;
    wire fill_cell_allowed = !window_commit_pending && ((valid_frame_count < 4'd8) ||
                             (fill_read_credit != 0));
    wire fill_cell_fire = fill_word_valid && fill_cell_allowed;
    wire fill_last_cell = (fill_subidx == (CELLS_PER_BEAT - 1));
    wire fill_last_frame_cell = fill_word_valid && fill_final_cell;
    feng_fill_word_payload #(.DATA_W(DATA_W)) u_fill_payload(
        .clk(clk),.word_valid(fill_word_valid),.cell_fire(fill_cell_fire),
        .last_cell(fill_last_cell),.last_frame_cell(fill_last_frame_cell),
        .prefetch_valid(prefetch_word_valid),.input_data(s_axis_tdata),
        .prefetch_data(prefetch_word),.word_data(fill_word));
    // Do not prefetch across the 4096-cell frame boundary.  The next frame can
    // require a different backing buffer, and that ownership change is made
    // only when the current frame's final cell is committed.
    wire fill_last_word_of_frame =
        fill_word_valid && fill_final_word;
    wire input_buffer_available =
        (valid_frame_count < 4'd8) ||
        feed_active ||
        shift_pending;

    logic [255:0] xfft_config_tdata;
    logic         xfft_config_tvalid;
    wire          xfft_config_tready;
    logic         xfft_configured;
    wire [11:0]  xfft_scale_schedule = cfg_fft_shift[11:0];

    logic [CELL_W-1:0] frame_dout [0:PFB_TAPS-1];

    logic signed [17:0] coeff_dout [0:1][0:PFB_TAPS-1];
    logic       active_bank;
    logic       shadow_bank;
    logic       coeff_loading;
    logic       coeff_shadow_full;
    logic       coeff_load_sequence_error;
    logic       coeff_active_valid;
    logic       coeff_commit_pending;
    logic       coeff_command_error;
    logic [3:0] coeff_active_taps;
    logic [31:0] coeff_shadow_checksum;
    logic [31:0] coeff_shadow_id;
    wire [2:0] coeff_write_tap = coeff_index[14:12];
    wire [11:0] coeff_write_phase = coeff_index[11:0];
    wire coeff_write_accept = coeff_write && coeff_loading &&
                              (coeff_requested_taps == 4'd8) &&
                              (coeff_loaded_count < PFB_COEFF_COUNT) &&
                              (coeff_index == coeff_loaded_count[14:0]);

    wire config_valid =
        (DATA_W >= CELL_W) &&
        ((DATA_W % CELL_W) == 0) &&
        (CELLS_PER_BEAT == 4) &&
        (NINPUT == 8) &&
        (NCHAN == 4096) &&
        (cfg_taps == 16'd8) &&
        coeff_active_valid &&
        (coeff_active_taps == 4'd8) &&
        (cfg_chan0 == 32'd0) &&
        (cfg_chan_count == 16'd256) &&
        (cfg_time_count == 16'd1);
    wire science_valid = config_valid && xfft_configured;

    // current needs one 1024-bit word every four PFB clocks.  Keep one word
    // active while a second word is prefetched, so the serializer can switch
    // words without the former fifth (load-only) cycle.
    assign s_axis_tready = enable && config_valid && xfft_configured &&
                           !prefetch_word_valid && !window_commit_pending && input_buffer_available &&
                           (!fill_word_valid || fill_cell_allowed) &&
                           !new_frame_ready && !fill_last_word_of_frame;

    wire [255:0] xfft_raw_data;
    wire [23:0] xfft_raw_user; // [23:16] are the eight per-transform OVFLO bits
    wire xfft_raw_valid, xfft_raw_last;
    // Extend only the local arithmetic pipeline. No wider frame or CDC FIFO.
    localparam integer ROT_SIDE_W = META_W + 16;
    wire [ROT_SIDE_W-1:0] rotated_side;
    wire [15:0] frame_masks;
    wire quality_fault;
    logic structural_fault;
    logic [17:0] output_quality;
    assign m_axis_quality = output_quality;
    wire [11:0] rotated_bin;
    wire [255:0] xfft_m_axis_tdata;
    wire [23:0]  xfft_m_axis_tuser;
    wire         xfft_m_axis_tvalid;
    wire         xfft_m_axis_tready;
    wire         xfft_m_axis_tlast;
    wire [7:0]   xfft_m_axis_status_tdata;
    wire         xfft_m_axis_status_tvalid;
    wire         xfft_m_axis_status_tready;
    wire         xfft_s_axis_tvalid;
    wire         xfft_s_axis_tready;
    wire         xfft_s_axis_tlast;
    wire         xfft_event_frame_started;
    wire         xfft_event_tlast_unexpected;
    wire         xfft_event_tlast_missing;
    wire         xfft_event_fft_overflow;
    wire         xfft_event_status_channel_halt;
    wire         xfft_event_data_in_channel_halt;
    wire         xfft_event_data_out_channel_halt;
    wire [7:0]   xfft_config_done_debug;
    wire [7:0]   xfft_config_ready_debug;

    logic [31:0] pack_correction_flags;
    logic [DATA_W-1:0] pack_word;
    logic [DATA_W-1:0] pack_word_next;
    logic [PACK_IDX_W-1:0] pack_subidx;
    logic [DATA_W-1:0] output_word;
    logic [63:0]       output_sample0;
    logic              output_valid;
    logic [31:0]       packet_chan0_reg;

    wire [11:0] xfft_bin = xfft_m_axis_tuser[11:0];
    wire [PACK_IDX_W-1:0] pack_slot = xfft_bin[PACK_IDX_W-1:0];
    wire output_fire = output_valid && m_axis_tready;
    // Realtime XFFT output cannot be throttled.  A complete frame is reserved
    // in the existing 4096-beat output CDC FIFO before feed starts, so the
    // packer is guaranteed to hand off every fourth cell without a stall.
    assign xfft_m_axis_tready = 1'b1;
    assign xfft_m_axis_status_tready = 1'b1;
    wire xfft_output_fire = xfft_m_axis_tvalid;
    wire xfft_q_empty;
    wire pfb_pipe_advance=1'b1;
    wire xfft_data_valid,read_credit;
    wire [CELL_W-1:0] xfft_data;
    wire [11:0] xfft_data_idx;
    wire xfft_q_push=pfb_s6_valid;
    wire read_issue=feed_active && read_credit && (feed_read_addr<13'd4096);
    wire feed_last_read_issue = read_issue && (feed_read_addr == 13'd4095);
    assign xfft_s_axis_tvalid = enable && config_valid && xfft_configured && xfft_data_valid;
    assign xfft_s_axis_tlast = (xfft_data_idx == 12'd4095);
    wire xfft_input_fire = xfft_s_axis_tvalid && xfft_s_axis_tready;
    wire xfft_q_pop = xfft_input_fire;
    assign xfft_q_empty=!xfft_data_valid;
    feng_pipeline_credit_queue #(.WIDTH(CELL_W+12),.DEPTH(32)) u_fft_input_credit(
        .clk(clk),.rst_n(rst_n),.clear(clear || !enable || !config_valid),
        .issue(read_issue),.issue_ready(read_credit),.enqueue(xfft_q_push),
        .input_data({pfb_s6_idx,pfb_s6_cell}),.output_data({xfft_data_idx,xfft_data}),
        .valid(xfft_data_valid),.ready(xfft_s_axis_tvalid && xfft_s_axis_tready));
    wire feed_done = xfft_input_fire && (xfft_data_idx == 12'd4095);
    wire window_advance=(feed_done && new_frame_ready) ||
        (fill_cell_fire && fill_last_frame_cell && valid_frame_count==8 && shift_pending);
    feng_ring_window_pointers u_window_pointers(
        .clk(clk),.rst_n(rst_n),.clear(clear || !enable || !config_valid),
        .advance(window_advance),.pointers(window_pointers),.pending(window_commit_pending));
`ifndef SYNTHESIS
    always @(posedge clk)if(rst_n && !clear && enable && config_valid)begin
        if(feed_done && new_frame_ready && new_frame_buf!=win_buf[0])
            $fatal(1,"PFB frame buffers no longer cyclic at queued window advance");
        if(fill_cell_fire && fill_last_frame_cell && valid_frame_count==8 && shift_pending && fill_buf!=win_buf[0])
            $fatal(1,"PFB frame buffers no longer cyclic at delayed window advance");
    end
`endif
    wire pfb_pipe_busy = read_cmd_valid ||
                         read_valid ||
                         read_dout_valid ||
                         pfb_r0_valid ||
                         pfb_s0_valid ||
                         pfb_mul_valid ||
                         pfb_s1_valid ||
                         pfb_s2_valid ||
                         pfb_s3_valid ||
                         pfb_s4_valid || pfb_gain0_valid || pfb_gain1_valid || pfb_gain_valid ||
                         pfb_s5_valid ||
                         pfb_s6_valid;
    wire start_feed = enable && config_valid && xfft_configured &&
                      !feed_active && !pfb_pipe_busy && !xfft_data_valid &&
                      !new_frame_ready && !shift_pending && !window_commit_pending &&
                      output_capacity_available &&
                      (valid_frame_count == 4'd8);
    wire pack_first_cell = (pack_slot == {PACK_IDX_W{1'b0}});
    wire pack_last_cell = (pack_slot == (CELLS_PER_BEAT - 1));
    wire pack_slot_mismatch = xfft_output_fire && (pack_slot != pack_subidx);

    logic [FRAME_FIFO_AW-1:0] frame_fifo_wr_ptr;
    logic [FRAME_FIFO_AW-1:0] frame_fifo_rd_ptr;
    logic [FRAME_FIFO_AW:0]   frame_fifo_count;
    wire frame_fifo_empty = (frame_fifo_count == FRAME_FIFO_ZERO_COUNT);
    wire frame_fifo_full = (frame_fifo_count == FRAME_FIFO_DEPTH_COUNT);
    wire frame_sample0_enqueue = xfft_input_fire && (xfft_data_idx == 12'd0);
    wire frame_sample0_dequeue = xfft_raw_valid && xfft_raw_last;
    wire frame_sample0_push = frame_sample0_enqueue && (!frame_fifo_full || frame_sample0_dequeue);
    wire frame_sample0_pop = frame_sample0_dequeue && !frame_fifo_empty;
    wire [META_W-1:0] frame_metadata_read;
    feng_frame_metadata_store #(.WIDTH(META_W),.ADDR_W(FRAME_FIFO_AW)) u_frame_metadata (
        .clk(clk),.rst_n(rst_n),.clear(clear || !enable),
        .wr_en(frame_sample0_push),.wr_addr(frame_fifo_wr_ptr),
        .wr_data({feed_extra,feed_sample0}),.rd_addr(frame_fifo_rd_ptr),.rd_data(frame_metadata_read)
    );
    wire [63:0] current_output_frame_sample0 =
        !frame_fifo_empty ? frame_metadata_read[63:0] : feed_sample0;
    wire [EXTRA_W-1:0] current_output_frame_extra = !frame_fifo_empty ? frame_metadata_read[META_W-1:64] : feed_extra;
    wire fft_integrity_invalid,fft_integrity_fault,pack_integrity_invalid,pack_integrity_fault;
    wire [63:0] fft_receive_session,pack_receive_session;
    generate if(EXTRA_W>=1408)begin: integrity_sessions
        assign fft_receive_session=current_output_frame_extra[1344+:64];
        assign pack_receive_session=rotated_side[1408+:64];
    end else begin: legacy_integrity_sessions
        assign fft_receive_session=64'd0;assign pack_receive_session=64'd0;
    end endgenerate
    feng_fft_integrity #(.STAGE(4)) u_fft_integrity(
        .clk(clk),.rst_n(rst_n),.clear(clear),.new_observation(integrity_new_observation),
        .enable(enable),.valid(xfft_raw_valid),.last(xfft_raw_last),.metadata_present(!frame_fifo_empty),
        .bin_index(xfft_raw_user[11:0]),.frame_stride(integrity_frame_stride),.sample0(current_output_frame_sample0),
        .model_id(current_output_frame_extra[63:0]),.receive_session_id(fft_receive_session),
        .sync_generation(64'd0),.invalid(fft_integrity_invalid),.fault(fft_integrity_fault),
        .record(integrity_fft_record));
    feng_fft_integrity #(.STAGE(5)) u_pack_integrity(
        .clk(clk),.rst_n(rst_n),.clear(clear),.new_observation(integrity_new_observation),
        .enable(enable),.valid(xfft_m_axis_tvalid),.last(xfft_m_axis_tlast),.metadata_present(1'b1),
        .bin_index(xfft_bin),.frame_stride(integrity_frame_stride),.sample0(rotated_side[63:0]),.model_id(rotated_side[127:64]),
        .receive_session_id(pack_receive_session),.sync_generation(64'd0),
        .invalid(pack_integrity_invalid),.fault(pack_integrity_fault),.record(integrity_pack_record));
    wire [EXTRA_W-1:0] guarded_output_frame_extra={current_output_frame_extra[EXTRA_W-1:256],
        fft_integrity_invalid ? ((current_output_frame_extra[255:224]&~32'd1)|32'd64) :
            current_output_frame_extra[255:224],current_output_frame_extra[223:0]};


    wire feng_busy =
        fill_word_valid ||
        prefetch_word_valid ||
        (fill_bin_idx != 12'd0) ||
        feed_active ||
        read_cmd_valid ||
        read_valid ||
        read_dout_valid ||
        pfb_r0_valid ||
        pfb_s0_valid ||
        pfb_mul_valid ||
        pfb_s1_valid ||
        pfb_s2_valid ||
        pfb_s3_valid ||
        pfb_s4_valid || pfb_gain0_valid || pfb_gain1_valid || pfb_gain_valid ||
        pfb_s5_valid ||
        pfb_s6_valid ||
        xfft_data_valid ||
        (valid_frame_count != 4'd0) ||
        output_valid ||
        (pack_subidx != {PACK_IDX_W{1'b0}}) ||
        xfft_config_tvalid;

    assign m_axis_extra = output_extra;
    assign m_axis_tdata = output_word;
    assign m_axis_sample0 = output_sample0;
    assign m_axis_tvalid = output_valid;
    assign packet_chan0 = packet_chan0_reg;
    assign packet_chan_count = 16'd256;
    assign packet_time_count = 16'd1;
    assign input_fifo_level = {
        13'd0,
        prefetch_word_valid,
        new_frame_ready,
        shift_pending,
        valid_frame_count,
        fill_bin_idx
    };
    assign coeff_status = {
        20'd0,
        coeff_active_taps,
        shadow_bank,
        active_bank,
        coeff_command_error,
        coeff_loading || coeff_commit_pending,
        coeff_commit_pending,
        coeff_shadow_full,
        coeff_loading,
        coeff_active_valid
    };

    // Stage 36: coefficients remain Q1.17; divide the accumulator by 2^16
    // to preserve an extra fractional bit before IQ16 rounding (gain 2).
    // Split symmetric rounding and saturation across two registers.  The old
    // single function synthesized as an 11-level carry path at 322 MHz.
    function automatic [23:0] round_magnitude_q16_39(input logic signed [38:0] acc);
        logic [39:0] extended;
        logic [39:0] magnitude;
        logic [39:0] biased;
        begin
            extended = {acc[38], acc};
            magnitude = acc[38] ? (~extended + 40'd1) : extended;
            biased = magnitude + 40'd32768;
            round_magnitude_q16_39 = biased[39:16];
        end
    endfunction

    function automatic signed [15:0] saturate_signed_magnitude(
        input logic negative,
        input logic [29:0] magnitude
    );
        logic signed [15:0] positive_value;
        begin
            positive_value = $signed({1'b0, magnitude[14:0]});
            if (negative && (magnitude >= 24'd32768)) begin
                saturate_signed_magnitude = -16'sd32768;
            end else if (!negative && (magnitude > 24'd32767)) begin
                saturate_signed_magnitude = 16'sd32767;
            end else if (negative) begin
                saturate_signed_magnitude = -positive_value;
            end else begin
                saturate_signed_magnitude = positive_value;
            end
        end
    endfunction

    // Multiply the full Q16 accumulator by unsigned Q5.12 before rounding.
    function automatic [29:0] round_gain_product(input logic signed [56:0] value);
        logic [57:0] magnitude;
        begin
            magnitude = value[56] ? -$signed({value[56],value}) : {1'b0,value};
            round_gain_product = (magnitude + 58'd134217728) >> 28;
        end
    endfunction

    // Reference helper retained for directed simulation checks only.  The RTL
    // datapath uses the two registered functions above.
    function automatic signed [15:0] round_sat_q16_39(input logic signed [38:0] acc);
        begin
            round_sat_q16_39 = saturate_signed_magnitude(
                acc[38], round_magnitude_q16_39(acc)
            );
        end
    endfunction

    function automatic logic magnitude_saturates(
        input logic negative,
        input logic [29:0] magnitude
    );
        begin
            magnitude_saturates = negative ? (magnitude >= 24'd32768)
                                           : (magnitude > 24'd32767);
        end
    endfunction

    // IEEE/zlib reflected CRC32 over one little-endian 32-bit coefficient
    // word.  The public CRC value is kept in its finalized (xor-out) form so
    // reset value zero matches zlib.crc32(data) with no prior bytes.
    function automatic [31:0] crc32_coeff_word(
        input logic [31:0] crc_in,
        input logic [31:0] coeff_word
    );
        logic [31:0] crc;
        integer bit_idx;
        begin
            crc = crc_in ^ 32'hffff_ffff;
            for (bit_idx = 0; bit_idx < 32; bit_idx = bit_idx + 1) begin
                if (crc[0] ^ coeff_word[bit_idx]) begin
                    crc = (crc >> 1) ^ 32'hedb8_8320;
                end else begin
                    crc = crc >> 1;
                end
            end
            crc32_coeff_word = crc ^ 32'hffff_ffff;
        end
    endfunction

    function automatic signed [15:0] pfb_component(
        input logic [CELL_W-1:0] sample_cell,
        input integer comp_idx
    );
        integer bit_lsb;
        begin
            bit_lsb = (comp_idx / 2) * 32 + (comp_idx % 2) * 16;
            pfb_component = sample_cell[bit_lsb +: 16];
        end
    endfunction

    integer pfb_comp_idx;
    integer pfb_lane_idx;
    integer pfb_tap_idx;
    integer pfb_sat_idx;
    logic pfb_s5_any_saturation;

    always_comb begin
        pfb_s5_any_saturation = 1'b0;
        for (pfb_sat_idx = 0; pfb_sat_idx < PFB_COMPONENTS; pfb_sat_idx = pfb_sat_idx + 1) begin
            pfb_s5_any_saturation = pfb_s5_any_saturation |
                magnitude_saturates(pfb_s5_negative[pfb_sat_idx],
                                    pfb_s5_magnitude[pfb_sat_idx]);
        end
    end

    always_comb begin
        xfft_config_tdata = 256'd0;
        xfft_config_tdata[7:0] = 8'hff;
        xfft_config_tdata[19:8] = xfft_scale_schedule;
        xfft_config_tdata[31:20] = xfft_scale_schedule;
        xfft_config_tdata[43:32] = xfft_scale_schedule;
        xfft_config_tdata[55:44] = xfft_scale_schedule;
        xfft_config_tdata[67:56] = xfft_scale_schedule;
        xfft_config_tdata[79:68] = xfft_scale_schedule;
        xfft_config_tdata[91:80] = xfft_scale_schedule;
        xfft_config_tdata[103:92] = xfft_scale_schedule;
    end

    always_comb begin
        pack_word_next = pack_first_cell ? {DATA_W{1'b0}} : pack_word;
        case (pack_slot)
            2'd0: pack_word_next[0*CELL_W +: CELL_W] = xfft_m_axis_tdata;
            2'd1: pack_word_next[1*CELL_W +: CELL_W] = xfft_m_axis_tdata;
            2'd2: pack_word_next[2*CELL_W +: CELL_W] = xfft_m_axis_tdata;
            default: pack_word_next[3*CELL_W +: CELL_W] = xfft_m_axis_tdata;
        endcase
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) frame_read_count <= 13'd0;
        else if (clear || !enable || !config_valid || start_feed)
            frame_read_count <= 13'd0;
        else if (read_cmd_valid && pfb_pipe_advance)
            frame_read_count <= {1'b0, read_cmd_idx} + 13'd1;
    end

    // Cache frame-position decisions and the count of safely read locations.
    // One canonical next-state drives the control flag and every local
    // payload bank on the same edge. This preserves the original FIFO timing.
    always_comb begin
        prefetch_word_valid_next=prefetch_word_valid;
        if(!config_valid || clear || !enable) prefetch_word_valid_next=0;
        else if(fill_cell_fire) begin
            if(fill_last_frame_cell || (fill_last_cell && prefetch_word_valid))
                prefetch_word_valid_next=0;
            else if(!fill_last_cell && input_word_fire) prefetch_word_valid_next=1;
        end
    end
    // Wide ingress registers depend on narrow registered flags rather than
    // fresh bin-index comparisons. Initial eight frames ignore read credit.
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            fill_final_cell<=0; fill_final_word<=0; fill_first_cell<=1; fill_read_credit<=0;
        end else if (clear || !enable || !config_valid) begin
            fill_final_cell<=0; fill_final_word<=0; fill_first_cell<=1; fill_read_credit<=0;
        end else begin
            if (fill_cell_fire) begin
                fill_final_cell<=fill_bin_idx==12'd4094;
                fill_first_cell<=fill_final_cell;
                if (fill_final_cell) fill_final_word<=0;
                else if (fill_bin_idx==NCHAN-CELLS_PER_BEAT-1) fill_final_word<=1;
            end
            if (start_feed) fill_read_credit<=0;
            else if (fill_cell_fire && fill_final_cell)
                fill_read_credit<=frame_read_count+{12'd0,read_cmd_valid && pfb_pipe_advance};
            else case ({read_cmd_valid && pfb_pipe_advance,fill_cell_fire})
                2'b10:fill_read_credit<=fill_read_credit+13'd1;
                2'b01:fill_read_credit<=fill_read_credit-13'd1;
                default:begin end
            endcase
        end
    end

    genvar frame_mem_idx;
    generate
        for (frame_mem_idx = 0; frame_mem_idx < PFB_TAPS; frame_mem_idx = frame_mem_idx + 1) begin : gen_frame_mem
            // Keep the unread-history comparison off BRAM write-control pins.
            // Each bank owns its address/data/enable register. The first read
            // command starts after this final pending write has committed.
            (* max_fanout = 32 *) logic frame_we;
            logic [11:0] frame_write_address;
            logic [CELL_W-1:0] frame_write_data;
            // Preserve a control/address register per RAM bank so the tools
            // can place it near that bank instead of sharing one global net.
            (* DONT_TOUCH="true" *) logic frame_read_valid;
            (* DONT_TOUCH="true" *) logic [11:0] frame_read_address;
            always_ff @(posedge clk) begin
                if (!rst_n || clear || !enable || !config_valid) frame_read_valid<=0;
                else if (pfb_pipe_advance) frame_read_valid<=read_issue;
                if (pfb_pipe_advance && read_issue) frame_read_address<=feed_read_addr[11:0];
            end
            always_ff @(posedge clk) begin
                if (!rst_n || clear || !enable) frame_we<=1'b0;
                else frame_we<=fill_cell_fire && (fill_buf == frame_mem_idx[2:0]);
                if (fill_cell_fire && (fill_buf == frame_mem_idx[2:0])) begin
                    frame_write_address<=fill_bin_idx;
                    frame_write_data<=fill_cell;
                end
            end
            xpm_memory_sdpram #(
                .ADDR_WIDTH_A(12),
                .ADDR_WIDTH_B(12),
                .AUTO_SLEEP_TIME(0),
                .BYTE_WRITE_WIDTH_A(CELL_W),
                .CASCADE_HEIGHT(0),
                .CLOCKING_MODE("common_clock"),
                .ECC_MODE("no_ecc"),
                .MEMORY_INIT_FILE("none"),
                .MEMORY_INIT_PARAM("0"),
                .MEMORY_OPTIMIZATION("true"),
                .MEMORY_PRIMITIVE("block"),
                .MEMORY_SIZE(NCHAN * CELL_W),
                .MESSAGE_CONTROL(0),
                .READ_DATA_WIDTH_B(CELL_W),
                .READ_LATENCY_B(2),
                .READ_RESET_VALUE_B("0"),
                .RST_MODE_A("SYNC"),
                .RST_MODE_B("SYNC"),
                .USE_EMBEDDED_CONSTRAINT(0),
                .USE_MEM_INIT(0),
                .WAKEUP_TIME("disable_sleep"),
                .WRITE_DATA_WIDTH_A(CELL_W),
                .WRITE_MODE_B("read_first")
            ) u_frame_mem (
                .dbiterrb(),
                .doutb(frame_dout[frame_mem_idx]),
                .sbiterrb(),
                .addra(frame_write_address),
                .addrb(frame_read_address),
                .clka(clk),
                .clkb(clk),
                .dina(frame_write_data),
                .ena(1'b1),
                .enb(frame_read_valid && pfb_pipe_advance),
                .injectdbiterra(1'b0),
                .injectsbiterra(1'b0),
                .regceb(pfb_pipe_advance),
                .rstb(1'b0),
                .sleep(1'b0),
                .wea(frame_we)
            );
        end
    endgenerate

    genvar coeff_bank_idx;
    genvar coeff_tap_idx;
    generate
        for (coeff_bank_idx = 0; coeff_bank_idx < 2; coeff_bank_idx = coeff_bank_idx + 1) begin : gen_coeff_bank
            for (coeff_tap_idx = 0; coeff_tap_idx < PFB_TAPS; coeff_tap_idx = coeff_tap_idx + 1) begin : gen_coeff_tap
                wire coeff_we = coeff_write_accept &&
                                (shadow_bank == coeff_bank_idx[0]) &&
                                (coeff_write_tap == coeff_tap_idx[2:0]);
                // Localize the slow programming bus at each bank/tap. Keep
                // these payload registers distinct so synthesis cannot merge
                // them back into one long, device-wide BRAM write net.
                (* DONT_TOUCH="true" *) logic [17:0] coeff_write_data_local;
                (* DONT_TOUCH="true" *) logic [11:0] coeff_write_address_local;
                logic coeff_write_valid_local;
                always_ff @(posedge clk) begin
                    coeff_write_data_local<=coeff_data;
                    coeff_write_address_local<=coeff_write_phase;
                end
                always_ff @(posedge clk or negedge rst_n)
                    if(!rst_n) coeff_write_valid_local<=0;
                    else coeff_write_valid_local<=coeff_we;
                xpm_memory_sdpram #(
                    .ADDR_WIDTH_A(12),
                    .ADDR_WIDTH_B(12),
                    .AUTO_SLEEP_TIME(0),
                    .BYTE_WRITE_WIDTH_A(18),
                    .CASCADE_HEIGHT(0),
                    .CLOCKING_MODE("common_clock"),
                    .ECC_MODE("no_ecc"),
                    .MEMORY_INIT_FILE("none"),
                    .MEMORY_INIT_PARAM("0"),
                    .MEMORY_OPTIMIZATION("true"),
                    .MEMORY_PRIMITIVE("block"),
                    .MEMORY_SIZE(NCHAN * 18),
                    .MESSAGE_CONTROL(0),
                    .READ_DATA_WIDTH_B(18),
                    .READ_LATENCY_B(2),
                    .READ_RESET_VALUE_B("0"),
                    .RST_MODE_A("SYNC"),
                    .RST_MODE_B("SYNC"),
                    .USE_EMBEDDED_CONSTRAINT(0),
                    .USE_MEM_INIT(0),
                    .WAKEUP_TIME("disable_sleep"),
                    .WRITE_DATA_WIDTH_A(18),
                    .WRITE_MODE_B("read_first")
                ) u_coeff_mem (
                    .dbiterrb(),
                    .doutb(coeff_dout[coeff_bank_idx][coeff_tap_idx]),
                    .sbiterrb(),
                    .addra(coeff_write_address_local),
                    .addrb(gen_frame_mem[coeff_tap_idx].frame_read_address),
                    .clka(clk),
                    .clkb(clk),
                    .dina(coeff_write_data_local),
                    .ena(1'b1),
                    .enb(gen_frame_mem[coeff_tap_idx].frame_read_valid && pfb_pipe_advance),
                    .injectdbiterra(1'b0),
                    .injectsbiterra(1'b0),
                    .regceb(pfb_pipe_advance),
                    .rstb(1'b0),
                    .sleep(1'b0),
                    .wea(coeff_write_valid_local)
                );
            end
        end
    endgenerate

    genvar gain_comp;
    generate for (gain_comp=0;gain_comp<PFB_COMPONENTS;gain_comp=gain_comp+1) begin : gen_spec_gain
        adc_spec_gain_product u_gain (
            .clk(clk), .ce(pfb_pipe_advance), .accumulator(pfb_s4_acc[gain_comp]),
            .gain(cfg_gain[(gain_comp/2)*17+:17]), .product(pfb_gain_product[gain_comp])
        );
    end endgenerate

    genvar pfb_mul_comp_idx;
    genvar pfb_mul_tap_idx;
    generate
        for (pfb_mul_comp_idx = 0;
             pfb_mul_comp_idx < PFB_COMPONENTS;
             pfb_mul_comp_idx = pfb_mul_comp_idx + 1) begin : gen_pfb_mul_comp
            localparam integer SAMPLE_LSB =
                (pfb_mul_comp_idx / 2) * 32 + (pfb_mul_comp_idx % 2) * 16;
            for (pfb_mul_tap_idx = 0;
                 pfb_mul_tap_idx < PFB_TAPS;
                 pfb_mul_tap_idx = pfb_mul_tap_idx + 1) begin : gen_pfb_mul_tap
                wire signed [15:0] mul_sample =
                    $signed(pfb_s0_data[pfb_mul_tap_idx][SAMPLE_LSB +: 16]);
                wire signed [17:0] mul_coeff = pfb_s0_coeff[pfb_mul_tap_idx];

                t510_pfb_mult_16x18_pipe2 u_pfb_mult (
                    .clk(clk),
                    .rst_n(rst_n),
                    .ce(pfb_pipe_advance),
                    .sample(mul_sample),
                    .coeff(mul_coeff),
                    .product(pfb_s1_prod[pfb_mul_comp_idx][pfb_mul_tap_idx])
                );
            end
        end
    endgenerate

`ifdef T510_SIM_FFT_MODEL
    t510_fengine_xfft_4096_sim_model u_fengine_xfft_4096 (
        .aclk(clk),
        .aresetn(xfft_aresetn),
        .s_axis_config_tdata(xfft_config_tdata),
        .s_axis_config_tvalid(xfft_config_tvalid),
        .s_axis_config_tready(xfft_config_tready),
        .s_axis_data_tdata(xfft_data),
        .s_axis_data_tvalid(xfft_s_axis_tvalid),
        .s_axis_data_tready(xfft_s_axis_tready),
        .s_axis_data_tlast(xfft_s_axis_tlast),
        .m_axis_data_tdata(xfft_raw_data),
        .m_axis_data_tuser(xfft_raw_user),
        .m_axis_data_tvalid(xfft_raw_valid),
        .m_axis_data_tready(xfft_m_axis_tready),
        .m_axis_data_tlast(xfft_raw_last),
        .m_axis_status_tdata(xfft_m_axis_status_tdata),
        .m_axis_status_tvalid(xfft_m_axis_status_tvalid),
        .m_axis_status_tready(xfft_m_axis_status_tready),
        .event_frame_started(xfft_event_frame_started),
        .event_tlast_unexpected(xfft_event_tlast_unexpected),
        .event_tlast_missing(xfft_event_tlast_missing),
        .event_fft_overflow(xfft_event_fft_overflow),
        .event_status_channel_halt(xfft_event_status_channel_halt),
        .event_data_in_channel_halt(xfft_event_data_in_channel_halt),
        .event_data_out_channel_halt(xfft_event_data_out_channel_halt)
    );
    assign xfft_config_done_debug = xfft_configured ? 8'hff : 8'h00;
    assign xfft_config_ready_debug = {8{xfft_config_tready}};
`else
    t510_fengine_xfft_4096_8lane_streaming u_fengine_xfft_4096 (
        .aclk(clk),
        .aresetn(xfft_aresetn),
        .s_axis_config_tdata(xfft_config_tdata),
        .s_axis_config_tvalid(xfft_config_tvalid),
        .s_axis_config_tready(xfft_config_tready),
        .s_axis_data_tdata(xfft_data),
        .s_axis_data_tvalid(xfft_s_axis_tvalid),
        .s_axis_data_tready(xfft_s_axis_tready),
        .s_axis_data_tlast(xfft_s_axis_tlast),
        .m_axis_data_tdata(xfft_raw_data),
        .m_axis_data_tuser(xfft_raw_user),
        .m_axis_data_tvalid(xfft_raw_valid),
        .m_axis_data_tready(xfft_m_axis_tready),
        .m_axis_data_tlast(xfft_raw_last),
        .m_axis_status_tdata(xfft_m_axis_status_tdata),
        .m_axis_status_tvalid(xfft_m_axis_status_tvalid),
        .m_axis_status_tready(xfft_m_axis_status_tready),
        .event_frame_started(xfft_event_frame_started),
        .event_tlast_unexpected(xfft_event_tlast_unexpected),
        .event_tlast_missing(xfft_event_tlast_missing),
        .event_fft_overflow(xfft_event_fft_overflow),
        .event_status_channel_halt(xfft_event_status_channel_halt),
        .event_data_in_channel_halt(xfft_event_data_in_channel_halt),
        .event_data_out_channel_halt(xfft_event_data_out_channel_halt),
        .config_done_debug(xfft_config_done_debug),
        .config_ready_debug(xfft_config_ready_debug)
    );
`endif

    assign xfft_m_axis_tuser = {4'd0,rotated_bin};
    wire [255:0] coefficient_data;
    wire [11:0] coefficient_bin;
    wire [ROT_SIDE_W-1:0] coefficient_side;
    wire coefficient_valid, coefficient_last;
    wire [143:0] dynamic_re, dynamic_im;
    science_spectral_coefficients #(.SIDE_W(ROT_SIDE_W)) u_science_coefficients (
        .clk(clk),.rst_n(rst_n),.clear(clear || !enable),
        .s_data(xfft_raw_data),.s_bin(xfft_raw_user[11:0]),
        .s_side({frame_masks,guarded_output_frame_extra,current_output_frame_sample0}),
        .s_valid(xfft_raw_valid),.s_last(xfft_raw_last),
        .m_data(coefficient_data),.m_bin(coefficient_bin),.m_side(coefficient_side),
        .m_valid(coefficient_valid),.m_last(coefficient_last),
        .coefficients_re(dynamic_re),.coefficients_im(dynamic_im)
    );
    feng_spectral_rotate #(.SIDE_W(ROT_SIDE_W)) u_correction_rotate (
        .cfg_clk(correction_cfg_clk), .coeff_write(correction_coeff_write),
        .coeff_bank(correction_coeff_bank), .coeff_index(correction_coeff_index),
        .coeff_data(correction_coeff_data), .clk(clk), .rst_n(rst_n), .clear(clear || !enable),
        .request(correction_request), .cfg_id(correction_id), .ack(correction_ack),
        .effective_sample0(correction_effective_sample0), .clip_counts(correction_clip_counts),
        .s_data(coefficient_data), .s_bin(coefficient_bin), .s_side(coefficient_side),
        .s_valid(coefficient_valid), .s_last(coefficient_last),
        .dynamic_mode(coefficient_side[1344]),.dynamic_re(dynamic_re),.dynamic_im(dynamic_im),
        .m_data(xfft_m_axis_tdata), .m_bin(rotated_bin), .m_side(rotated_side),
        .m_valid(xfft_m_axis_tvalid), .m_last(xfft_m_axis_tlast)
    );

    feng_output_reservation #(.FIFO_DEPTH(OUTPUT_FIFO_DEPTH),
        .FRAME_BEATS(OUTPUT_BEATS_PER_FRAME),.HEADROOM(OUTPUT_FIFO_HEADROOM)) u_output_reservation(
        .clk(clk),.rst_n(rst_n),.clear(clear || !enable || !config_valid),
        .reserve_frame(start_feed),.retire_beat(output_fire),.fifo_words(output_fifo_level[12:0]),
        .reserved_beats(reserved_output_beats),.capacity_available(output_capacity_available));


    feng_ingress_frame_metadata #(.WORDS(OUTPUT_BEATS_PER_FRAME),.SIDE_W(META_W)) u_ingress_frame_metadata (
        .clk(clk),.rst_n(rst_n),.clear(clear || !enable || !config_valid),
        .accept(input_word_fire),.side({s_axis_extra,s_axis_sample0}),
        .frame_side({fill_frame_extra,fill_frame_sample0}));
    wire [NINPUT*2-1:0] gain_component_clip;
    generate for(genvar comp=0;comp<NINPUT*2;comp=comp+1)begin: gain_clip_event
        assign gain_component_clip[comp]=pfb_s5_magnitude[comp] >
            (pfb_s5_negative[comp] ? 30'd32768 : 30'd32767);
    end endgenerate
    feng_spectrum_quality u_quality(
        .clk(clk),.rst_n(rst_n),.clear(clear || !enable || !config_valid),
        .fir_valid(pfb_pipe_advance && pfb_s5_valid),.fir_last(pfb_s5_idx==12'd4095),
        .component_clip(gain_component_clip),.fft_valid(xfft_raw_valid),
        .fft_last(xfft_raw_last),.fft_overflow(xfft_raw_user[23:16]),
        .masks(frame_masks),.fault(quality_fault));
    // Preserve the legacy cumulative telemetry below. Numeric overflow alone
    // must never poison the structural interlock of a subsequent spectrum.
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) structural_fault<=0;
        else if(clear || !enable || !config_valid) structural_fault<=0;
        else if(quality_fault || xfft_event_tlast_unexpected || xfft_event_tlast_missing ||
                xfft_event_data_in_channel_halt || xfft_event_data_out_channel_halt ||
                xfft_event_status_channel_halt || pack_slot_mismatch ||
                (frame_sample0_enqueue && !frame_sample0_push) ||
                (xfft_raw_valid && frame_fifo_empty) || fft_integrity_fault || pack_integrity_fault)
            structural_fault<=1;
    end
    feng_pfb_clip_statistics #(.LANES(NINPUT)) u_gain_statistics(
        .clk(clk),.rst_n(rst_n),.clear(clear),.enabled(enable && config_valid),
        .event_valid(pfb_pipe_advance && pfb_s5_valid),.component_clip(gain_component_clip),
        .counts(gain_clip_counts),.tiles(tile_overflow_count));
    // Payload storage has no reset semantics. The original valid bits, window
    // count and FIFO pointers invalidate it on clear/disable/config changes.
    // Keeping the wide buses outside those control branches removes reset and
    // enable fanout without moving a sample, coefficient or frame identity.
    feng_frame_metadata_store #(.WIDTH(META_W),.ADDR_W(3)) u_window_storage (
        .clk(clk),.rst_n(rst_n),.clear(clear || !enable),
        .wr_en(fill_cell_fire && fill_last_frame_cell),.wr_addr(fill_buf),
        .wr_data({fill_frame_extra,fill_frame_sample0}),
        .rd_addr(win_buf[0]),.rd_data(window_metadata_read)
    );
    feng_frame_metadata_store #(.WIDTH(KEY_W),.ADDR_W(3),.READ_PORTS(PFB_TAPS-1)) u_window_keys (
        .clk(clk),.rst_n(rst_n),.clear(clear || !enable),
        .wr_en(fill_cell_fire && fill_last_frame_cell),.wr_addr(fill_buf),
        .wr_data(window_key(fill_frame_extra)),
        .rd_addr(window_metadata_address[PFB_TAPS*3-1:3]),.rd_data(window_keys[PFB_TAPS*KEY_W-1:KEY_W])
    );
    // Tap zero already has a full read port; do not duplicate its key RAM.
    assign window_keys[KEY_W-1:0]=window_key(window_metadata_read[META_W-1:64]);
    // start_feed launches RAM reads/PFB arithmetic. The window check finishes
    // one clock later, before the first FFT input consumes its descriptor.
    // It adds no frame gap and never changes the sample0 associated with data.
    feng_window_check_pipeline #(.TAPS(PFB_TAPS),.KEY_W(KEY_W)) u_window_check (
        .clk(clk),.rst_n(rst_n),.clear(clear || !enable || !config_valid),
        .capture(start_feed),.keys(window_keys),.flags(feed_window_flags),.ready(feed_metadata_ready)
    );
`ifndef SYNTHESIS
    always @(posedge clk) if(rst_n && !clear && enable && config_valid && frame_sample0_enqueue && !feed_metadata_ready)
        $fatal(1,"PFB descriptor consumed before window identity check completed");
`endif
    always_ff @(posedge clk) begin
        if(start_feed) begin
            feed_sample0<=window_metadata_read[63:0];
            feed_extra_payload<=window_metadata_read[META_W-1:64];
        end
        if(pfb_pipe_advance) begin
            // Rotate the 18-bit coefficients, keeping each physical frame
            // RAM connected directly to its 256-bit sample registers.
            for(integer tap=0;tap<PFB_TAPS;tap=tap+1) begin
                pfb_r0_dout[tap]<=frame_dout[tap];
                pfb_r0_coeff[tap]<=active_bank ? coeff_dout[1][tap[2:0]-win_buf[0]] : coeff_dout[0][tap[2:0]-win_buf[0]];
                pfb_s0_data[tap]<=pfb_r0_dout[tap];
                pfb_s0_coeff[tap]<=pfb_r0_coeff[tap];
            end
            for(integer comp=0;comp<PFB_COMPONENTS;comp=comp+1) begin
                for(integer pair=0;pair<4;pair=pair+1)
                    pfb_s2_pair[comp][pair]<=
                        $signed({pfb_s1_prod[comp][pair*2][35],pfb_s1_prod[comp][pair*2]})+
                        $signed({pfb_s1_prod[comp][pair*2+1][35],pfb_s1_prod[comp][pair*2+1]});
                for(integer pair=0;pair<2;pair=pair+1)
                    pfb_s3_quad[comp][pair]<=
                        $signed({pfb_s2_pair[comp][pair*2][36],pfb_s2_pair[comp][pair*2]})+
                        $signed({pfb_s2_pair[comp][pair*2+1][36],pfb_s2_pair[comp][pair*2+1]});
                pfb_s4_acc[comp]<=
                    $signed({pfb_s3_quad[comp][0][37],pfb_s3_quad[comp][0]})+
                    $signed({pfb_s3_quad[comp][1][37],pfb_s3_quad[comp][1]});
                pfb_s5_magnitude[comp]<=round_gain_product(pfb_gain_product[comp]);
                pfb_s5_negative[comp]<=pfb_gain_product[comp][56];
            end
            for(integer lane=0;lane<NINPUT;lane=lane+1) begin
                pfb_s6_cell[lane*32+:16]<=saturate_signed_magnitude(pfb_s5_negative[lane*2],pfb_s5_magnitude[lane*2]);
                pfb_s6_cell[lane*32+16+:16]<=saturate_signed_magnitude(pfb_s5_negative[lane*2+1],pfb_s5_magnitude[lane*2+1]);
            end
        end
        if(xfft_output_fire) begin
            pack_word<=pack_word_next;
            if(pack_last_cell) begin
                output_word<=pack_word_next;
                output_quality<={structural_fault,!structural_fault,rotated_side[META_W+:16]};
                output_sample0<=rotated_side[63:0];
                output_extra<=rotated_side[META_W-1:64];
                output_extra[255:224]<=pack_integrity_invalid || fft_integrity_fault ||
                    pack_correction_flags[6] || rotated_side[294] ?
                    ((pack_correction_flags | rotated_side[319:288])&~32'd1)|32'd64 :
                    pack_correction_flags | rotated_side[319:288];
            end
        end
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            fill_subidx <= {PACK_IDX_W{1'b0}};
            fill_word_valid <= 1'b0;
            fill_buf <= 3'd0;
            fill_bin_idx <= 12'd0;
            valid_frame_count <= 4'd0;
            new_frame_buf <= 3'd0;
            new_frame_ready <= 1'b0;
            shift_pending <= 1'b0;
            feed_active <= 1'b0;
            feed_read_addr <= 13'd0;
            read_cmd_valid <= 1'b0;
            read_cmd_idx <= 12'd0;
            read_valid <= 1'b0;
            read_idx <= 12'd0;
            read_dout_valid <= 1'b0;
            read_dout_idx <= 12'd0;
            pfb_r0_valid <= 1'b0;
            pfb_r0_idx <= 12'd0;
            pfb_s0_valid <= 1'b0;
            pfb_mul_valid <= 1'b0;
            pfb_s1_valid <= 1'b0;
            pfb_s2_valid <= 1'b0;
            pfb_s3_valid <= 1'b0;
            pfb_s4_valid <= 1'b0;
            pfb_gain_valid <= 0; pfb_gain0_valid <= 0; pfb_gain1_valid <= 0;
            pfb_s5_valid <= 1'b0;
            pfb_s6_valid <= 1'b0;
            pfb_s0_idx <= 12'd0;
            pfb_mul_idx <= 12'd0;
            pfb_s1_idx <= 12'd0;
            pfb_s2_idx <= 12'd0;
            pfb_s3_idx <= 12'd0;
            pfb_s4_idx <= 12'd0;
            pfb_gain_idx <= 0;
            pfb_s5_idx <= 12'd0;
            pfb_s6_idx <= 12'd0;

            xfft_config_tvalid <= 1'b0;
            xfft_configured <= 1'b0;
            pack_correction_flags <= 0;
            pack_subidx <= {PACK_IDX_W{1'b0}};
            output_valid <= 1'b0;
            packet_chan0_reg <= 32'd0;
            frame_fifo_wr_ptr <= {FRAME_FIFO_AW{1'b0}};
            frame_fifo_rd_ptr <= {FRAME_FIFO_AW{1'b0}};
            frame_fifo_count <= FRAME_FIFO_ZERO_COUNT;
            frame_count <= 32'd0;
            overflow_count <= 32'd0;
            data_halt_count <= 32'd0;
            xfft_event_count <= 32'd0;

            xfft_tlast_unexpected_count <= 32'd0;
            xfft_tlast_missing_count <= 32'd0;
            xfft_fft_overflow_count <= 32'd0;
            xfft_data_out_halt_count <= 32'd0;
            xfft_status_halt_count <= 32'd0;
            capture_backpressure_count <= 32'd0;
            frame_sample0_overflow_count <= 32'd0;
            peak_chan <= 32'd0;
            peak_power <= 32'd0;
            active_bank <= 1'b0;
            shadow_bank <= 1'b1;
            coeff_loading <= 1'b0;
            coeff_shadow_full <= 1'b0;
            coeff_load_sequence_error <= 1'b0;
            coeff_active_valid <= 1'b0;
            coeff_commit_pending <= 1'b0;
            coeff_command_error <= 1'b0;
            coeff_active_taps <= 4'd0;
            coeff_loaded_count <= 32'd0;
            coeff_shadow_checksum <= 32'd0;
            coeff_shadow_id <= 32'd0;
            coeff_active_id <= 32'd0;
            coeff_active_checksum <= 32'd0;
            coeff_error_count <= 32'd0;
        end else begin
            if (coeff_load_start) begin
                if (enable || (coeff_requested_taps != 4'd8)) begin
                    coeff_command_error <= 1'b1;
                    coeff_error_count <= coeff_error_count + 32'd1;
                end else begin
                    coeff_loading <= 1'b1;
                    coeff_shadow_full <= 1'b0;
                    coeff_load_sequence_error <= 1'b0;
                    coeff_commit_pending <= 1'b0;
                    coeff_command_error <= 1'b0;
                    shadow_bank <= ~active_bank;
                    coeff_loaded_count <= 32'd0;
                    coeff_shadow_checksum <= 32'd0;
                    coeff_shadow_id <= coeff_id;
                end
            end
            if (coeff_abort) begin
                coeff_loading <= 1'b0;
                coeff_shadow_full <= 1'b0;
                coeff_load_sequence_error <= 1'b0;
                coeff_commit_pending <= 1'b0;
            end
            if (coeff_write) begin
                if (!coeff_write_accept) begin
                    coeff_command_error <= 1'b1;
                    coeff_error_count <= coeff_error_count + 32'd1;
                    coeff_load_sequence_error <= 1'b1;
                    coeff_shadow_full <= 1'b0;
                end else begin
                    coeff_loaded_count <= coeff_loaded_count + 32'd1;
                    coeff_shadow_checksum <= crc32_coeff_word(
                        coeff_shadow_checksum, {14'd0, coeff_data[17:0]}
                    );
                    if ((coeff_loaded_count == (PFB_COEFF_COUNT - 1)) &&
                        !coeff_load_sequence_error) begin
                        coeff_shadow_full <= 1'b1;
                    end
                end
            end
            if (coeff_commit) begin
                if (enable || !coeff_shadow_full) begin
                    coeff_commit_pending <= enable;
                    coeff_command_error <= 1'b1;
                    coeff_error_count <= coeff_error_count + 32'd1;
                end else begin
                    active_bank <= shadow_bank;
                    coeff_active_valid <= 1'b1;
                    coeff_active_taps <= 4'd8;
                    coeff_active_id <= coeff_shadow_id;
                    coeff_active_checksum <= coeff_shadow_checksum;
                    coeff_loading <= 1'b0;
                    coeff_shadow_full <= 1'b0;
                    coeff_commit_pending <= 1'b0;
                    coeff_command_error <= 1'b0;
                end
            end
            if (!config_valid) begin
                fill_buf <= 3'd0;
                new_frame_ready <= 1'b0;new_frame_buf <= 3'd0;shift_pending <= 1'b0;
                fill_word_valid <= 1'b0;
                fill_subidx <= {PACK_IDX_W{1'b0}};
                fill_bin_idx <= 12'd0;
                valid_frame_count <= 4'd0;
                feed_active <= 1'b0;
                feed_read_addr <= 13'd0;
                read_cmd_valid <= 1'b0;
                read_cmd_idx <= 12'd0;
                read_valid <= 1'b0;
                read_dout_valid <= 1'b0;
                pfb_r0_valid <= 1'b0;
                pfb_s0_valid <= 1'b0;
                pfb_mul_valid <= 1'b0;
                pfb_s1_valid <= 1'b0;
                pfb_s2_valid <= 1'b0;
                pfb_s3_valid <= 1'b0;
                pfb_s4_valid <= 1'b0;
            pfb_gain_valid <= 0; pfb_gain0_valid <= 0; pfb_gain1_valid <= 0;
                pfb_s5_valid <= 1'b0;
                pfb_s6_valid <= 1'b0;

                xfft_config_tvalid <= 1'b0;
                xfft_configured <= 1'b0;
                pack_subidx <= {PACK_IDX_W{1'b0}};
                output_valid <= 1'b0;
                frame_fifo_wr_ptr <= {FRAME_FIFO_AW{1'b0}};
                frame_fifo_rd_ptr <= {FRAME_FIFO_AW{1'b0}};
                frame_fifo_count <= FRAME_FIFO_ZERO_COUNT;
            end else begin
                if (xfft_reset_active || !enable) begin
                    xfft_config_tvalid <= 1'b0;
                    xfft_configured <= 1'b0;
                end else begin
                    // Configure only after enable releases the realtime XFFT
                    // lanes from reset.  The input CDC FIFO absorbs the few
                    // configuration clocks before s_axis_tready rises.
                    if (!xfft_configured && !xfft_config_tvalid
                        && enable
                    ) begin
                        xfft_config_tvalid <= 1'b1;
                    end
                    if (xfft_config_tvalid && xfft_config_tready) begin
                        xfft_config_tvalid <= 1'b0;
                        xfft_configured <= 1'b1;
                    end
                end
                if (clear || !enable) begin
                    fill_word_valid <= 1'b0;
                    fill_subidx <= {PACK_IDX_W{1'b0}};
                    fill_bin_idx <= 12'd0;
                    valid_frame_count <= 4'd0;
                    fill_buf <= 3'd0;
                    new_frame_ready <= 1'b0;
                    shift_pending <= 1'b0;
                    feed_active <= 1'b0;
                    feed_read_addr <= 13'd0;
                    read_cmd_valid <= 1'b0;
                    read_cmd_idx <= 12'd0;
                    read_valid <= 1'b0;
                    read_dout_valid <= 1'b0;
                    pfb_r0_valid <= 1'b0;
                    pfb_s0_valid <= 1'b0;
                    pfb_mul_valid <= 1'b0;
                    pfb_s1_valid <= 1'b0;
                    pfb_s2_valid <= 1'b0;
                    pfb_s3_valid <= 1'b0;
                    pfb_s4_valid <= 1'b0;
            pfb_gain_valid <= 0; pfb_gain0_valid <= 0; pfb_gain1_valid <= 0;
                    pfb_s5_valid <= 1'b0;
                    pfb_s6_valid <= 1'b0;

                    pack_subidx <= {PACK_IDX_W{1'b0}};
                    output_valid <= 1'b0;
                    frame_fifo_wr_ptr <= {FRAME_FIFO_AW{1'b0}};
                    frame_fifo_rd_ptr <= {FRAME_FIFO_AW{1'b0}};
                    frame_fifo_count <= FRAME_FIFO_ZERO_COUNT;
                    if (clear) begin
                        frame_count <= 32'd0;
                        overflow_count <= 32'd0;
                        data_halt_count <= 32'd0;
                        xfft_event_count <= 32'd0;

                        xfft_tlast_unexpected_count <= 32'd0;
                        xfft_tlast_missing_count <= 32'd0;
                        xfft_fft_overflow_count <= 32'd0;
                        xfft_data_out_halt_count <= 32'd0;
                        xfft_status_halt_count <= 32'd0;
                        capture_backpressure_count <= 32'd0;
                        frame_sample0_overflow_count <= 32'd0;
                        peak_chan <= 32'd0;
                        peak_power <= 32'd0;
                    end
                end else begin
                    if (start_feed) begin
                        feed_active <= 1'b1;
                        feed_read_addr <= 13'd0;
                        fill_buf <= win_buf[0];
                    end else if (read_issue) begin
                        feed_read_addr <= feed_read_addr + 13'd1;
                        if (feed_last_read_issue) begin
                            feed_active <= 1'b0;
                        end
                    end
                    if (output_fire && !(xfft_output_fire && pack_last_cell)) begin
                        output_valid <= 1'b0;
                    end
                    if (fill_cell_fire) begin
                        if (fill_last_frame_cell) begin
                            fill_bin_idx <= 12'd0;
                            fill_subidx <= {PACK_IDX_W{1'b0}};
                            fill_word_valid <= 1'b0;
                            if (valid_frame_count < 4'd8) begin
                                valid_frame_count <= valid_frame_count + 4'd1;
                                fill_buf <= fill_buf + 3'd1;
                            end else if (shift_pending) begin
                                shift_pending <= 1'b0;
                                new_frame_ready <= 1'b0;
                            end else begin
                                new_frame_buf <= fill_buf;
                                new_frame_ready <= 1'b1;
                            end
                        end else begin
                            fill_bin_idx <= fill_bin_idx + 12'd1;
                            if (fill_last_cell) begin
                                fill_subidx <= {PACK_IDX_W{1'b0}};
                                if (prefetch_word_valid) begin
                                    fill_word_valid <= 1'b1;
                                end else if (input_word_fire) begin
                                    // Simultaneous consume/replace is the
                                    // empty-prefetch fall-through case.
                                    fill_word_valid <= 1'b1;
                                end else begin
                                    fill_word_valid <= 1'b0;
                                end
                            end else begin
                                fill_subidx <= fill_subidx + {{(PACK_IDX_W-1){1'b0}}, 1'b1};
                            end
                        end
                    end else if (input_word_fire) begin
                        fill_word_valid <= 1'b1;
                        fill_subidx <= {PACK_IDX_W{1'b0}};
                    end
	                    if (pfb_pipe_advance) begin
	                        read_cmd_valid <= read_issue;
	                        if (read_issue) begin
	                            read_cmd_idx <= feed_read_addr[11:0];
	                        end
	                        read_valid <= read_cmd_valid;
	                        read_idx <= read_cmd_idx;
	                        read_dout_valid <= read_valid;
	                        read_dout_idx <= read_idx;
	                        pfb_r0_valid <= read_dout_valid;
	                        pfb_r0_idx <= read_dout_idx;
	                        pfb_s0_valid <= pfb_r0_valid;
	                        pfb_s0_idx <= pfb_r0_idx;

	                        pfb_mul_valid <= pfb_s0_valid;
	                        pfb_mul_idx <= pfb_s0_idx;
	                        pfb_s1_valid <= pfb_mul_valid;
	                        pfb_s1_idx <= pfb_mul_idx;
	                        pfb_s2_valid <= pfb_s1_valid;
	                        pfb_s2_idx <= pfb_s1_idx;
	                        pfb_s3_valid <= pfb_s2_valid;
	                        pfb_s3_idx <= pfb_s2_idx;
	                        pfb_s4_valid <= pfb_s3_valid;
	                        pfb_s4_idx <= pfb_s3_idx;
                            pfb_gain0_valid <= pfb_s4_valid; pfb_gain0_idx <= pfb_s4_idx;
                            pfb_gain1_valid <= pfb_gain0_valid; pfb_gain1_idx <= pfb_gain0_idx;
                            pfb_gain_valid <= pfb_gain1_valid; pfb_gain_idx <= pfb_gain1_idx;
	                        pfb_s5_valid <= pfb_gain_valid;
	                        pfb_s5_idx <= pfb_gain_idx;
	                        pfb_s6_valid <= pfb_s5_valid;
	                        pfb_s6_idx <= pfb_s5_idx;

	                    end
                    if (feed_done) begin
                        if (new_frame_ready) begin
                            new_frame_ready <= 1'b0;
                            shift_pending <= 1'b0;
                        end else begin
                            shift_pending <= 1'b1;
                        end
                    end
                    if (xfft_output_fire) begin
                        pack_correction_flags <= pack_first_cell ? rotated_side[319:288] : (pack_correction_flags | rotated_side[319:288]);
                        if (pack_last_cell) begin
                            output_valid <= 1'b1;
                            packet_chan0_reg <= {20'd0, xfft_bin[11:8], 8'd0};
                            pack_subidx <= {PACK_IDX_W{1'b0}};
                        end else begin
                            pack_subidx <= pack_slot + {{(PACK_IDX_W-1){1'b0}}, 1'b1};
                        end
                        if (xfft_m_axis_tlast) begin
                            frame_count <= frame_count + 32'd1;
                        end
                    end
                    if (frame_sample0_push) begin
                        frame_fifo_wr_ptr <= frame_fifo_wr_ptr + {{(FRAME_FIFO_AW-1){1'b0}}, 1'b1};
                    end
                    if (frame_sample0_pop) begin
                        frame_fifo_rd_ptr <= frame_fifo_rd_ptr + {{(FRAME_FIFO_AW-1){1'b0}}, 1'b1};
                    end
                    case ({frame_sample0_push, frame_sample0_pop})
                        2'b10: if (frame_fifo_count != FRAME_FIFO_DEPTH_COUNT) begin
                            frame_fifo_count <= frame_fifo_count + {{FRAME_FIFO_AW{1'b0}}, 1'b1};
                        end
                        2'b01: if (frame_fifo_count != FRAME_FIFO_ZERO_COUNT) begin
                            frame_fifo_count <= frame_fifo_count - {{FRAME_FIFO_AW{1'b0}}, 1'b1};
                        end
                        default: frame_fifo_count <= frame_fifo_count;
                    endcase
                    if (xfft_event_tlast_unexpected ||
                        xfft_event_tlast_missing ||
                        xfft_event_fft_overflow ||
                        pack_slot_mismatch ||
                        (frame_sample0_enqueue && !frame_sample0_push)) begin
                        overflow_count <= overflow_count + 32'd1;
                    end
                    if (xfft_event_tlast_unexpected ||
                        xfft_event_tlast_missing ||
                        xfft_event_fft_overflow ||
                        pack_slot_mismatch) begin
                        xfft_event_count <= xfft_event_count + 32'd1;
                    end
                    if (xfft_event_data_in_channel_halt) begin
                        data_halt_count <= data_halt_count + 32'd1;
                    end
                    if (xfft_event_tlast_unexpected) begin
                        xfft_tlast_unexpected_count <= xfft_tlast_unexpected_count + 32'd1;
                    end
                    if (xfft_event_tlast_missing) begin
                        xfft_tlast_missing_count <= xfft_tlast_missing_count + 32'd1;
                    end
                    if (xfft_event_fft_overflow) begin
                        xfft_fft_overflow_count <= xfft_fft_overflow_count + 32'd1;
                    end
                    if (xfft_event_data_out_channel_halt) begin
                        xfft_data_out_halt_count <= xfft_data_out_halt_count + 32'd1;
                    end
                    if (xfft_event_status_channel_halt) begin
                        xfft_status_halt_count <= xfft_status_halt_count + 32'd1;
                    end
                    if (output_valid && !m_axis_tready) begin
                        capture_backpressure_count <= capture_backpressure_count + 32'd1;
                    end
                    if (frame_sample0_enqueue && !frame_sample0_push) begin
                        frame_sample0_overflow_count <= frame_sample0_overflow_count + 32'd1;
                    end
                end
            end
        end
    end
    assign status = {
        xfft_config_ready_debug,
        xfft_config_done_debug,
        cfg_fft_shift[3:0],
        xfft_config_tready,
        xfft_config_tvalid,
        xfft_configured,
        1'b0,
        (data_halt_count != 32'd0),
        s_axis_tready,
        science_valid,
        feng_busy,
        (overflow_count != 32'd0),
        output_valid,
        config_valid,
        enable
    };

endmodule

module pfb_channelizer #(
    parameter integer DATA_W = 1024,
    parameter integer NINPUT = 8,
    parameter integer NCHAN  = 4096,
    parameter integer EXTRA_W = 1344
) (
    input  wire                 clk,
    input  wire                 rst_n,
    input  wire                 enable,
    input  wire                 clear,
    input  wire [15:0]          cfg_taps,
    input  wire [15:0]          cfg_fft_shift,
    input wire [NINPUT*17-1:0] cfg_gain,
    output logic [NINPUT*32-1:0] gain_clip_counts,
    input  wire [31:0]          cfg_chan0,
    input  wire [15:0]          cfg_chan_count,
    input  wire [15:0]          cfg_time_count,
    input  wire                 coeff_load_start,
    input  wire                 coeff_commit,
    input  wire                 coeff_abort,
    input  wire                 coeff_write,
    input  wire [3:0]           coeff_requested_taps,
    input  wire [14:0]          coeff_index,
    input  wire signed [17:0]   coeff_data,
    input  wire [31:0]          coeff_id,
    output wire [31:0]          coeff_status,
    output wire [31:0]          coeff_loaded_count,
    output wire [31:0]          coeff_active_id,
    output wire [31:0]          coeff_active_checksum,
    output wire [31:0]          coeff_error_count,
    input wire [EXTRA_W-1:0] s_axis_extra,
    output wire [EXTRA_W-1:0] m_axis_extra,
    output wire [17:0] m_axis_quality,
    input wire integrity_new_observation,
    input wire [15:0] integrity_frame_stride,
    output wire [511:0] integrity_fft_record,integrity_pack_record,
    input wire correction_cfg_clk, correction_coeff_write, correction_coeff_bank,
    input wire [15:0] correction_coeff_index,
    input wire [17:0] correction_coeff_data,
    input wire correction_request,
    input wire [63:0] correction_id,
    output wire correction_ack,
    output wire [63:0] correction_effective_sample0,
    output wire [255:0] correction_clip_counts,
    input  wire [DATA_W-1:0]    s_axis_tdata,
    input  wire [63:0]          s_axis_sample0,
    input  wire                 s_axis_tvalid,
    output wire                 s_axis_tready,
    output wire [DATA_W-1:0]    m_axis_tdata,
    output wire [63:0]          m_axis_sample0,
    output wire                 m_axis_tvalid,
    input  wire                 m_axis_tready,
    output wire [31:0]          status,
    output wire [31:0]          frame_count,
    output wire [31:0]          overflow_count,
    output wire [31:0]          data_halt_count,
    output wire [31:0]          xfft_event_count,
    output wire [31:0]          tile_overflow_count,
    output wire [31:0]          xfft_tlast_unexpected_count,
    output wire [31:0]          xfft_tlast_missing_count,
    output wire [31:0]          xfft_fft_overflow_count,
    output wire [31:0]          xfft_data_out_halt_count,
    output wire [31:0]          xfft_status_halt_count,
    output wire [31:0]          capture_backpressure_count,
    output wire [31:0]          frame_sample0_overflow_count,
    output wire [31:0]          input_fifo_level,
    input  wire [31:0]          output_fifo_level,
    output wire [31:0]          peak_chan,
    output wire [31:0]          peak_power,
    output wire [31:0]          packet_chan0,
    output wire [15:0]          packet_chan_count,
    output wire [15:0]          packet_time_count
);

    feng_channelizer_4096_streaming #(
        .DATA_W(DATA_W),
        .NINPUT(NINPUT),
        .NCHAN(NCHAN),.EXTRA_W(EXTRA_W)
    ) u_feng_channelizer_4096 (
        .clk(clk),
        .rst_n(rst_n),
        .enable(enable),
        .clear(clear),
        .cfg_taps(cfg_taps),
        .cfg_fft_shift(cfg_fft_shift),
        .cfg_gain(cfg_gain),
        .gain_clip_counts(gain_clip_counts),
        .cfg_chan0(cfg_chan0),
        .cfg_chan_count(cfg_chan_count),
        .cfg_time_count(cfg_time_count),
        .coeff_load_start(coeff_load_start),
        .coeff_commit(coeff_commit),
        .coeff_abort(coeff_abort),
        .coeff_write(coeff_write),
        .coeff_requested_taps(coeff_requested_taps),
        .coeff_index(coeff_index),
        .coeff_data(coeff_data),
        .coeff_id(coeff_id),
        .coeff_status(coeff_status),
        .coeff_loaded_count(coeff_loaded_count),
        .coeff_active_id(coeff_active_id),
        .coeff_active_checksum(coeff_active_checksum),
        .coeff_error_count(coeff_error_count),
        .s_axis_extra(s_axis_extra), .m_axis_extra(m_axis_extra), .m_axis_quality(m_axis_quality),
        .integrity_new_observation(integrity_new_observation),
        .integrity_frame_stride(integrity_frame_stride),
        .integrity_fft_record(integrity_fft_record),.integrity_pack_record(integrity_pack_record),
        .correction_cfg_clk(correction_cfg_clk), .correction_coeff_write(correction_coeff_write),
        .correction_coeff_bank(correction_coeff_bank), .correction_coeff_index(correction_coeff_index),
        .correction_coeff_data(correction_coeff_data), .correction_request(correction_request),
        .correction_id(correction_id), .correction_ack(correction_ack),
        .correction_effective_sample0(correction_effective_sample0), .correction_clip_counts(correction_clip_counts),
        .s_axis_tdata(s_axis_tdata),
        .s_axis_sample0(s_axis_sample0),
        .s_axis_tvalid(s_axis_tvalid),
        .s_axis_tready(s_axis_tready),
        .m_axis_tdata(m_axis_tdata),
        .m_axis_sample0(m_axis_sample0),
        .m_axis_tvalid(m_axis_tvalid),
        .m_axis_tready(m_axis_tready),
        .status(status),
        .frame_count(frame_count),
        .overflow_count(overflow_count),
        .data_halt_count(data_halt_count),
        .xfft_event_count(xfft_event_count),
        .tile_overflow_count(tile_overflow_count),
        .xfft_tlast_unexpected_count(xfft_tlast_unexpected_count),
        .xfft_tlast_missing_count(xfft_tlast_missing_count),
        .xfft_fft_overflow_count(xfft_fft_overflow_count),
        .xfft_data_out_halt_count(xfft_data_out_halt_count),
        .xfft_status_halt_count(xfft_status_halt_count),
        .capture_backpressure_count(capture_backpressure_count),
        .frame_sample0_overflow_count(frame_sample0_overflow_count),
        .input_fifo_level(input_fifo_level),
        .output_fifo_level(output_fifo_level),
        .peak_chan(peak_chan),
        .peak_power(peak_power),
        .packet_chan0(packet_chan0),
        .packet_chan_count(packet_chan_count),
        .packet_time_count(packet_time_count)
    );


endmodule
