// Bundled-data CDC: the source bank is held until both destination ACKs return.
// Snapshot buses are held until the next request; software reads after both ACKs.
module adc_gain_cdc # (parameter integer NINPUT = 8) (
    input wire clk, rst_n, request, snapshot_request,
    input wire [NINPUT*17-1:0] bank,
    input wire [NINPUT*32-1:0] clip_counts,
    output logic ack, snapshot_ack,
    output logic [NINPUT*17-1:0] active_gain,
    output logic [NINPUT*32-1:0] snapshot_counts
);
    logic initialized;
    (* ASYNC_REG = "TRUE" *) logic [1:0] req_sync, snap_sync;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            initialized <= 0; req_sync <= 0; snap_sync <= 0; ack <= 0; snapshot_ack <= 0;
            active_gain <= {NINPUT{17'd4096}}; snapshot_counts <= 0;
        end else begin
            req_sync <= {req_sync[0], request};
            snap_sync <= {snap_sync[0], snapshot_request};
            if (!initialized || req_sync[1] != ack) begin
                initialized <= 1;
                active_gain <= bank;
                ack <= req_sync[1];
            end
            if (snap_sync[1] != snapshot_ack) begin
                snapshot_counts <= clip_counts;
                snapshot_ack <= snap_sync[1];
            end
        end
    end
endmodule

// TIME IQ16 gain. Two elastic stages, one accepted beat per cycle.
module adc_time_gain # (parameter integer DATA_W = 1024, NINPUT = 8) (
    input wire clk, rst_n, clear,
    input wire [NINPUT*17-1:0] gain,
    input wire [DATA_W-1:0] s_data,
    input wire [63:0] s_sample0,
    input wire s_valid,
    output wire s_ready,
    output logic [DATA_W-1:0] m_data,
    output logic [63:0] m_sample0,
    output logic m_valid,
    input wire m_ready,
    output logic [NINPUT*32-1:0] clip_counts
);
    localparam integer COMPONENTS = DATA_W/16;
    logic signed [33:0] product [0:COMPONENTS-1];
    logic product_valid;
    logic [63:0] product_sample0;
    wire advance = !m_valid || m_ready;
    assign s_ready = advance;
    integer k, a;
    logic [34:0] magnitude, rounded;
    logic [NINPUT*32-1:0] increments;
    logic [DATA_W-1:0] rounded_data;
    always_comb begin
        increments = 0; rounded_data = 0; magnitude = 0; rounded = 0;
        for (integer j=0; j<COMPONENTS; j=j+1) begin
            magnitude = product[j][33] ? -$signed({product[j][33],product[j]})
                                                : {1'b0,product[j]};
            rounded = (magnitude + 35'd2048) >> 12;
            if ((!product[j][33] && rounded > 32767) ||
                (product[j][33] && rounded > 32768)) begin
                rounded_data[j*16+:16] = product[j][33] ? 16'h8000 : 16'h7fff;
                increments[((j/2)%NINPUT)*32+:32] = increments[((j/2)%NINPUT)*32+:32]+1;
            end else
                rounded_data[j*16+:16] = product[j][33] ? -rounded[15:0] : rounded[15:0];
        end
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            product_valid <= 0; m_valid <= 0; m_data <= 0;
            product_sample0 <= 0; m_sample0 <= 0; clip_counts <= 0;
            for (k=0;k<COMPONENTS;k=k+1) product[k] <= 0;
        end else if (clear) begin
            product_valid <= 0; m_valid <= 0; clip_counts <= 0;
        end else if (advance) begin
            product_valid <= s_valid;
            product_sample0 <= s_sample0;
            for (k=0;k<COMPONENTS;k=k+1)
                product[k] <= $signed(s_data[k*16+:16]) * $signed({1'b0,gain[((k/2)%NINPUT)*17+:17]});
            m_valid <= product_valid;
            m_data <= rounded_data; m_sample0 <= product_sample0;
            if (product_valid)
                for (a=0;a<NINPUT;a=a+1)
                    // Saturating counters never silently wrap to zero.
                    if ({1'b0,clip_counts[a*32+:32]} + {1'b0,increments[a*32+:32]} > 33'h0ffffffff)
                        clip_counts[a*32+:32] <= 32'hffffffff;
                    else clip_counts[a*32+:32] <= clip_counts[a*32+:32]+increments[a*32+:32];
        end
    end
endmodule

// Full signed 39 x unsigned 17 product in three CE-qualified stages.
// Split at bit 18 so each multiply fits one DSP48E2 (27 x 18).
module adc_spec_gain_product (
    input wire clk, ce,
    input wire signed [38:0] accumulator,
    input wire [16:0] gain,
    output logic signed [56:0] product
);
    logic signed [18:0] low_sample;
    logic signed [20:0] high_sample;
    logic signed [17:0] coefficient;
    (* use_dsp = "yes" *) logic signed [36:0] low_product;
    (* use_dsp = "yes" *) logic signed [38:0] high_product;
    always_ff @(posedge clk) if (ce) begin
        low_sample <= $signed({1'b0, accumulator[17:0]});
        high_sample <= $signed(accumulator[38:18]);
        coefficient <= $signed({1'b0,gain});
        low_product <= low_sample * coefficient;
        high_product <= high_sample * coefficient;
        product <= $signed({{20{low_product[36]}},low_product}) + $signed({high_product,18'd0});
    end
endmodule
