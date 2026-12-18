`timescale 1ns/1ps
module tb_feng_integrity;
    reg clk=0,ctrl_clk=0,cmac_clk=0,cmac_run=1;
    always #5 clk=~clk;
    always #7 ctrl_clk=~ctrl_clk;
    always #3 if(cmac_run)cmac_clk=~cmac_clk;
    reg rst_n=0,clear=0,new_observation=0,enable=1,accept=0,external_fault=0;
    reg [63:0] sample0=0;
    reg [15:0] stride=4;
    wire invalid,fault;
    wire [511:0] record;
    feng_time_integrity #(.STAGE(3)) dut(
        .clk(clk),.rst_n(rst_n),.clear(clear),.new_observation(new_observation),
        .enable(enable),.accept(accept),.sample0(sample0),.stride(stride),.external_fault(external_fault),
        .detail(32'habcd1234),.model_id(64'hfedcba9876543210),
        .receive_session_id(64'h123456789abcdef0),.sync_generation(64'h1000000000000001),
        .invalid(invalid),.fault(fault),.record(record));
    reg fft_valid=0,fft_last=0,metadata_present=1;
    reg [11:0] bin_index=0;
    wire fft_invalid,fft_fault;
    wire [511:0] fft_record;
    feng_fft_integrity fft(
        .clk(clk),.rst_n(rst_n),.clear(clear),.new_observation(new_observation),.enable(enable),
        .valid(fft_valid),.last(fft_last),.metadata_present(metadata_present),.bin_index(bin_index),
        .frame_stride(16'd4096),
        .sample0(sample0),.model_id(64'd7),.receive_session_id(64'd8),.sync_generation(64'd9),
        .invalid(fft_invalid),.fault(fft_fault),.record(fft_record));
    reg wr_en=0;
    reg [15:0] wr_addr=0,rd_addr=0;
    reg [31:0] wr_data=0;
    wire [31:0] rd_data;
    reg [63:0] live_counter=0;
    always @(posedge cmac_clk)if(rst_n)live_counter<=live_counter+1;
    wire [511:0] write_record,read_record;
    wire write_done,read_done;
    tb_spec_fifo_probe #(.STAGE(6)) write_case(cmac_clk,rst_n,write_record,write_done);
    tb_spec_fifo_probe #(.STAGE(7)) read_case(clk,rst_n,read_record,read_done);
    feng_integrity_registers registers(
        .ctrl_clk(ctrl_clk),.ctrl_rst_n(rst_n),.wr_en(wr_en),.wr_addr(wr_addr),
        .rd_addr(rd_addr),.wr_data(wr_data),.wr_strb(4'hf),.rd_data(rd_data),
        .adc_clk(clk),.adc_rst_n(rst_n),.cmac_clk(cmac_clk),.cmac_rst_n(rst_n),
        .adc_records({1024'd0,record}),.cmac_records({1024'd0,{8{live_counter}}}),
        .fifo_write_record(write_record),.fifo_read_record(read_record));
    task automatic send(input [63:0] value);
        @(negedge clk);sample0=value;accept=1;
        @(negedge clk);accept=0;
    endtask
    task automatic reset_observation;
        @(negedge clk);new_observation=1;
        @(negedge clk);new_observation=0;
    endtask
    task automatic snapshot;
        @(negedge ctrl_clk);wr_en=1;wr_addr=16'hed04;wr_data=1;
        @(negedge ctrl_clk);wr_en=0;rd_addr=16'hed00;
    endtask
    integer loops;
    reg [511:0] held_record;
    reg [31:0] expected_word;
    reg raw_event=0,raw_new_observation=0,raw_done=0;
    reg [63:0] raw_time=0;
    wire raw_fault;
    wire [511:0] raw_record;
    reg [511:0] raw_first;
    feng_integrity_latch #(.STAGE(5)) capture_timing(
        .clk(clk),.rst_n(rst_n),.new_observation(raw_new_observation),.event_valid(raw_event),
        .cause(8'd6),.previous_time(raw_time-4),.expected_time(raw_time),.actual_time(raw_time+40960),
        .detail(raw_time[31:0]),.model_id(raw_time^64'hfedcba9876543210),
        .receive_session_id(raw_time^64'h8000000000000011),.sync_generation(raw_time^64'h8000000000000022),
        .fault(raw_fault),.record(raw_record));
    initial begin
        wait(rst_n);
        for(integer n=0;n<20;n=n+1)begin
            @(negedge clk);raw_time=64'h80000000fffffff0+n;
            raw_event=n==7 || n==13;
            @(posedge clk);#1;
            if(n<7 && (raw_fault || raw_record!==512'd0))$fatal(1,"speculative record exposed before first error");
            if(n==7)begin
                if(!raw_fault || raw_record[191:128]!=64'h80000000fffffff7 ||
                    raw_record[255:192]!=64'h8000000100009ff7 ||
                    raw_record[351:288]!=(64'h80000000fffffff7^64'hfedcba9876543210) ||
                    raw_record[415:352]!=(64'h80000000fffffff7^64'h8000000000000011))
                    $fatal(1,"first-error payload was not captured on its original event edge");
                raw_first=raw_record;
            end
            if(n>7 && {raw_record[511:64],raw_record[31:0]}!=={raw_first[511:64],raw_first[31:0]})
                $fatal(1,"changing healthy inputs rewrote a frozen first-error payload");
        end
        if(raw_record[63:32]!=2)$fatal(1,"first-error optimization changed event counting");
        @(negedge clk);raw_event=1;raw_new_observation=1;
        @(negedge clk);raw_event=0;raw_new_observation=0;
        if(raw_fault || raw_record!==512'd0)$fatal(1,"new observation did not conceal stale speculative payload");
        repeat(3)@(negedge clk);raw_event=1;raw_time=64'd1234;
        @(negedge clk);raw_event=0;
        if(!raw_fault || raw_record[191:128]!=1234 || raw_record[63:32]!=1)
            $fatal(1,"new observation failed to capture a fresh exact first error");
        raw_done=1;
    end
    initial begin
        repeat(5)@(negedge clk);rst_n=1;
        send(64'hfffffffffffffffc);send(64'd0);send(64'd4);
        repeat(4)@(negedge clk);
        if(fault)$fatal(1,"legal stalls or uint64 carry triggered a fault");
        send(64'd40968);
        if(!fault || record[15:8]!=1 || record[23:16]!=3 || record[63:32]!=1 ||
            record[127:64]!=4 || record[191:128]!=8 || record[255:192]!=40968 ||
            record[351:288]!=64'hfedcba9876543210 || record[415:352]!=64'h123456789abcdef0)
            $fatal(1,"whole-frame jump was not captured exactly: %h",record);
        held_record=record;
        @(negedge clk);clear=1;repeat(3)@(negedge clk);clear=0;
        send(64'd1234);send(64'd1238);
        if(!invalid || record!==held_record)$fatal(1,"STOP erased or rewrote the first fault");
        snapshot();loops=0;
        while(rd_data!=2 && loops<40)begin @(negedge ctrl_clk);loops=loops+1;end
        if(rd_data!=2)$fatal(1,"snapshot did not receive both acknowledgements");
        for(integer w=0;w<16;w=w+1)begin
            rd_addr=16'hee00+w*4;#1;
            if(rd_data!==held_record[w*32+:32])$fatal(1,"snapshot changed a first-error word");
        end
        rd_addr=16'heec0;#1;expected_word=rd_data;
        for(integer w=0;w<8;w=w+1)begin
            rd_addr=16'heec0+w*8;#1;
            if(rd_data!==expected_word)$fatal(1,"torn CMAC bundle");
        end
        @(negedge cmac_clk);cmac_run=0;snapshot();
        repeat(20)@(negedge ctrl_clk);
        if(!rd_data[0] || rd_data[1])$fatal(1,"stopped source clock falsely completed snapshot");
        cmac_run=1;repeat(15)@(negedge ctrl_clk);
        if(rd_data!=2)$fatal(1,"snapshot failed after clock resumed");
        reset_observation();stride=8;send(64'hfffffffffffffff8);send(0);send(8);
        if(fault)$fatal(1,"160 MS/s stride or new-observation reset failed");
        @(negedge clk);fft_valid=1;bin_index=0;
        @(negedge clk);bin_index=5;#1;
        if(!fft_invalid)$fatal(1,"four-bin jump passed full-index check");
        @(negedge clk);fft_valid=0;
        if(!fft_fault || fft_record[15:8]!=3 || fft_record[267:256]!=5 || fft_record[279:268]!=1)
            $fatal(1,"full FFT bin first fault not preserved");
        reset_observation();@(negedge clk);bin_index=0;fft_valid=1;fft_last=1;
        @(negedge clk);fft_valid=0;fft_last=0;
        if(!fft_fault || fft_record[15:8]!=4)$fatal(1,"unexpected TLAST not detected");
        reset_observation();@(negedge clk);bin_index=0;fft_valid=1;metadata_present=0;
        @(negedge clk);fft_valid=0;
        if(!fft_fault || fft_record[15:8]!=5)$fatal(1,"missing frame identity not detected");
        reset_observation();metadata_present=1;sample0=1000;
        for(integer bin=0;bin<4096;bin=bin+1)begin
            @(negedge clk);fft_valid=1;bin_index=bin;fft_last=bin==4095;
        end
        @(negedge clk);bin_index=0;fft_last=0;sample0=46056;#1;
        if(!fft_invalid)$fatal(1,"whole-frame metadata time jump passed bin sequence checks");
        @(negedge clk);fft_valid=0;
        if(fft_record[15:8]!=1 || fft_record[191:128]!=5096 || fft_record[255:192]!=46056)
            $fatal(1,"FFT frame time jump was not captured exactly");
        if(!raw_done)$fatal(1,"first-record timing test did not finish");
        wait(write_done && read_done);
        snapshot();repeat(15)@(negedge ctrl_clk);
        if(rd_data!==2)$fatal(1,"probe snapshot not acknowledged");
        rd_addr=16'hed14;#1;if(rd_data!==2)$fatal(1,"wrong diagnostic version");
        rd_addr=16'hed18;#1;if(rd_data!==8)$fatal(1,"wrong diagnostic geometry");
        rd_addr=16'hed20;#1;if(rd_data!==15)$fatal(1,"missing FIFO capability");
        for(integer w=0;w<16;w=w+1)begin
            rd_addr=16'hef80+w*4;#1;
            if(rd_data!==write_record[w*32+:32])$fatal(1,"write snapshot word %d",w);
            rd_addr=16'hefc0+w*4;#1;
            if(rd_data!==read_record[w*32+:32])$fatal(1,"read snapshot word %d",w);
        end
        $display("PASS SPEC FIFO probes: independent rates, stalls, wrap, frame and packet jumps, channel geometry, STOP and snapshots");
        $display("PASS integrity guards: exact time/identity, wrap, stalls, sticky first error, full FFT bin/TLAST, coherent snapshots and clock loss; speculative payload stays hidden and freezes on the original event");
        $finish;
    end
    initial begin #100000;$fatal(1,"integrity guard timeout");end
endmodule

// Drive the two interfaces independently, including a pending accepted beat
// when STOP arrives. No data is forced into the production RTL.
module tb_spec_fifo_probe #(parameter integer STAGE=6)(
    input wire clk,rst_n,output wire [511:0] record,output reg done=0
);
    localparam HALF=(STAGE==7);
    localparam [63:0] STRIDE=HALF ? 8192 : 4096;
    localparam [63:0] BASE=HALF ? 64'd6668386304 : 64'd2188386304;
    localparam [63:0] DELTA=HALF ? 44988 : 45000;
    localparam integer BAD_BEAT=960+(HALF ? 13 : 15);
    reg clear=0,new_obs=0,valid=0,ready=1;
    reg [63:0] stamp=0;
    reg [31:0] channel=0;
    feng_spec_fifo_integrity #(.STAGE(STAGE)) probe(
        .clk(clk),.rst_n(rst_n),.clear(clear),.new_observation(new_obs),
        .valid(valid),.ready(ready),.half_rate(HALF),.sample0(stamp),.chan0(channel),
        .model_id(stamp+64'd1),.receive_session_id(64'd37),.sync_generation(64'd11),.record(record));
    task automatic beat(input [63:0] t,input [31:0] ch);
        valid=1;ready=1;stamp=t;channel=ch;
        @(negedge clk);
    endtask
    task automatic restart;
        valid=0;new_obs=1;@(negedge clk);new_obs=0;
        if(record!==0)$fatal(1,"probe %d epoch reset failed",STAGE);
    endtask
    initial begin
        wait(rst_n);@(negedge clk);
        for(integer n=0;n<2048;n=n+1)begin
            if(n%101==0)begin
                valid=0;stamp='1;channel='1;@(negedge clk);
                valid=1;ready=0;stamp=n<1024 ? -STRIDE : 0;channel=(n>>6 & 15)<<8;
                repeat(2)@(negedge clk);
            end
            beat(n<1024 ? -STRIDE : 0,(n>>6 & 15)<<8);
        end
        valid=0;@(negedge clk);
        if(record!==0)$fatal(1,"probe %d false alarm on normal frames",STAGE);
        beat(STRIDE+40960,0);valid=0;@(negedge clk);
        if(record[191:128]!==STRIDE || record[255:192]!==STRIDE+40960 || !record[0])
            $fatal(1,"probe %d missed whole-frame jump",STAGE);
        restart();beat(BASE,0);beat(BASE,32'h10000);valid=0;@(negedge clk);
        if(record[15:8]!==7 || record[287:256]!==32'h401)$fatal(1,"probe %d missed channel error",STAGE);
        restart();
        for(integer n=0;n<BAD_BEAT;n=n+1)beat(BASE,(n>>6)<<8);
        beat(BASE+DELTA,3840);
        valid=0;clear=1;stamp=0;channel=0;@(negedge clk);clear=0;
        if(record[23:16]!==STAGE || record[15:8]!==1 || record[63:32]!==1 ||
           record[127:64]!==BASE || record[191:128]!==BASE || record[255:192]!==BASE+DELTA ||
           record[287:256]!==((3840<<16)|BAD_BEAT) || record[351:288]!==BASE+DELTA+1 ||
           record[415:352]!==37 || record[479:416]!==11)
            $fatal(1,"probe %d wrong first error after STOP: %h",STAGE,record);
        beat(0,0);beat(1,0);valid=0;@(negedge clk);
        if(record[63:32]!==2 || record[255:192]!==BASE+DELTA)$fatal(1,"probe %d first error overwritten",STAGE);
        done=1;
    end
endmodule
