`default_nettype none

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

    wire                 fifo_rst = !s_rst_n || !m_rst_n || s_clear || m_clear;
    wire [BANKS*BANK_W-1:0] fifo_din = {{(BANKS*BANK_W-FIFO_W){1'b0}}, s_axis_tside, s_axis_tdata};
    wire [BANKS*BANK_W-1:0] fifo_dout;
    wire [BANKS-1:0] wr_rst_busy, bank_full;
    wire [BANKS-1:0] rd_rst_busy, bank_empty;
    wire [COUNT_W-1:0] wr_data_count[0:BANKS-1];
    wire [COUNT_W-1:0] rd_data_count[0:BANKS-1];

    assign s_axis_tready = !fifo_full && !(|wr_rst_busy);
    assign m_axis_tvalid = !fifo_empty && !(|rd_rst_busy);
    assign m_axis_tdata = fifo_dout[0 +: DATA_W];
    assign m_axis_tside = fifo_dout[DATA_W +: SIDE_W];
    assign wr_level_words = {{(32-COUNT_W){1'b0}}, wr_data_count[0]};
    assign rd_level_words = {{(32-COUNT_W){1'b0}}, rd_data_count[0]};

    // Every bank advances on the same accepted beat. Waiting for ALL banks
    // through reset and flag synchronization preserves data/sideband identity.
    // Each bank has its own internal BRAM enable/reset distribution tree.
    assign fifo_full=|bank_full;
    assign fifo_empty=|bank_empty;
    genvar bank;
    generate for(bank=0;bank<BANKS;bank=bank+1) begin: storage_bank
    xpm_fifo_async #(
        .CASCADE_HEIGHT(0),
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
        .rd_en(m_axis_tvalid && m_axis_tready),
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
    parameter integer DEPTH=4096,COUNT_W=13,DESC_DEPTH=64
)(
    input wire s_clk,s_rst_n,s_clear,
    input wire [1023:0] s_axis_tdata,
    input wire [703:0] s_axis_tside,
    input wire s_axis_tvalid,output wire s_axis_tready,
    input wire m_clk,m_rst_n,m_clear,
    output wire [1023:0] m_axis_tdata,
    output wire [703:0] m_axis_tside,
    output wire m_axis_tvalid,input wire m_axis_tready,
    output wire [31:0] wr_level_words,rd_level_words,
    output wire fifo_full,fifo_empty
);
    // 512-bit correction sideband starts at bit 192. Its validity word
    // [255:224] may change for each group of four bins (e.g. saturation).
    // Keep that word and all packet/config/status fields in every data beat.
    wire [543:0] input_desc={s_axis_tside[703:448],s_axis_tside[415:192],s_axis_tside[63:0]};
    wire [159:0] input_live={s_axis_tside[447:416],s_axis_tside[191:64]};
    wire reset_any=!s_rst_n || !m_rst_n || s_clear || m_clear;
    logic have_desc,pipe_valid,pipe_new;
    logic [543:0] last_desc,pipe_desc;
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
    wire [543:0] read_desc;
    logic [543:0] held_desc;
    logic held_valid;
    wire new_desc=read_live[160];
    wire paired=new_desc ? desc_rd_valid : held_valid;
    assign m_axis_tvalid=!reset_any && data_rd_valid && paired;
    wire consume=m_axis_tvalid && m_axis_tready;
    always_ff @(posedge m_clk or posedge reset_any) begin
        if(reset_any) held_valid<=0;
        else if(consume && new_desc) held_valid<=1;
    end
    always_ff @(posedge m_clk) if(consume && new_desc) held_desc<=read_desc;
    wire [543:0] selected_desc=new_desc ? read_desc : held_desc;
    assign m_axis_tside={selected_desc[543:288],read_live[159:128],
                        selected_desc[287:64],read_live[127:0],selected_desc[63:0]};
    // Occupancy includes the elastic input stage, so the PFB reservation
    // calculation remains conservative with respect to all outstanding data.
    assign wr_level_words=data_wr_count+{31'd0,pipe_valid};
    assign fifo_full=!s_axis_tready;
    assign fifo_empty=!m_axis_tvalid;
    axis_sideband_async_fifo #(.DATA_W(1024),.SIDE_W(161),.DEPTH(DEPTH),
        .COUNT_W(COUNT_W),.BANKS(4)) data_fifo(
        .s_clk(s_clk),.s_rst_n(s_rst_n),.s_clear(s_clear),
        .s_axis_tdata(pipe_data),.s_axis_tside({pipe_new,pipe_live}),
        .s_axis_tvalid(pipe_valid && !reset_any && (!pipe_new || desc_wr_ready)),.s_axis_tready(data_wr_ready),
        .m_clk(m_clk),.m_rst_n(m_rst_n),.m_clear(m_clear),
        .m_axis_tdata(m_axis_tdata),.m_axis_tside(read_live),.m_axis_tvalid(data_rd_valid),
        .m_axis_tready(m_axis_tready && paired && !reset_any),
        .wr_level_words(data_wr_count),.rd_level_words(rd_level_words),.fifo_full(),.fifo_empty());
    axis_sideband_async_fifo #(.DATA_W(544),.SIDE_W(1),.DEPTH(DESC_DEPTH),
        .COUNT_W($clog2(DESC_DEPTH)+1),.MEMORY_TYPE("distributed")) descriptor_fifo(
        .s_clk(s_clk),.s_rst_n(s_rst_n),.s_clear(s_clear),
        .s_axis_tdata(pipe_desc),.s_axis_tside(1'b0),
        .s_axis_tvalid(pipe_valid && pipe_new && data_wr_ready && !reset_any),.s_axis_tready(desc_wr_ready),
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
    parameter integer DEPTH=4096,COUNT_W=13,DESC_DEPTH=64
)(
    input wire s_clk,s_rst_n,s_clear,
    input wire [1023:0] s_axis_tdata,
    input wire [1407:0] s_axis_tside,
    input wire s_axis_tvalid,output wire s_axis_tready,
    input wire m_clk,m_rst_n,m_clear,
    output wire [1023:0] m_axis_tdata,
    output wire [1407:0] m_axis_tside,
    output wire m_axis_tvalid,input wire m_axis_tready,
    output wire [31:0] wr_level_words,rd_level_words,
    output wire fifo_full,fifo_empty
);
    // Input sideband is {extra[1343:0],sample0[63:0]}. The timestamp
    // advances every beat; history/validity flags can also change within a
    // frame. Keep both live, and queue all other parameter bits losslessly.
    wire [1311:0] input_desc={s_axis_tside[1407:320],s_axis_tside[287:64]};
    wire [95:0] input_live={s_axis_tside[319:288],s_axis_tside[63:0]};
    wire reset_any=!s_rst_n || !m_rst_n || s_clear || m_clear;
    logic have_desc,pipe_valid,pipe_new;
    logic [1311:0] last_desc,pipe_desc;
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
    wire [1311:0] read_desc;
    logic [1311:0] held_desc;
    logic held_valid;
    wire new_desc=read_live[96];
    wire paired=new_desc ? desc_rd_valid : held_valid;
    assign m_axis_tvalid=!reset_any && data_rd_valid && paired;
    wire consume=m_axis_tvalid && m_axis_tready;
    always_ff @(posedge m_clk or posedge reset_any) begin
        if(reset_any) held_valid<=0;
        else if(consume && new_desc) held_valid<=1;
    end
    always_ff @(posedge m_clk) if(consume && new_desc) held_desc<=read_desc;
    wire [1311:0] selected_desc=new_desc ? read_desc : held_desc;
    assign m_axis_tside={selected_desc[1311:224],read_live[95:64],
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
        .s_axis_tvalid(pipe_valid && !reset_any && (!pipe_new || desc_wr_ready)),.s_axis_tready(data_wr_ready),
        .m_clk(m_clk),.m_rst_n(m_rst_n),.m_clear(m_clear),
        .m_axis_tdata(m_axis_tdata),.m_axis_tside(read_live),.m_axis_tvalid(data_rd_valid),
        .m_axis_tready(m_axis_tready && paired && !reset_any),
        .wr_level_words(data_wr_count),.rd_level_words(rd_level_words),.fifo_full(),.fifo_empty());
    axis_sideband_async_fifo #(.DATA_W(1312),.SIDE_W(1),.DEPTH(DESC_DEPTH),
        .COUNT_W($clog2(DESC_DEPTH)+1),.MEMORY_TYPE("distributed")) descriptor_fifo(
        .s_clk(s_clk),.s_rst_n(s_rst_n),.s_clear(s_clear),
        .s_axis_tdata(pipe_desc),.s_axis_tside(1'b0),
        .s_axis_tvalid(pipe_valid && pipe_new && data_wr_ready && !reset_any),.s_axis_tready(desc_wr_ready),
        .m_clk(m_clk),.m_rst_n(m_rst_n),.m_clear(m_clear),
        .m_axis_tdata(read_desc),.m_axis_tside(),.m_axis_tvalid(desc_rd_valid),
        .m_axis_tready(consume && new_desc),
        .wr_level_words(),.rd_level_words(),.fifo_full(),.fifo_empty());
endmodule
`default_nettype wire
