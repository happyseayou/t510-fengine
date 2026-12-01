`timescale 1ns/1ps
module banked_fifo_case #(parameter integer SIDE_W=64)(output reg done=0);
    reg s_clk=0,m_clk=0,rst_n=0,s_clear=0,m_clear=0,send=0,drain=0;
    real source_half=2.5;
    always #(source_half) s_clk=~s_clk;
    always #3.103 m_clk=~m_clk;
    reg [1023:0] input_data=0;
    reg [SIDE_W-1:0] input_side=0;
    wire [1023:0] data4,data1;
    wire [SIDE_W-1:0] side4,side1;
    wire ready4,ready1,valid4,valid1,full4,full1;
    wire [31:0] outstanding4;
    integer sent=0,received=0,epoch=0,limit=0,cycles=0,checked=0,full_seen=0;
    reg pop_allow=0,continuous_drain=0;
    wire push=send && sent<limit && ready4 && ready1;
    wire pop=drain && pop_allow && valid4 && valid1;
    function automatic [1023:0] pattern(input integer n,input integer e);
        for(integer w=0;w<32;w=w+1) pattern[w*32+:32]=32'h3c9a75e1^(n*32+w)^(e<<24);
    endfunction
    function automatic [SIDE_W-1:0] side_pattern(input integer n,input integer e);
        for(integer w=0;w<SIDE_W/32;w=w+1) side_pattern[w*32+:32]=32'h9724ac18^(n*32+w)^(e<<24);
    endfunction
    axis_sideband_async_fifo #(.SIDE_W(SIDE_W),.DEPTH(128),.COUNT_W(8),.BANKS(4)) dut(
        .s_clk(s_clk),.s_rst_n(rst_n),.s_clear(s_clear),
        .s_axis_tdata(input_data),.s_axis_tside(input_side),.s_axis_tvalid(push),.s_axis_tready(ready4),
        .m_clk(m_clk),.m_rst_n(rst_n),.m_clear(m_clear),
        .m_axis_tdata(data4),.m_axis_tside(side4),.m_axis_tvalid(valid4),.m_axis_tready(pop),
        .wr_level_words(outstanding4),.rd_level_words(),.fifo_full(full4),.fifo_empty());
    axis_sideband_async_fifo #(.SIDE_W(SIDE_W),.DEPTH(128),.COUNT_W(8)) reference_fifo(
        .s_clk(s_clk),.s_rst_n(rst_n),.s_clear(s_clear),
        .s_axis_tdata(input_data),.s_axis_tside(input_side),.s_axis_tvalid(push),.s_axis_tready(ready1),
        .m_clk(m_clk),.m_rst_n(rst_n),.m_clear(m_clear),
        .m_axis_tdata(data1),.m_axis_tside(side1),.m_axis_tvalid(valid1),.m_axis_tready(pop),
        .wr_level_words(),.rd_level_words(),.fifo_full(full1),.fifo_empty());
    always @(negedge s_clk) begin
        input_data=pattern(sent,epoch);input_side=side_pattern(sent,epoch);
    end
    always @(posedge s_clk) if(rst_n && !s_clear && !m_clear) begin
        if(push) sent<=sent+1;
        if(full4) full_seen=full_seen+1;
        if(outstanding4<sent-received)
            $fatal(1,"write reservation hid prefetched data: count %0d outstanding %0d",outstanding4,sent-received);
    end
    always @(negedge m_clk) begin
        cycles=cycles+1;pop_allow=continuous_drain || (cycles%11<7);
    end
    reg stalled=0;
    reg [1023:0] stalled_data;
    reg [SIDE_W-1:0] stalled_side;
    always @(posedge m_clk)begin
        if(!rst_n || s_clear || m_clear)stalled=0;
        else begin
            if(stalled && valid4 && (data4!==stalled_data || side4!==stalled_side))
                $fatal(1,"prefetch output changed under backpressure");
            stalled=valid4 && !pop;
            stalled_data=data4;stalled_side=side4;
            if(continuous_drain && drain && received>0 && received<limit && (!valid4 || !valid1))
                $fatal(1,"prefetch introduced a sustained-throughput bubble");
        end
    end
    always @(posedge m_clk) if(rst_n && !s_clear && !m_clear && pop) begin
        if(data4!==pattern(received,epoch) || data1!==data4 ||
           side4!==side_pattern(received,epoch) || side1!==side4)
            $fatal(1,"banked FIFO data/sideband mismatch epoch %0d word %0d",epoch,received);
        received=received+1;checked=checked+1;
    end
    task automatic restart(input integer kind);
        @(negedge s_clk);send=0;drain=0;
        if(kind==0) rst_n=0;
        else if(kind==1) s_clear=1;
        else m_clear=1;
        repeat(20) @(negedge s_clk);
        sent=0;received=0;epoch=epoch+1;
        rst_n=1;s_clear=0;m_clear=0;
        repeat(20) @(negedge s_clk);
    endtask
    task automatic complete_segment;
        drain=1;send=1;
        wait(received==limit);
        @(negedge s_clk);send=0;
        repeat(16) @(negedge m_clk);
        if(valid4 || valid1 || sent!=limit) $fatal(1,"FIFO did not drain exactly");
    endtask
    initial begin
        restart(0);limit=300;send=1;
        repeat(400) @(negedge s_clk);
        if(!full_seen) $fatal(1,"full boundary not exercised");
        // A lagging bank must stall the whole beat, never split input identity.
        force dut.rd_rst_busy[2]=1'b1;drain=1;
        repeat(8) @(negedge m_clk);
        if(valid4 || received!=0) $fatal(1,"partial bank read accepted");
        release dut.rd_rst_busy[2];
        continuous_drain=1;
        complete_segment();
        continuous_drain=0;
        limit=sent+80;send=1;drain=0;
        repeat(100) @(negedge s_clk);
        restart(1);source_half=5.0;limit=400;
        force dut.wr_rst_busy[1]=1'b1;send=1;
        repeat(8) @(negedge s_clk);
        if(ready4 || sent!=0) $fatal(1,"partial bank write accepted");
        release dut.wr_rst_busy[1];
        complete_segment();
        limit=sent+80;send=1;drain=0;
        repeat(100) @(negedge s_clk);
        restart(2);limit=400;complete_segment();
        if(checked!=1100) $fatal(1,"unexpected total %0d",checked);
        $display("PASS banked XPM FIFO case SIDE_W=%0d: 1100 full-width words and sidebands",SIDE_W);
        done=1;
    end
    initial begin #100000;$fatal(1,"banked FIFO timeout");end
endmodule

module tb_axis_sideband_async_fifo_banked;
    wire narrow_done,wide_done;
    banked_fifo_case #(.SIDE_W(64)) input_case(.done(narrow_done));
    banked_fifo_case #(.SIDE_W(704)) output_case(.done(wide_done));
    initial begin
        wait(narrow_done && wide_done);
        $display("PASS banked XPM FIFO: both production widths, unrelated clocks, full/backpressure, lagging banks, source/reader clear");
        $finish;
    end
endmodule
