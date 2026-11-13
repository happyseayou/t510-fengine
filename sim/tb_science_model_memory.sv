`timescale 1ns/1ps
// Exercise every bank and address independently of the descriptor reader.
// Unrelated clocks, random per-clock read addresses and two write generations
// expose stale bank selects, latency errors and incorrect slot wrap addressing.
module tb_science_model_memory;
    reg wr_clk=0,rd_clk=0,wr_en=0,checking=0;
    always #7 wr_clk=~wr_clk;
    always #5 rd_clk=~rd_clk;
    reg [12:0] wr_addr=0,rd_addr=0;
    reg [31:0] wr_data=0;
    wire [31:0] rd_data;
    reg [31:0] expected[0:8191],pipe0,pipe1,pipe2;
    integer checks=0;
    science_model_memory dut(.*);
    always @(posedge rd_clk) begin
        pipe2=pipe1;pipe1=pipe0;pipe0=expected[rd_addr];
        #1;
        if(checking) begin
            if(rd_data!==pipe2)$fatal(1,"three-clock queue RAM mismatch at check %0d",checks);
            checks=checks+1;
        end
    end
    initial begin
        for(integer generation=0;generation<2;generation=generation+1) begin
            for(integer a=0;a<8192;a=a+1) begin
                @(negedge wr_clk);wr_en=1;wr_addr=a;
                wr_data=32'h8f357901 ^ (a*32'h123789ab) ^ (generation*32'hff052ec1);
                expected[a]=wr_data;
            end
            @(negedge wr_clk);wr_en=0;
            repeat(4)@(negedge rd_clk);checking=1;
            for(integer a=0;a<8192;a=a+1) begin
                // Interleave banks, including the last/first address boundary.
                rd_addr={a[2:0],a[12:3]};@(negedge rd_clk);
            end
            repeat(4096) begin rd_addr=$random;@(negedge rd_clk);end
            repeat(4)@(negedge rd_clk);checking=0;
        end
        $display("PASS queue RAM %0d reads: all eight banks, every address, async clocks, overwrite generations",checks);
        $finish;
    end
    initial begin #1000000;$fatal(1,"queue RAM timeout");end
endmodule
