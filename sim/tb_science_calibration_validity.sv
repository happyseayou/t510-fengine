`timescale 1ns/1ps
module tb_science_calibration_validity;
    logic clk=0;always #5 clk=~clk;
    logic rst_n=0,calibrating=0,accepted=0;
    logic [1343:0] s_extra=0;wire [1343:0] m_extra;
    feng_source_validity_guard #(.HOLD_BEATS(8)) dut(.*);
    initial begin
        s_extra[255:224]=1;s_extra[1343:1280]=64'h12345678;
        repeat(2)@(negedge clk);rst_n=1;
        if(m_extra!==s_extra)$fatal(1,"ordinary data changed");
        calibrating=1;repeat(4)@(negedge clk);
        if(m_extra[255:224]!=2 || m_extra[1343:1280]!=64'h12345678)$fatal(1,"marker valid or metadata changed");
        calibrating=0;repeat(20)@(negedge clk);
        if(m_extra[255:224]!=2)$fatal(1,"wall clock consumed calibration history");
        accepted=1;repeat(7)@(negedge clk);
        if(m_extra[255:224]!=2)$fatal(1,"short history became valid");
        @(negedge clk);accepted=0;
        if(m_extra!==s_extra)$fatal(1,"complete history failed to recover");
        $display("PASS calibration invalidity/history/backpressure/metadata");$finish;
    end
endmodule
