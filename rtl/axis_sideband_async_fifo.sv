`default_nettype none

module axis_fifo_reset_permission #(parameter integer BANKS=1)(
    input wire wr_clk,rd_clk,request,
    input wire [BANKS-1:0] wr_rst_busy,rd_rst_busy,
    output wire fifo_rst,
    output logic wr_enabled,rd_enabled
);
    wire reset_request=request;
    // XPM samples rst in the write domain. Capture even a short read-domain
    // clear (or a clear while that clock is stopped), then hold for five write
    // clocks. The primitive's own reset handshake completes both domains.
    (* ASYNC_REG="TRUE", SHREG_EXTRACT="NO" *) logic [4:0] reset_hold=5'b11111;
    always_ff @(posedge wr_clk or posedge reset_request)
        if(reset_request)reset_hold<=5'b11111;
        else reset_hold<={reset_hold[3:0],1'b0};
    // Drive the XPM reset pin from a write-clock register, as required by
    // the primitive. Permissions still withdraw immediately if that clock
    // has stopped; they cannot release before the complete busy handshake.
    logic fifo_rst_stage=1'b1;
    always_ff @(posedge wr_clk)fifo_rst_stage<=reset_hold[4];
    assign fifo_rst=fifo_rst_stage;
    wire reset_active=reset_hold[4] || fifo_rst_stage;
    logic [BANKS-1:0] wr_seen_busy,rd_seen_busy;
    wire wr_block=reset_active || (|wr_rst_busy);
    wire rd_block=reset_active || (|rd_rst_busy);
    always_ff @(posedge wr_clk or posedge reset_active)
        if(reset_active)wr_seen_busy<=0;else wr_seen_busy<=wr_seen_busy|wr_rst_busy;
    always_ff @(posedge rd_clk or posedge reset_active)
        if(reset_active)rd_seen_busy<=0;else rd_seen_busy<=rd_seen_busy|rd_rst_busy;
    // Any lagging bank revokes permission immediately. Re-enable on a local
    // clock only after every bank has entered AND left its reset sequence.
    always_ff @(posedge wr_clk or posedge wr_block)
        if(wr_block)wr_enabled<=0;else wr_enabled<=&wr_seen_busy;
    always_ff @(posedge rd_clk or posedge rd_block)
        if(rd_block)rd_enabled<=0;else rd_enabled<=&rd_seen_busy;
endmodule


module axis_sideband_async_fifo #(
    parameter integer DATA_W  = 1024,
    parameter integer SIDE_W  = 64,
    parameter integer DEPTH   = 2048,
    parameter integer COUNT_W = 12,
    parameter integer BANKS = 1,
    parameter MEMORY_TYPE = "block"
) (
    input  wire                 s_clk,
    input  wire                 s_rst_n,
    input  wire                 s_clear,
    input  wire [DATA_W-1:0]    s_axis_tdata,
    input  wire [SIDE_W-1:0]    s_axis_tside,
    input  wire                 s_axis_tvalid,
    output wire                 s_axis_tready,

    input  wire                 m_clk,
    input  wire                 m_rst_n,
    input  wire                 m_clear,
    output wire [DATA_W-1:0]    m_axis_tdata,
    output wire [SIDE_W-1:0]    m_axis_tside,
    output wire                 m_axis_tvalid,
    input  wire                 m_axis_tready,

    output wire [31:0]          wr_level_words,
    output wire [31:0]          rd_level_words,
    output wire                 fifo_full,
    output wire                 fifo_empty
);

    localparam integer FIFO_W = DATA_W + SIDE_W;
    localparam integer BANK_W = (FIFO_W + BANKS - 1) / BANKS;

    wire fifo_rst;
    wire wr_enabled,rd_enabled;
    wire [BANKS*BANK_W-1:0] fifo_din = {{(BANKS*BANK_W-FIFO_W){1'b0}}, s_axis_tside, s_axis_tdata};
    wire [BANKS*BANK_W-1:0] fifo_dout, buffered_dout;
    wire [BANKS-1:0] wr_rst_busy, bank_full;
    wire [BANKS-1:0] rd_rst_busy, bank_empty;
    wire [COUNT_W-1:0] wr_data_count[0:BANKS-1];
    wire [COUNT_W-1:0] rd_data_count[0:BANKS-1];
    wire [BANKS-1:0] prefetch_full,prefetch_empty;
    wire raw_empty=|bank_empty;
    wire buffer_reset=!s_rst_n || !m_rst_n || s_clear || m_clear || fifo_rst;
    wire consume=m_axis_tvalid && m_axis_tready;

    // Reset busy is a domain-level condition, never a per-beat decision.
    // Withdraw local permission asynchronously with the shared FIFO reset,
    // then release only after every bank reports reset complete. This breaks
    // cross-bank busy -> RAM-enable combinational paths without weakening
    // full/empty checks or allowing any bank to advance independently.
    axis_fifo_reset_permission #(.BANKS(BANKS)) u_reset_permission(
        .wr_clk(s_clk),.rd_clk(m_clk),.request(!s_rst_n || !m_rst_n || s_clear || m_clear),
        .wr_rst_busy(wr_rst_busy),.rd_rst_busy(rd_rst_busy),
        .fifo_rst(fifo_rst),.wr_enabled(wr_enabled),.rd_enabled(rd_enabled));
    assign s_axis_tready = !fifo_full && wr_enabled;
    assign m_axis_tvalid = !fifo_empty && rd_enabled;
    assign m_axis_tdata = buffered_dout[0 +: DATA_W];
    assign m_axis_tside = buffered_dout[DATA_W +: SIDE_W];

    // Count accepted minus retired words, including the read-side buffers.
    // Synchronizing the retirement counter makes the write-domain reservation
    // conservative; moving a word out of XPM cannot hide outstanding data.
    logic [COUNT_W-1:0] accepted,retired,retired_gray;
    (* ASYNC_REG="TRUE", SHREG_EXTRACT="NO" *) logic [COUNT_W-1:0] retired_meta,retired_sync;
    wire [COUNT_W-1:0] retired_next=retired+1'b1;
    logic [COUNT_W-1:0] retired_binary;
    always_comb begin
        retired_binary[COUNT_W-1]=retired_sync[COUNT_W-1];
        for(integer bit_no=COUNT_W-2;bit_no>=0;bit_no=bit_no-1)
            retired_binary[bit_no]=retired_binary[bit_no+1]^retired_sync[bit_no];
    end
    always_ff @(posedge s_clk or posedge buffer_reset)
        if(buffer_reset)begin accepted<=0;retired_meta<=0;retired_sync<=0;end
        else begin
            if(s_axis_tvalid && s_axis_tready)accepted<=accepted+1'b1;
            retired_meta<=retired_gray;retired_sync<=retired_meta;
        end
    always_ff @(posedge m_clk or posedge buffer_reset)
        if(buffer_reset)begin retired<=0;retired_gray<=0;end
        else if(consume)begin retired<=retired_next;retired_gray<=retired_next^(retired_next>>1);end
    wire [COUNT_W-1:0] outstanding=accepted-retired_binary;
    assign wr_level_words = {{(32-COUNT_W){1'b0}},outstanding};
    assign rd_level_words = {{(32-COUNT_W){1'b0}},rd_data_count[0]}+
                            {30'd0,storage_bank[0].prefetch_count};

    // Every bank advances on the same accepted beat. Waiting for ALL banks
    // through reset and flag synchronization preserves data/sideband identity.
    // Each bank has its own internal BRAM enable/reset distribution tree.
    assign fifo_full=|bank_full;
    assign fifo_empty=|prefetch_empty;
    genvar bank;
    generate for(bank=0;bank<BANKS;bank=bank+1) begin: storage_bank
    // Two local slots decouple descriptor pairing/backpressure from the XPM
    // read enable. In particular, no BRAM output bit can feed a BRAM enable
    // through the "new descriptor" decision. A full buffer may only restart
    // on the following cycle; the other slot sustains one beat per clock.
    // Keep the small control copies local to each physical storage bank.
    (* DONT_TOUCH="true" *) logic [1:0] prefetch_count;
    (* DONT_TOUCH="true" *) logic prefetch_wr_ptr,prefetch_rd_ptr;
    logic [BANK_W-1:0] prefetch_data[0:1];
    wire prefetch_push=rd_enabled && !raw_empty && !prefetch_full[bank];
    assign prefetch_full[bank]=prefetch_count==2;
    assign prefetch_empty[bank]=prefetch_count==0;
    assign buffered_dout[bank*BANK_W+:BANK_W]=prefetch_data[prefetch_rd_ptr];
    always_ff @(posedge m_clk or posedge buffer_reset)begin
        if(buffer_reset)begin prefetch_count<=0;prefetch_wr_ptr<=0;prefetch_rd_ptr<=0;end
        else begin
            if(prefetch_push)prefetch_wr_ptr<=!prefetch_wr_ptr;
            if(consume)prefetch_rd_ptr<=!prefetch_rd_ptr;
            case({prefetch_push,consume})
                2'b10:prefetch_count<=prefetch_count+1'b1;
                2'b01:prefetch_count<=prefetch_count-1'b1;
                default:begin end
            endcase
        end
    end
    always_ff @(posedge m_clk)if(prefetch_push)
        prefetch_data[prefetch_wr_ptr]<=fifo_dout[bank*BANK_W+:BANK_W];
`ifndef SYNTHESIS
    always @(posedge m_clk)if(!buffer_reset)begin
        if(prefetch_count!==storage_bank[0].prefetch_count ||
           prefetch_push!==(rd_enabled && !raw_empty && !prefetch_full[0]))
            $fatal(1,"FIFO prefetch banks lost atomic ownership");
        if(consume && prefetch_empty[bank])$fatal(1,"FIFO prefetch underflow");
    end
