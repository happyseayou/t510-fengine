`timescale 1ns/1ps
module tb_axis_spec_descriptor_fifo #(parameter integer SIDE_W=704);
    reg s_clk=0,m_clk=0,rst_n=0,s_clear=0,m_clear=0,send=0,drain=0;
    reg source_run=1;
    real source_half=1.5515;
    always #(source_half) if(source_run)s_clk=~s_clk;
    always #2.5 m_clk=~m_clk;
    reg [1023:0] input_data;
    reg [SIDE_W-1:0] input_side;
    wire [1023:0] output_data;wire [SIDE_W-1:0] output_side;
    wire ready,valid,full,empty;
    wire [31:0] wr_count,rd_count;
    integer sent=0,received=0,epoch=0,limit=0,cycles=0,group_size=1024;
    integer full_seen=0,checked=0,descriptor_writes=0,ready_gaps=0;
    reg pop_allow=0;
    wire push=send && sent<limit;
    wire pop=drain && pop_allow;
    function automatic [1023:0] data_pattern(input integer n,e);
        for(integer w=0;w<32;w=w+1) data_pattern[w*32+:32]=32'h71ad38b9^(n*32+w)^(e<<24);
    endfunction
    function automatic [SIDE_W-1:0] side_pattern(input integer n,e,g);
        reg [SIDE_W-1:0] v;
        begin
            for(integer w=0;w<SIDE_W/32;w=w+1) v[w*32+:32]=32'h97bc3512^((n/g)*32+w)^(e<<24);
            // Every live bit changes within a frame: packet chan0, config,
            // status and per-four-bin validity/saturation must be lossless.
            for(integer w=2;w<6;w=w+1) v[w*32+:32]=32'h721bd384^(n*7+w);
            v[447:416]=32'h91a583c7^(n*19);
            side_pattern=v;
        end
    endfunction
    axis_spec_descriptor_fifo #(.SIDE_W(SIDE_W)) dut(
        .s_clk(s_clk),.s_rst_n(rst_n),.s_clear(s_clear),.s_axis_tdata(input_data),
        .s_axis_tside(input_side),.s_axis_tvalid(push),.s_axis_tready(ready),
        .m_clk(m_clk),.m_rst_n(rst_n),.m_clear(m_clear),.m_axis_tdata(output_data),
        .m_axis_tside(output_side),.m_axis_tvalid(valid),.m_axis_tready(pop),
        .wr_level_words(wr_count),.rd_level_words(rd_count),.fifo_full(full),.fifo_empty(empty));
    always @(negedge s_clk) begin input_data=data_pattern(sent,epoch);input_side=side_pattern(sent,epoch,group_size);end
    always @(posedge s_clk) if(rst_n && !s_clear && !m_clear) begin
        if(push && ready) sent<=sent+1;
        if(full) full_seen=full_seen+1;
        if(push && !ready && sent>20) ready_gaps=ready_gaps+1;
        if(dut.descriptor_fifo.s_axis_tvalid && dut.desc_wr_ready) descriptor_writes=descriptor_writes+1;
    end
    always @(negedge m_clk) begin cycles=cycles+1;pop_allow=cycles%13<9;end
    always @(posedge m_clk) if(rst_n && !s_clear && !m_clear && valid && pop) begin
        if(output_data!==data_pattern(received,epoch) || output_side!==side_pattern(received,epoch,group_size))
            $fatal(1,"descriptor pairing mismatch epoch %0d beat %0d group %0d",epoch,received,group_size);
        received=received+1;checked=checked+1;
    end
    task restart(input integer kind);
        @(negedge s_clk);send=0;drain=0;
        if(kind==0)rst_n=0;else if(kind==1)s_clear=1;else m_clear=1;
        repeat(20)@(negedge s_clk);
        sent=0;received=0;descriptor_writes=0;ready_gaps=0;epoch=epoch+1;
        rst_n=1;s_clear=0;m_clear=0;
        repeat(30)@(negedge s_clk);
    endtask
    task finish_segment;
        send=1;drain=1;wait(received==limit);
        @(negedge s_clk);send=0;repeat(20)@(negedge m_clk);
        if(valid || sent!=limit || wr_count!=0 || rd_count!=0)$fatal(1,"data did not drain exactly");
        if(descriptor_writes!=(limit+group_size-1)/group_size)$fatal(1,"wrong descriptor count %0d",descriptor_writes);
    endtask
    initial begin
        restart(0);limit=6144;send=1;
        repeat(6500)@(negedge s_clk);
        if(!full_seen || sent<4096)$fatal(1,"original data capacity not preserved");
        // Different synchronization delays must hold the whole pair.
        force dut.desc_rd_valid=0;drain=1;repeat(12)@(negedge m_clk);
        if(valid || received!=0)$fatal(1,"data escaped before its descriptor");
        release dut.desc_rd_valid;finish_segment();
        // An unexpected description change on EVERY beat is also lossless;
        // descriptor capacity exerts backpressure rather than losing identity.
        restart(1);source_half=3.125;group_size=1;limit=256;send=1;
        repeat(400)@(negedge s_clk);
        if(ready || sent>70 || sent<64)$fatal(1,"descriptor-full backpressure absent sent %0d",sent);
        finish_segment();
        // Discard partially consumed/pending frames from either clock domain.
        limit=sent+100;send=1;drain=0;repeat(150)@(negedge s_clk);
        restart(2);group_size=37;limit=700;finish_segment();
        limit=sent+100;send=1;drain=0;repeat(150)@(negedge s_clk);
        restart(1);group_size=1024;limit=2048;finish_segment();
        if(ready_gaps!=0)$fatal(1,"unnecessary input throughput bubbles %0d",ready_gaps);
        // A sub-write-clock clear must flush the primitive itself, even
        // while the write clock is stopped. No old payload may escape on resume.
        limit=sent+100;send=1;drain=0;repeat(150)@(negedge s_clk);
        @(negedge s_clk);send=0;source_run=0;
        #0.3;m_clear=1;#0.4;m_clear=0;
        sent=0;received=0;descriptor_writes=0;ready_gaps=0;epoch=epoch+1;
        drain=1;repeat(60)@(negedge m_clk);
        if(valid)$fatal(1,"old data valid while reset write clock stopped");
        source_run=1;repeat(80)@(negedge s_clk);
        if(valid)$fatal(1,"old data survived short clear");
        limit=2048;finish_segment();
        $display("PASS SPEC descriptor FIFO: %0d exact 1024+704-bit comparisons, full-depth capacity, live flags, unexpected changes, async pairing and both-domain clear",checked);
        if(SIDE_W==704)$display("PASS: tb_axis_spec_descriptor_fifo");
        else $display("PASS: tb_axis_spec_descriptor_fifo_v6");
        $finish;
    end
    initial begin #1000000;$fatal(1,"descriptor FIFO timeout sent %0d received %0d",sent,received);end
endmodule
