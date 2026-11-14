`timescale 1ns/1ps
module tb_cmac_reset_tree;
    reg clk=0,clock_run=1,raw_rst_n=0;
    always #1.5515 if(clock_run) clk=~clk;
    wire [20:0] local_rst_n;
    integer release_edges=0,checks=0;
    t510_cmac_reset_tree dut(.clk(clk),.raw_rst_n(raw_rst_n),.local_rst_n(local_rst_n));
    always @(posedge clk or negedge raw_rst_n) begin
        if(!raw_rst_n) release_edges=0;
        else if(release_edges<3) release_edges=release_edges+1;
        #0.001;
        if(local_rst_n!==(release_edges==3 ? 21'h1fffff : 21'd0))
            $fatal(1,"reset leaves disagreed or released at wrong clock: edge %0d value %h",release_edges,local_rst_n);
        checks=checks+1;
    end
    initial begin
        repeat(4)@(negedge clk);raw_rst_n=1;
        repeat(6)@(negedge clk);
        // Assertion must not require a clock; short pulses restart the full
        // release delay and all communicating modules resume together.
        clock_run=0;#2;raw_rst_n=0;#0.001;
        if(local_rst_n!==0)$fatal(1,"reset assertion waited for stopped clock");
        #0.4;raw_rst_n=1;#9;
        if(local_rst_n!==0)$fatal(1,"reset released without a clock");
        clock_run=1;repeat(6)@(negedge clk);
        for(integer n=0;n<100;n=n+1)begin
            #0.37;raw_rst_n=0;#0.2;raw_rst_n=1;
            repeat(n%5+1)@(negedge clk);
        end
        repeat(6)@(negedge clk);
        $display("PASS CMAC local reset: %0d checks, identical three-clock release, immediate assertion, stopped clock and interrupted release",checks);$finish;
    end
    initial begin #10000;$fatal(1,"reset test timeout");end
endmodule
