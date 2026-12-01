`include "tb_common.svh"
// Fixed correction must carry the same v6 time binding as dynamic models.
module tb_feng_static_context;
    logic clk=0,rst_n=0,send=0;always #5 clk=~clk;
    logic [1855:0] context_extra;
    wire ready,valid;logic sink_ready=1;
    wire [1855:0] extra;wire [63:0] sample0;
    integer sent=0,seen=0,cycles=0;
    always_comb begin
        context_extra='0;context_extra[255:224]=1;
        context_extra[1344+:64]=18;context_extra[1408+:64]=7;
        context_extra[1472+:64]=64'h100000100;
        context_extra[1824+:32]=4;
    end
    feng_coarse_delay #(.EXTRA_W(1856),.PREPARED_REFERENCE(1),.STATIC_METADATA(1)) dut(
        .clk(clk),.rst_n(rst_n),.clear(1'b0),.request(1'b0),
        .dynamic_selected(1'b0),.dynamic_valid(1'b0),.dynamic_extra(1856'd0),
        .static_extra(context_extra),.static_source_epoch(64'd0),
        .cfg_delay(256'd0),.cfg_id(64'd0),.cfg_tag(64'd0),.cfg_crc(32'd0),
        .sample_rate_mode(2'd2),.s_data(1024'd0),.s_sample0(64'h100000100+sent*64'd4),
        .s_reference_sample0(64'h100000100+sent*64'd4-4100),
        .s_valid(send),.s_ready(ready),.m_extra(extra),.m_sample0(sample0),
        .m_valid(valid),.m_ready(sink_ready));
    always @(posedge clk)begin
        if(send && ready)sent<=sent+1;
        if(valid && sink_ready)begin
            `TB_CHECK_EQ(extra[1344+:64],64'd18,"fixed coarse path receiver session")
            `TB_CHECK_EQ(extra[1408+:64],64'd7,"fixed coarse path sky mapping")
            `TB_CHECK_EQ(extra[1472+:64],64'h100000100,"fixed coarse path sample anchor")
            `TB_CHECK_EQ(extra[1824+:32],32'd4,"fixed coarse path time flags")
            seen=seen+1;
        end
    end
    always @(negedge clk)begin cycles=cycles+1;sink_ready=cycles%9<6;end
    initial begin
        repeat(4)@(negedge clk);rst_n=1;@(negedge clk);send=1;
        wait(sent==2048);@(negedge clk);send=0;
        wait(seen==1023);repeat(20)@(negedge clk);
        `TB_PASS("tb_feng_static_context")
    end
    initial begin #100000;$fatal(1,"fixed context timeout sent %0d seen %0d",sent,seen);end
endmodule