`endif
    xpm_fifo_async #(
        // Zero means automatic, not disabled. Keep independent-clock RAM
        // banks off dedicated depth cascades that can cross clock regions.
        .CASCADE_HEIGHT(1),
        .CDC_SYNC_STAGES(2),
        .DOUT_RESET_VALUE("0"),
        .ECC_MODE("no_ecc"),
        .FIFO_MEMORY_TYPE(MEMORY_TYPE),
        .FIFO_READ_LATENCY(1),
        .FIFO_WRITE_DEPTH(DEPTH),
        .FULL_RESET_VALUE(0),
        .PROG_EMPTY_THRESH(10),
        .PROG_FULL_THRESH(DEPTH - 10),
        .RD_DATA_COUNT_WIDTH(COUNT_W),
        .READ_DATA_WIDTH(BANK_W),
        .READ_MODE("fwft"),
        .RELATED_CLOCKS(0),
        .SIM_ASSERT_CHK(0),
        .USE_ADV_FEATURES("0707"),
        .WAKEUP_TIME(0),
        .WRITE_DATA_WIDTH(BANK_W),
        .WR_DATA_COUNT_WIDTH(COUNT_W)
    ) u_fifo (
        .almost_empty(),
        .almost_full(),
        .data_valid(),
        .dbiterr(),
        .dout(fifo_dout[bank*BANK_W+:BANK_W]),
        .empty(bank_empty[bank]),
        .full(bank_full[bank]),
        .overflow(),
        .prog_empty(),
        .prog_full(),
        .rd_data_count(rd_data_count[bank]),
        .rd_rst_busy(rd_rst_busy[bank]),
        .sbiterr(),
        .underflow(),
        .wr_ack(),
        .wr_data_count(wr_data_count[bank]),
        .wr_rst_busy(wr_rst_busy[bank]),
        .din(fifo_din[bank*BANK_W+:BANK_W]),
        .injectdbiterr(1'b0),
        .injectsbiterr(1'b0),
        .rd_clk(m_clk),
        .rd_en(prefetch_push),
        .rst(fifo_rst),
        .sleep(1'b0),
        .wr_clk(s_clk),
        .wr_en(s_axis_tvalid && s_axis_tready)
    );

    end endgenerate
endmodule

// Lossless separation of SPEC descriptions from per-beat payload/status.
// A descriptor token is emitted whenever any descriptor bit changes. A single
// "new description" bit in the data stream pairs the two ordered FIFOs; no
// reusable slot/index can alias a still-in-flight frame. The first accepted
// beat after either-domain clear always carries a new descriptor.
module axis_spec_descriptor_fifo #(
    parameter integer DEPTH=4096,COUNT_W=13,DESC_DEPTH=64,SIDE_W=704
)(
    input wire s_clk,s_rst_n,s_clear,
    input wire [1023:0] s_axis_tdata,
    input wire [SIDE_W-1:0] s_axis_tside,
    input wire s_axis_tvalid,output wire s_axis_tready,
    input wire m_clk,m_rst_n,m_clear,
    output wire [1023:0] m_axis_tdata,
    output wire [SIDE_W-1:0] m_axis_tside,
    output wire m_axis_tvalid,input wire m_axis_tready,
    output wire [31:0] wr_level_words,rd_level_words,
    output wire fifo_full,fifo_empty
);
    localparam integer DESC_W=SIDE_W-160;
    // 512-bit correction sideband starts at bit 192. Its validity word
    // [255:224] may change for each group of four bins (e.g. saturation).
    // Keep that word and all packet/config/status fields in every data beat.
    wire [DESC_W-1:0] input_desc={s_axis_tside[SIDE_W-1:448],s_axis_tside[415:192],s_axis_tside[63:0]};
    wire [159:0] input_live={s_axis_tside[447:416],s_axis_tside[191:64]};
    wire reset_any=!s_rst_n || !m_rst_n || s_clear || m_clear;
    logic have_desc,pipe_valid,pipe_new;
    logic [DESC_W-1:0] last_desc,pipe_desc;
    logic [159:0] pipe_live;
    logic [1023:0] pipe_data;
    wire data_wr_ready,desc_wr_ready,data_rd_valid,desc_rd_valid;
    wire [31:0] data_wr_count;
    wire pipe_pop=pipe_valid && data_wr_ready && (!pipe_new || desc_wr_ready);
    assign s_axis_tready=!reset_any && (!pipe_valid || pipe_pop);
    wire accept=s_axis_tvalid && s_axis_tready;
    always_ff @(posedge s_clk or posedge reset_any) begin
        if(reset_any) begin have_desc<=0;pipe_valid<=0;pipe_new<=0;end
        else begin
            if(pipe_pop) pipe_valid<=0;
            if(accept) begin
                have_desc<=1;pipe_valid<=1;
                pipe_new<=!have_desc || input_desc!=last_desc;
            end
        end
    end
    always_ff @(posedge s_clk) if(accept) begin
        pipe_data<=s_axis_tdata;pipe_live<=input_live;
        pipe_desc<=input_desc;last_desc<=input_desc;
    end
    wire [160:0] read_live;
    wire [DESC_W-1:0] read_desc;
    logic [DESC_W-1:0] held_desc;
    logic held_valid;
    wire new_desc=read_live[160];
    wire paired=new_desc ? desc_rd_valid : held_valid;
    assign m_axis_tvalid=data_rd_valid && paired;
    wire consume=m_axis_tvalid && m_axis_tready;
    always_ff @(posedge m_clk or posedge reset_any) begin
        if(reset_any) held_valid<=0;
        else if(consume && new_desc) held_valid<=1;
    end
    always_ff @(posedge m_clk) if(consume && new_desc) held_desc<=read_desc;
    wire [DESC_W-1:0] selected_desc=new_desc ? read_desc : held_desc;
    assign m_axis_tside={selected_desc[DESC_W-1:288],read_live[159:128],
                        selected_desc[287:64],read_live[127:0],selected_desc[63:0]};
    // Occupancy includes the elastic input stage, so the PFB reservation
    // calculation remains conservative with respect to all outstanding data.
    assign wr_level_words=data_wr_count+{31'd0,pipe_valid};
    assign fifo_full=!s_axis_tready;
    assign fifo_empty=!m_axis_tvalid;
    axis_sideband_async_fifo #(.DATA_W(1024),.SIDE_W(161),.DEPTH(DEPTH),
        .COUNT_W(COUNT_W),.BANKS(8)) data_fifo(
        .s_clk(s_clk),.s_rst_n(s_rst_n),.s_clear(s_clear),
        .s_axis_tdata(pipe_data),.s_axis_tside({pipe_new,pipe_live}),
        .s_axis_tvalid(pipe_valid && (!pipe_new || desc_wr_ready)),.s_axis_tready(data_wr_ready),
        .m_clk(m_clk),.m_rst_n(m_rst_n),.m_clear(m_clear),
        .m_axis_tdata(m_axis_tdata),.m_axis_tside(read_live),.m_axis_tvalid(data_rd_valid),
        .m_axis_tready(m_axis_tready && paired),
        .wr_level_words(data_wr_count),.rd_level_words(rd_level_words),.fifo_full(),.fifo_empty());
    axis_sideband_async_fifo #(.DATA_W(DESC_W),.SIDE_W(1),.DEPTH(DESC_DEPTH),
        .COUNT_W($clog2(DESC_DEPTH)+1),.MEMORY_TYPE("distributed")) descriptor_fifo(
        .s_clk(s_clk),.s_rst_n(s_rst_n),.s_clear(s_clear),
        .s_axis_tdata(pipe_desc),.s_axis_tside(1'b0),
        .s_axis_tvalid(pipe_valid && pipe_new && data_wr_ready),.s_axis_tready(desc_wr_ready),
        .m_clk(m_clk),.m_rst_n(m_rst_n),.m_clear(m_clear),
        .m_axis_tdata(read_desc),.m_axis_tside(),.m_axis_tvalid(desc_rd_valid),
        .m_axis_tready(consume && new_desc),
        .wr_level_words(),.rd_level_words(),.fifo_full(),.fifo_empty());
endmodule
// CMAC's reset is already synchronous to its TX clock, but distributing it
// directly to thousands of CLR and enable pins creates a device-wide recovery
// path. Assert immediately, qualify release, then drive independent local
// leaves with identical latency. Only this small tree sees the raw reset.
// Keep leaf registers distinct; downstream paths remain normally timed.
module t510_cmac_reset_tree #(parameter integer LEAVES=21)(
    input wire clk,raw_rst_n,
    output wire [LEAVES-1:0] local_rst_n
);
    (* ASYNC_REG="TRUE", SHREG_EXTRACT="NO" *) logic [1:0] release_hold=2'b11;
    always_ff @(posedge clk or negedge raw_rst_n)
        if(!raw_rst_n) release_hold<=2'b11;
        else release_hold<={release_hold[0],1'b0};
    genvar leaf;
    generate for(leaf=0;leaf<LEAVES;leaf=leaf+1) begin: branch
        (* DONT_TOUCH="true" *) logic hold_reset=1'b1;
        always_ff @(posedge clk or negedge raw_rst_n)
            if(!raw_rst_n) hold_reset<=1'b1;
            else hold_reset<=release_hold[1];
        assign local_rst_n[leaf]=!hold_reset;
    end endgenerate
endmodule

// ADC-domain coarse correction to the fast channelizer: data and immutable
// frame parameters are transported independently without a 2432-bit deep FIFO.
module axis_correction_descriptor_fifo #(
    parameter integer DEPTH=4096,COUNT_W=13,DESC_DEPTH=64,SIDE_W=1408
)(
    input wire s_clk,s_rst_n,s_clear,
    input wire [1023:0] s_axis_tdata,
    input wire [SIDE_W-1:0] s_axis_tside,
    input wire s_axis_tvalid,output wire s_axis_tready,
    input wire m_clk,m_rst_n,m_clear,
    output wire [1023:0] m_axis_tdata,
    output wire [SIDE_W-1:0] m_axis_tside,
    output wire m_axis_tvalid,input wire m_axis_tready,
    output wire [31:0] wr_level_words,rd_level_words,
    output wire fifo_full,fifo_empty
);
    localparam integer DESC_W=SIDE_W-96;
    // Input sideband is {extra[1343:0],sample0[63:0]}. The timestamp
    // advances every beat; history/validity flags can also change within a
    // frame. Keep both live, and queue all other parameter bits losslessly.
    wire [DESC_W-1:0] input_desc={s_axis_tside[SIDE_W-1:320],s_axis_tside[287:64]};
    wire [95:0] input_live={s_axis_tside[319:288],s_axis_tside[63:0]};
    wire reset_any=!s_rst_n || !m_rst_n || s_clear || m_clear;
    logic have_desc,pipe_valid,pipe_new;
    logic [DESC_W-1:0] last_desc,pipe_desc;
    logic [95:0] pipe_live;
    logic [1023:0] pipe_data;
    wire data_wr_ready,desc_wr_ready,data_rd_valid,desc_rd_valid;
    wire [31:0] data_wr_count;
    wire pipe_pop=pipe_valid && data_wr_ready && (!pipe_new || desc_wr_ready);
    assign s_axis_tready=!reset_any && (!pipe_valid || pipe_pop);
    wire accept=s_axis_tvalid && s_axis_tready;
    always_ff @(posedge s_clk or posedge reset_any) begin
        if(reset_any) begin have_desc<=0;pipe_valid<=0;pipe_new<=0;end
        else begin
            if(pipe_pop) pipe_valid<=0;
            if(accept) begin
                have_desc<=1;pipe_valid<=1;
                pipe_new<=!have_desc || input_desc!=last_desc;
            end
        end
    end
    always_ff @(posedge s_clk) if(accept) begin
        pipe_data<=s_axis_tdata;pipe_live<=input_live;
        pipe_desc<=input_desc;last_desc<=input_desc;
    end
    wire [96:0] read_live;
    wire [DESC_W-1:0] read_desc;
    logic [DESC_W-1:0] held_desc;
    logic held_valid;
    wire new_desc=read_live[96];
    wire paired=new_desc ? desc_rd_valid : held_valid;
    assign m_axis_tvalid=data_rd_valid && paired;
    wire consume=m_axis_tvalid && m_axis_tready;
    always_ff @(posedge m_clk or posedge reset_any) begin
        if(reset_any) held_valid<=0;
        else if(consume && new_desc) held_valid<=1;
    end
    always_ff @(posedge m_clk) if(consume && new_desc) held_desc<=read_desc;
    wire [DESC_W-1:0] selected_desc=new_desc ? read_desc : held_desc;
    assign m_axis_tside={selected_desc[DESC_W-1:224],read_live[95:64],
                        selected_desc[223:0],read_live[63:0]};
    // Occupancy includes the elastic input stage, so the PFB reservation
    // calculation remains conservative with respect to all outstanding data.
    assign wr_level_words=data_wr_count+{31'd0,pipe_valid};
    assign fifo_full=!s_axis_tready;
    assign fifo_empty=!m_axis_tvalid;
    axis_sideband_async_fifo #(.DATA_W(1024),.SIDE_W(97),.DEPTH(DEPTH),
        .COUNT_W(COUNT_W),.BANKS(4)) data_fifo(
        .s_clk(s_clk),.s_rst_n(s_rst_n),.s_clear(s_clear),
        .s_axis_tdata(pipe_data),.s_axis_tside({pipe_new,pipe_live}),
        .s_axis_tvalid(pipe_valid && (!pipe_new || desc_wr_ready)),.s_axis_tready(data_wr_ready),
        .m_clk(m_clk),.m_rst_n(m_rst_n),.m_clear(m_clear),
        .m_axis_tdata(m_axis_tdata),.m_axis_tside(read_live),.m_axis_tvalid(data_rd_valid),
        .m_axis_tready(m_axis_tready && paired),
        .wr_level_words(data_wr_count),.rd_level_words(rd_level_words),.fifo_full(),.fifo_empty());
    axis_sideband_async_fifo #(.DATA_W(DESC_W),.SIDE_W(1),.DEPTH(DESC_DEPTH),
        .COUNT_W($clog2(DESC_DEPTH)+1),.BANKS(8),.MEMORY_TYPE("distributed")) descriptor_fifo(
        .s_clk(s_clk),.s_rst_n(s_rst_n),.s_clear(s_clear),
        .s_axis_tdata(pipe_desc),.s_axis_tside(1'b0),
        .s_axis_tvalid(pipe_valid && pipe_new && data_wr_ready),.s_axis_tready(desc_wr_ready),
        .m_clk(m_clk),.m_rst_n(m_rst_n),.m_clear(m_clear),
        .m_axis_tdata(read_desc),.m_axis_tside(),.m_axis_tvalid(desc_rd_valid),
        .m_axis_tready(consume && new_desc),
        .wr_level_words(),.rd_level_words(),.fifo_full(),.fifo_empty());
endmodule
`default_nettype wire
