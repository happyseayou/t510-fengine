// Exact eight-port DDS comparison against independent trigonometric samples,
// and exhaustive fractional residues at signed Q16 rounding boundaries.
`timescale 1ns/1ps
module tb_dac_packing;
    reg clk=0, rst_n=0;
    reg [31:0] epoch=0, previous_epoch=0, rng=32'hc039a;
    reg [7:0] enable_mask;
    reg [255:0] phase0, inject, step;
    reg [127:0] amplitude;
    reg [15:0] mode;
    reg [31:0] accumulator[0:7];
    wire [127:0] word_out[0:7];
    wire ready;
    t510_dac_loopback_source dut(.clk(clk),.rst_n(rst_n),
        .tone_enable_mask(enable_mask),.tone_amplitude_vec(amplitude),
        .tone_phase_step_vec(step),.tone_phase0_vec(phase0),
        .tone_phase_inject_vec(inject),.tone_mode_vec(mode),.tone_phase_epoch(epoch),
        .s00_axis_tdata(word_out[0]),.s02_axis_tdata(word_out[1]),
        .s10_axis_tdata(word_out[2]),.s12_axis_tdata(word_out[3]),
        .s20_axis_tdata(word_out[4]),.s22_axis_tdata(word_out[5]),
        .s30_axis_tdata(word_out[6]),.s32_axis_tdata(word_out[7]),
        .s00_axis_tready(1'b1),.s02_axis_tready(1'b1),.s10_axis_tready(1'b1),.s12_axis_tready(1'b1),
        .s20_axis_tready(1'b1),.s22_axis_tready(1'b1),.s30_axis_tready(1'b1),.s32_axis_tready(1'b1),
        .all_dac_ready(ready));

    integer sine[0:2047];
    function automatic [15:0] scaled(input [31:0] angle, input integer amp);
        scaled=(sine[angle[31:21]] * amp) >>> 15;
    endfunction

    reg signed [35:0] product;
    wire signed [19:0] rounded;
    science_round_q16 rounding(.value(product),.rounded(rounded));
    longint signed p;
    reg [19:0] expected_round;
    integer quotient[0:7];
    reg [31:0] base, delta, pi_angle, pq_angle;
    reg [15:0] vi,vq;
    integer amp, m, beat, lane, k, bucket, residue;
    real x;
    initial begin
        for(k=0;k<2048;k=k+1) begin
            x=32767.0*$sin(6.2831853071795864769*k/2048.0);
            sine[k]=$rtoi(x+(x<0 ? -0.5 : 0.5));
        end
        for(beat=0;beat<4096;beat=beat+1) begin
            rst_n=(beat%997!=0);
            if(beat%23==0) epoch=epoch+1;
            enable_mask=beat<2048 ? 8'hff : rng[31:24];
            for(lane=0;lane<8;lane=lane+1) begin
                rng=rng*1664525+1013904223; step[lane*32+:32]=rng;
                rng=rng*1664525+1013904223; inject[lane*32+:32]=beat<2048 ? 0 : rng;
                rng=rng*1664525+1013904223; phase0[lane*32+:32]=beat<2048 ? (beat<<21) : rng;
                amplitude[lane*16+:16]=(beat<2048 || lane==0) ? 16'hffff : rng[31:16];
                mode[lane*2+:2]=(beat+lane)%4;
                if(beat<2048) step[lane*32+:32]=0;
                if(!rst_n || epoch!=previous_epoch) accumulator[lane]=0;
                else accumulator[lane]=accumulator[lane]+4*step[lane*32+:32];
            end
            previous_epoch=rst_n ? epoch : 0;
            #2;clk=1;#2;
            for(lane=0;lane<8;lane=lane+1) begin
                m=mode[lane*2+:2];amp=amplitude[lane*16+:16];
                base=accumulator[lane]+phase0[lane*32+:32]+inject[lane*32+:32];
                delta=step[lane*32+:32];
                for(k=0;k<4;k=k+1) begin
                    pi_angle=base+((m==1)?0:k*delta);
                    pq_angle=pi_angle+((m==2)?delta:(m==3)?-delta:0);
                    vi=scaled(pi_angle+32'h40000000,amp);vq=scaled(pq_angle,amp);
                    if(m>=2) vq=-vq;
                    if(!enable_mask[lane]) begin vi=0;vq=0;end
                    if(word_out[lane][32*k+:32] !== {vq,vi})
                        $fatal(1,"DDS mismatch beat=%0d lane=%0d sample=%0d mode=%0d",beat,lane,k,m);
                end
            end
            clk=0;#1;
        end
        quotient[0]=-524288;quotient[1]=-32768;quotient[2]=-2;quotient[3]=-1;
        quotient[4]=0;quotient[5]=1;quotient[6]=32767;quotient[7]=524287;
        for(bucket=0;bucket<8;bucket=bucket+1)
            for(residue=0;residue<65536;residue=residue+1) begin
                p=64'sd65536*quotient[bucket]+residue;
                product=p;
                expected_round=p<0 ? -((-p+32768)/65536) : ((p+32768)/65536);
                #1;
                if(rounded!==expected_round) $fatal(1,"round mismatch product=%0d",p);
            end
        $display("PASS fixed DDS 131072 complex samples and 524288 Q16 rounding vectors");
        $finish;
    end
endmodule
