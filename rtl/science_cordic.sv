`default_nettype none
// Full-throughput CORDIC: one new rotation each clock. Coefficients are signed
// Q2.16; no combinational chain of micro-rotations. LATENCY is 26 rising edges
// including input acceptance and registered output. Cardinal angles are exact.
module science_cordic (
    input wire clk, rst_n, clear, s_valid,
    input wire [63:0] phase_u64,
    output logic m_valid,
    output logic signed [17:0] cos_q16, sin_q16
);
    localparam integer STAGES=24;
    // Spare DSP ALUs replace the fabric coordinate carry chains without
    // changing the number of pipeline stages or the 32-bit wrap semantics.
    (* use_dsp="yes" *) logic signed [31:0] x[0:STAGES], y[0:STAGES];
    logic signed [31:0] z[0:STAGES];
    logic [STAGES:0] valid, cardinal;
    logic [1:0] quadrant[0:STAGES];
    function automatic signed [31:0] atan_turns(input integer index);
        begin case(index)
            0: atan_turns=32'sd536870912;
            1: atan_turns=32'sd316933406;
            2: atan_turns=32'sd167458907;
            3: atan_turns=32'sd85004756;
            4: atan_turns=32'sd42667331;
            5: atan_turns=32'sd21354465;
            6: atan_turns=32'sd10679838;
            7: atan_turns=32'sd5340245;
            8: atan_turns=32'sd2670163;
            9: atan_turns=32'sd1335087;
            10: atan_turns=32'sd667544;
            11: atan_turns=32'sd333772;
            12: atan_turns=32'sd166886;
            13: atan_turns=32'sd83443;
            14: atan_turns=32'sd41722;
            15: atan_turns=32'sd20861;
            16: atan_turns=32'sd10430;
            17: atan_turns=32'sd5215;
            18: atan_turns=32'sd2608;
            19: atan_turns=32'sd1304;
            20: atan_turns=32'sd652;
            21: atan_turns=32'sd326;
            22: atan_turns=32'sd163;
            23: atan_turns=32'sd81;
            default: atan_turns=0;
        endcase end
    endfunction
    function automatic signed [17:0] rounded(input signed [31:0] value);
        begin
            rounded=$signed(value >>> 14) + ((value[13] && (!value[31] || |value[12:0])) ? 18'sd1 : 18'sd0);
        end
    endfunction
    wire flip=phase_u64[63:62] == 1 || phase_u64[63:62] == 2;
    always_ff @(posedge clk) begin
        x[0]<=flip ? -32'sd652032874 : 32'sd652032874;
        y[0]<=0; z[0]<=phase_u64[63:32] - (flip ? 32'h80000000 : 32'd0);
        cardinal[0]<=phase_u64[61:32] == 0; quadrant[0]<=phase_u64[63:62];
    end
    genvar g;
    generate for(g=0;g<STAGES;g=g+1) begin : iteration
        // Explicit two's-complement add/subtract permits one DSP ALU per
        // coordinate even with production resource sharing disabled. All
        // operations still wrap at exactly 32 bits.
        wire subtract_x = !z[g][31];
        wire subtract_y = z[g][31];
        wire [31:0] x_operand = $signed(y[g]) >>> g;
        wire [31:0] y_operand = $signed(x[g]) >>> g;
        wire [31:0] z_operand = z[g][31] ? atan_turns(g) : -atan_turns(g);
        always_ff @(posedge clk) begin
            x[g+1] <= x[g] + (x_operand ^ {32{subtract_x}}) + subtract_x;
            y[g+1] <= y[g] + (y_operand ^ {32{subtract_y}}) + subtract_y;
            z[g+1] <= z[g] + z_operand;
            cardinal[g+1]<=cardinal[g]; quadrant[g+1]<=quadrant[g];
        end
    end endgenerate
    always_ff @(posedge clk) begin
        if (cardinal[STAGES]) begin
            case(quadrant[STAGES])
                0: begin cos_q16<=18'sd65536; sin_q16<=0; end
                1: begin cos_q16<=0; sin_q16<=18'sd65536; end
                2: begin cos_q16<=-18'sd65536; sin_q16<=0; end
                3: begin cos_q16<=0; sin_q16<=-18'sd65536; end
            endcase
        end else begin cos_q16<=rounded(x[STAGES]); sin_q16<=rounded(y[STAGES]); end
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin valid<=0; m_valid<=0; end
        else if(clear) begin valid<=0; m_valid<=0; end
        else begin valid<={valid[STAGES-1:0],s_valid}; m_valid<=valid[STAGES]; end
    end
endmodule
`default_nettype wire
