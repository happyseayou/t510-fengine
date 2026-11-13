`timescale 1ns/1ps
// Independent synchronous RAM peer. Verify every descriptor word in both
// banks, unrelated clocks, pending holds and reset during an incomplete copy.
module tb_science_model_reader_copy;
    reg [1:0] clk=0;
    always #5 clk[0]=~clk[0];
    always #7 clk[1]=~clk[1];
    reg rst_n=0,reset_toggle=0;
    reg [1:0] take=0;
    reg [5:0] published=0;
    reg [31:0] memory[0:511];
    wire [12:0] address[0:1];
    reg [31:0] data[0:1],pipe0[0:1],pipe1[0:1];
    wire [1:0] pending;
    wire [5:0] consumed[0:1];
    wire [63:0] tag[0:1],id[0:1],ref0[0:1],until0[0:1],epoch[0:1],sourceid[0:1];
    wire [31:0] crc[0:1],rate[0:1];
    wire [511:0] delay0[0:1],delay_rate[0:1],phase0[0:1],phase_rate[0:1];
    genvar g;
    generate for(g=0;g<2;g=g+1) begin : bank
        // Independent three-clock RAM peer, matching the production contract.
        always @(posedge clk[g]) begin
            pipe0[g]<=memory[address[g]];pipe1[g]<=pipe0[g];data[g]<=pipe1[g];
        end
        science_model_reader #(.SOURCE_BANK(g)) dut(
            .clk(clk[g]),.rst_n(rst_n),.reset_toggle(reset_toggle),
            .published_gray(published),.consumed_gray(consumed[g]),.rd_addr(address[g]),.rd_data(data[g]),
            .take(take[g]),.pending(pending[g]),.plan_tag(tag[g]),.segment_id(id[g]),
            .reference_offset(ref0[g]),.until_offset(until0[g]),.source_epoch(epoch[g]),.source_model_id(sourceid[g]),
            .config_crc(crc[g]),.sample_rate_msps(rate[g]),.delay_q48(delay0[g]),.delay_rate_q48(delay_rate[g]),
            .phase_u64(phase0[g]),.phase_rate_i64(phase_rate[g]));
    end endgenerate
    function automatic [63:0] pair_word(input integer slot,index);
        pair_word={memory[slot*256+index+1],memory[slot*256+index]};
    endfunction
    task automatic check(input integer reader,slot);
        integer c,base;
        begin
            if(!pending[reader] || tag[reader]!==pair_word(slot,2) || id[reader]!==pair_word(slot,4) ||
               ref0[reader]!==pair_word(slot,6) || until0[reader]!==pair_word(slot,8) ||
               epoch[reader]!==pair_word(slot,10) || sourceid[reader]!==pair_word(slot,12) ||
               crc[reader]!==memory[slot*256+14] || rate[reader]!==memory[slot*256+15])
                $fatal(1,"reader header mismatch reader %0d slot %0d",reader,slot);
            for(c=0;c<8;c=c+1) begin
                base=16+reader*64+c*8;
                if(delay0[reader][c*64+:64]!==pair_word(slot,base) ||
                   delay_rate[reader][c*64+:64]!==pair_word(slot,base+2) ||
                   phase0[reader][c*64+:64]!==pair_word(slot,base+4) ||
                   phase_rate[reader][c*64+:64]!==pair_word(slot,base+6))
                    $fatal(1,"reader payload mismatch reader %0d slot %0d channel %0d",reader,slot,c);
            end
        end
    endtask
    initial begin
        for(integer slot=0;slot<2;slot=slot+1)
            for(integer word0=0;word0<144;word0=word0+1)
                memory[slot*256+word0]=32'h91a02b37^(slot*32'hbc113579)^(word0*32'hfa152001);
        repeat(4)@(negedge clk[0]);rst_n=1;published=6'b000011;
        wait(&pending);#1;check(0,0);check(1,0);
        repeat(20)@(negedge clk[0]);check(0,0);check(1,0);
        @(negedge clk[0]);take[0]=1;@(negedge clk[0]);take[0]=0;
        wait(!pending[0]);wait(pending[0]);#1;check(0,1);check(1,0);
        @(negedge clk[1]);take[1]=1;@(negedge clk[1]);take[1]=0;
        wait(!pending[1]);wait(pending[1]);#1;check(1,1);
        if(consumed[0]!==6'b000011 || consumed[1]!==6'b000011)$fatal(1,"consumer pointer mismatch");
        // Restart, interrupt one word stream, then require a clean slot zero.
        reset_toggle=1;repeat(20)@(negedge clk[0]);reset_toggle=0;
        wait(&pending);#1;check(0,0);check(1,0);
        $display("PASS complete two-bank model copies: 8 lanes, all 64-bit fields, unrelated clocks, holds and interrupted reset");
        $finish;
    end
    initial begin #100000;$fatal(1,"reader copy timeout");end
endmodule
