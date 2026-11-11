`timescale 1ns/1ps
`default_nettype none
module tb_science_fraction_rom;
    reg clk=0;
    always #5 clk=~clk;
    reg [11:0] phase_a=0,phase_b=0;
    wire [287:0] coefficients_a,coefficients_b;
    reg [17:0] reference_coefficients [0:65535];
    science_source_fraction_rom dut (.*);
    integer phase,tap;
    initial begin
        $readmemh("rtl/science_source_fraction.mem",reference_coefficients);
        // Both ports visit every phase, using different independent addresses.
        for(phase=0;phase<4096;phase=phase+1) begin
            @(negedge clk);
            phase_a=phase; phase_b=(109*phase+17)%4096;
            @(posedge clk); #1;
            for(tap=0;tap<16;tap=tap+1) begin
                if(coefficients_a[18*tap +: 18]!==reference_coefficients[phase_a*16+tap])
                    $fatal(1,"port A mismatch phase %0d tap %0d",phase_a,tap);
                if(coefficients_b[18*tap +: 18]!==reference_coefficients[phase_b*16+tap])
                    $fatal(1,"port B mismatch phase %0d tap %0d",phase_b,tap);
            end
        end
        $display("PASS: all 4096 phases x 16 taps x 2 ports, unchanged one-cycle latency");
        $finish;
    end
endmodule
`default_nettype wire
