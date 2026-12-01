`timescale 1ns/1ps
module tb_independent_controls;
    reg clk=0,consumer_clk=0,rst_n=0;
    always #4 clk=~clk;
    always #5 consumer_clk=~consumer_clk;
    reg wr=0;reg select_queue=0;reg [7:0] addr=0;reg [31:0] data=0;
    wire [31:0] read_data[0:1];wire [5:0] published[0:1],consumed[0:1];
    wire [12:0] read_addr[0:1];wire [31:0] model_data[0:1];
    reg [1:0] take=0;wire [1:0] pending;
    wire [63:0] tag[0:1],id[0:1],ref_tick[0:1],until_tick[0:1],epoch[0:1],mapping[0:1];
    wire [31:0] crc[0:1],rate[0:1];wire [511:0] delay[0:1],delay_rate[0:1],phase[0:1],phase_rate[0:1];
    reg [31:0] vectors[0:7679],crcs[0:95];
    genvar g;
    generate for(g=0;g<2;g=g+1)begin: q
        independent_model_queue #(.MODEL_MAGIC(g==0?32'h464d4432:32'h534d4432),.IMMUTABLE_REVISION(g)) queue(
            .clk(clk),.rst_n(rst_n),.wr_en(wr&&select_queue==g),.wr_addr(addr),.rd_addr(addr),.wr_data(data),.wr_strb(4'hf),.rd_data(read_data[g]),
            .consumer_clk(consumer_clk),.model_rd_addr(read_addr[g][11:0]),.model_rd_data(model_data[g]),.consumed_gray(consumed[g]),.published_gray(published[g]),
            .arm_toggle(),.cancel_toggle(),.reset_toggle(),.expired(1'b0),.time_invalid(1'b0),.active(1'b0),.first_reference());
        science_model_reader #(.SOURCE_BANK(0),.WORD_COUNT(80)) reader(
            .clk(consumer_clk),.rst_n(rst_n),.reset_toggle(1'b0),.published_gray(published[g]),.consumed_gray(consumed[g]),.rd_addr(read_addr[g]),.rd_data(model_data[g]),
            .take(take[g]),.pending(pending[g]),.plan_tag(tag[g]),.segment_id(id[g]),.reference_offset(ref_tick[g]),.until_offset(until_tick[g]),
            .source_epoch(epoch[g]),.source_model_id(mapping[g]),.config_crc(crc[g]),.sample_rate_msps(rate[g]),
            .delay_q48(delay[g]),.delay_rate_q48(delay_rate[g]),.phase_u64(phase[g]),.phase_rate_i64(phase_rate[g]));
    end endgenerate
    task write_word(input integer q,input [7:0] a,input [31:0] d);
        begin @(negedge clk);select_queue=q;addr=a;data=d;wr=1;@(negedge clk);wr=0;end
    endtask
    task load_model(input integer q,input integer n);
        integer j;begin
            write_word(q,4,1);
            for(j=0;j<80;j=j+1)write_word(q,8,vectors[q*3840+n*80+j]);
            write_word(q,20,crcs[q*48+n]);write_word(q,4,2);
        end
    endtask
    task consume_source(input integer expected_id);
        begin
            wait(pending[1]);#1;
            if(id[1]!==expected_id || epoch[1]!==64'd19 || mapping[1]!==64'd7 || phase[1][63:0]!==((64'(expected_id-1)<<32)))
                $fatal(1,"source descriptor identity/data mismatch %d",expected_id);
            @(negedge consumer_clk);take[1]=1;@(negedge consumer_clk);take[1]=0;
            wait(!pending[1]);
        end
    endtask
    integer n;
    initial begin
        $readmemh("independent-models.mem",vectors);$readmemh("independent-crcs.mem",crcs);
        repeat(8)@(posedge clk);rst_n=1;
        for(n=0;n<32;n=n+1)begin load_model(0,n);load_model(1,n);end
        write_word(0,4,3);write_word(1,4,3);repeat(45)@(posedge clk);
        write_word(0,4,4);write_word(1,4,4);wait(&pending);
        if(id[0]!==1 || epoch[0]!==18 || mapping[0]!==7)$fatal(1,"receiver identity");
        write_word(0,4,8); // stop receiver, leave its pending bank untouched
        for(n=1;n<=17;n=n+1)consume_source(n);
        for(n=32;n<48;n=n+1)load_model(1,n);
        write_word(1,4,3);repeat(40)@(posedge clk);
        for(n=18;n<=48;n=n+1)consume_source(n);
        addr=32;#1;if(read_data[1]!==0)$fatal(1,"source queue affected by receiver cancel");
        if(id[0]!==1)$fatal(1,"receiver advanced unexpectedly");
        $display("PASS independent queues: atomic descriptors, separate lifetime, refill and source continuity");$finish;
    end
    initial begin #1000000;$fatal(1,"timeout");end
endmodule
