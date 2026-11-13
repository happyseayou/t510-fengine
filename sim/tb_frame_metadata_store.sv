`timescale 1ns/1ps
module tb_frame_metadata_store;
    localparam integer W=1413; // include a partial final bank
    reg clk=0; always #5 clk=~clk;
    reg rst_n=0,clear=0,wr_en=0;
    reg [3:0] wr_addr=0,rd_addr=0;
    reg [W-1:0] wr_data=0;
    wire [W-1:0] rd_data;
    wire [3*W-1:0] multi_data;
    wire [11:0] multi_addr={rd_addr+4'd7,rd_addr+4'd1,rd_addr};
    reg [W-1:0] expected[0:15];
    reg [15:0] initialized=0;
    integer cycle,j,k,checks=0;
    feng_frame_metadata_store #(.WIDTH(W)) dut(.*);
    feng_frame_metadata_store #(.WIDTH(W),.READ_PORTS(3)) multi (
        .clk(clk),.rst_n(rst_n),.clear(clear),.wr_en(wr_en),
        .wr_addr(wr_addr),.wr_data(wr_data),.rd_addr(multi_addr),.rd_data(multi_data)
    );
    always @(posedge clk) begin
        if(!rst_n || clear) initialized=0;
        else if(wr_en) begin expected[wr_addr]=wr_data;initialized[wr_addr]=1;end
        #1;
        for(integer a=0;a<16;a=a+1) begin
            rd_addr=a; #0.1;
            if(initialized[a]) begin
                if(rd_data!==expected[a]) $fatal(1,"metadata mismatch address %0d cycle %0d",a,cycle);
                checks=checks+1;
            end
            for(integer port_id=0;port_id<3;port_id=port_id+1) begin
                if(initialized[multi_addr[port_id*4+:4]] &&
                   multi_data[port_id*W+:W]!==expected[multi_addr[port_id*4+:4]])
                    $fatal(1,"multiport metadata mismatch port %0d cycle %0d",port_id,cycle);
            end
        end
    end
    initial begin
        repeat(4) @(negedge clk);rst_n=1;
        for(cycle=0;cycle<900;cycle=cycle+1) begin
            @(negedge clk);
            clear=(cycle==300);rst_n=(cycle!=600);
            wr_en=(cycle<128 || cycle%5!=0) && !clear && rst_n;
            wr_addr=cycle<64 ? cycle%16 : cycle<128 ? 7 : (cycle*11)%16;
            for(j=0;j<W;j=j+1) wr_data[j]=((cycle*13+j*7)>>(j%13))&1;
        end
        @(negedge clk);wr_en=0;
        repeat(3) @(negedge clk);
        if(checks<10000) $fatal(1,"insufficient coverage %0d",checks);
        $display("PASS metadata store: %0d full-width reads, forwarding, same-address writes, wrap, gaps, reset/clear",checks);
        $finish;
    end
    initial begin #20000;$fatal(1,"timeout");end
endmodule
