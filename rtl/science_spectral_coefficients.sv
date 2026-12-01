`default_nettype none
// Immutable frame metadata -> one coefficient per ADC and FFT bin each clock.
// Metadata 0:255 is the v4 correction identity, 256:511 the v5 extension,
// 512:767 signed Q16.16 residuals, 768:1279 centre phase, bit1280 dynamic.
module science_spectral_coefficients #(parameter integer SIDE_W=1408) (
    input wire clk, rst_n, clear,
    input wire [255:0] s_data, input wire [11:0] s_bin,
    input wire [SIDE_W-1:0] s_side, input wire s_valid, s_last,
    output wire [255:0] m_data, output wire [11:0] m_bin,
    output wire [SIDE_W-1:0] m_side, output wire m_valid, m_last,
    output wire [143:0] coefficients_re, coefficients_im
);
    localparam integer DELAY=29;
    logic [255:0] data_pipe[0:DELAY-1];
    logic [11:0] bin_pipe[0:DELAY-1];
    logic [SIDE_W-1:0] side_pipe[0:DELAY-1];
    logic [DELAY-1:0] last_pipe;
    logic ingress_valid, valid0, valid1;
    wire [7:0] coefficient_valid;
    // The frame identity comes from a distributed RAM/mux. Land it before
    // the per-lane DSP multiply; keep the entire beat on the same pipeline.
    wire signed [12:0] signed_bin={bin_pipe[0][11],bin_pipe[0]};
    genvar g;
    generate for(g=0;g<8;g=g+1) begin : lane
        logic signed [29:0] bin_delay;
        logic [63:0] centre, angle;
        wire signed [16:0] fine=side_pipe[0][64+512+g*32+:17];
        wire signed [63:0] product={{34{bin_delay[29]}},bin_delay};
        always_ff @(posedge clk) begin
            bin_delay<=fine*signed_bin;
            centre<=side_pipe[0][64+768+g*64+:64];
            angle<=centre-(product<<36);
        end
        science_cordic u_cordic(.clk(clk),.rst_n(rst_n),.clear(clear),
            .s_valid(valid1),.phase_u64(angle),.m_valid(coefficient_valid[g]),
            .cos_q16(coefficients_re[g*18+:18]),.sin_q16(coefficients_im[g*18+:18]));
    end endgenerate
    integer j;
    always_ff @(posedge clk) begin
        data_pipe[0]<=s_data; bin_pipe[0]<=s_bin; side_pipe[0]<=s_side;
        for(j=1;j<DELAY;j=j+1) begin
            data_pipe[j]<=data_pipe[j-1]; bin_pipe[j]<=bin_pipe[j-1]; side_pipe[j]<=side_pipe[j-1];
        end
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin ingress_valid<=0; valid0<=0; valid1<=0; last_pipe<=0; end
        else if(clear) begin ingress_valid<=0; valid0<=0; valid1<=0; last_pipe<=0; end
        else begin ingress_valid<=s_valid; valid0<=ingress_valid; valid1<=valid0; last_pipe<={last_pipe[DELAY-2:0],s_last}; end
    end
    assign m_data=data_pipe[DELAY-1]; assign m_bin=bin_pipe[DELAY-1];
    assign m_side=side_pipe[DELAY-1]; assign m_valid=coefficient_valid[0]; assign m_last=last_pipe[DELAY-1];
endmodule
`default_nettype wire
