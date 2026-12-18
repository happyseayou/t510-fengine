`timescale 1ns/1ps
module tb_science_source_absolute_controller;
    logic ctrl_clk=0,dac_clk=0;
    always #7 ctrl_clk=~ctrl_clk;
    always #5 dac_clk=~dac_clk;
    logic ctrl_rst_n=0,dac_rst_n=0;
    logic wr_en=0;logic[7:0]wr_addr=0,rd_addr=0;logic[31:0]wr_data=0;logic[3:0]wr_strb=15;
    wire[31:0]rd_data;
    logic[5:0]published_gray=0;logic arm_toggle=0,cancel_toggle=0,reset_toggle=0;
    wire[5:0]consumed_gray;wire[12:0]model_rd_addr;logic[31:0]model_rd_data;
    logic sink_ready=1;
    wire[1023:0]data;wire[63:0]data_sample0,data_epoch,raw_counter,invalid_start_adc,invalid_until_adc;
    wire calibrating;
    wire data_valid,history_short,selected,active,expired,time_invalid,saturated;
    wire[255:0]saturation_counts;wire[255:0]applied_identity;
    logic[31:0]memory[0:8191];
    science_source_controller #(.MIN_MAP_LEAD_TICKS(64'd128),.ABSOLUTE_TIME(1)) dut(.*);
    // Identical model and clock, but ignore mute commands in the reference.
    wire [1023:0] reference_data;
    wire [63:0] reference_sample0;
    science_source_controller #(.MIN_MAP_LEAD_TICKS(64'd128),.ABSOLUTE_TIME(1)) reference_source(
        .ctrl_clk(ctrl_clk),.dac_clk(dac_clk),.ctrl_rst_n(ctrl_rst_n),.dac_rst_n(dac_rst_n),
        .wr_en(wr_en),.wr_addr(wr_addr),.wr_strb(wr_strb),.rd_addr(rd_addr),
        .wr_data(wr_addr==4 && wr_data==256 ? 32'd4 : wr_data),
        .published_gray(published_gray),.arm_toggle(arm_toggle),.cancel_toggle(cancel_toggle),
        .reset_toggle(reset_toggle),.model_rd_data(model_rd_data),.sink_ready(sink_ready),
        .data(reference_data),.data_sample0(reference_sample0));
    logic gate_at_edge;
    always @(posedge dac_clk) gate_at_edge<=dut.output_enable;
    always @(negedge dac_clk) if(selected && data_valid) begin
        if(data_sample0!==reference_sample0) $fatal(1,"gate altered sample time");
        if(data!==(gate_at_edge ? reference_data : 1024'd0)) $fatal(1,"IQ gate mismatch");
    end
    // Independent peer for the production three-clock model RAM interface.
    logic [31:0] model_pipe0,model_pipe1;
    always @(posedge dac_clk) begin
        model_pipe0<=memory[model_rd_addr];model_pipe1<=model_pipe0;
        model_rd_data<=model_pipe1;
    end
    task write(input[7:0]a,input[31:0]d);
        begin @(negedge ctrl_clk);wr_en=1;wr_addr=a;wr_data=d;@(negedge ctrl_clk);wr_en=0;end
    endtask
    task command(input[31:0]v);
        integer count;
        begin
            write(4,v);rd_addr=4;count=0;#1;
            while(rd_data[0] && count<50) begin @(negedge ctrl_clk);count=count+1;end
            if(count==50)$fatal(1,"control mailbox timed out");
        end
    endtask
    integer n,c;
    reg[63:0]epoch_before;
    initial begin
        for(n=0;n<8192;n=n+1)memory[n]=0;
        for(n=0;n<2;n=n+1)begin
            memory[n*128+2]=77;memory[n*128+4]=n+1;
            memory[n*128+6]=4224+n*4096;memory[n*128+8]=4224+(n+1)*4096;
            memory[n*128+10]=55;memory[n*128+12]=5678;memory[n*128+15]=320;
            for(c=0;c<8;c=c+1)begin
                memory[n*128+16+c*8+5]=c*32'h10000000;
            end
        end
        repeat(4)@(negedge ctrl_clk);ctrl_rst_n=1;dac_rst_n=1;
        write('h10,1);write('h14,512);write('h18,55);command(1);
        repeat(30)@(negedge dac_clk);
        if(!selected || !data_valid || active || time_invalid)$fatal(1,"zero-geometry warmup did not start");
        if(data!==0 || dut.output_enable)$fatal(1,"unmuted prewarm");
        epoch_before=data_epoch;
        command(32);repeat(15)@(negedge dac_clk);
        if(!calibrating || data_epoch!=epoch_before)$fatal(1,"marker start reset source");
        command(128);command(4);rd_addr=8;#1;
        if(!rd_data[10] || !data)$fatal(1,"marker unmute failed");
        command(256);
        command(64);repeat(15)@(negedge dac_clk);
        if(calibrating || data_epoch!=epoch_before)$fatal(1,"marker stop reset source");
        // Qualify a measured offset independently of selecting the future run.
        write('h10,17);write('h28,128);write('h30,1234);write('h38,4);command(16);
        write('hf8,5678);write('h20,4224);command(8);command(4);
        rd_addr='hac;#1;if(rd_data!=4096)$fatal(1,"wrong DAC origin %d",rd_data);
        if(data_epoch!=epoch_before)$fatal(1,"time map reset source epoch");
        published_gray=3; // two immutable source models
        if($test$plusargs("EARLY_ARM")) begin
            // The old fixed wait is deliberately too short for the pipelined
            // reader. An incomplete descriptor must never arm the source.
            repeat(450)@(negedge dac_clk);
            if(dut.pending)$fatal(1,"early-arm case unexpectedly has a complete model");
            arm_toggle=1;repeat(8)@(negedge dac_clk);
            if(!time_invalid || active || dut.armed || data_epoch!=epoch_before)
                $fatal(1,"early arm was not rejected without resetting the source");
            $display("PASS source controller rejects arm before model prefetch completes");$finish;
        end
        // Wait for the observable completed-copy pointer and descriptor
        // qualification, while keeping the original scheduled origin fixed.
        // This is bounded by data time, not an unbounded wait or a later start.
        while(consumed_gray==0 || !dut.compatible) begin
            @(negedge dac_clk);
            if(raw_counter>=4096-16 || time_invalid)
                $fatal(1,"initial model was not ready before the fixed arm deadline");
        end
        arm_toggle=1;
        while(raw_counter<4096)begin
            @(negedge dac_clk);
            if(active)$fatal(1,"source started before scheduled origin");
            if(time_invalid)$fatal(1,"source rejected valid schedule");
        end
        repeat(3)@(negedge dac_clk);
        if(!active || dut.segment_id!=1)$fatal(1,"first source segment not active");
        if(applied_identity[127:64]!=55 || applied_identity[191:128]!=5678)
            $fatal(1,"source execution confused physical mapping with sky mapping");
        command(4);rd_addr='h30;#1;if(rd_data!=1234)$fatal(1,"physical timing identity was overwritten");
        rd_addr='hf8;#1;if(rd_data!=5678)$fatal(1,"sky timing identity readback differs");
        command(128);repeat(30)@(negedge dac_clk);
        if(!data)$fatal(1,"active unmute failed");
        command(256);command(4);rd_addr=8;#1;
        if(rd_data[10] || data!==0 || !data_valid)$fatal(1,"active mute failed");
        while(raw_counter<8208)@(negedge dac_clk);
        if(!active || dut.segment_id!=2 || expired || time_invalid)$fatal(1,"source segment rollover failed");
        if(data_epoch!=epoch_before)$fatal(1,"model rollover reset epoch");
        if(data!==0 || !reference_data)$fatal(1,"muted rollover failed");
        command(128);repeat(30)@(negedge dac_clk);
        if(!data || !active || !dut.mapping_valid)$fatal(1,"resume failed");
        while(raw_counter<12312)@(negedge dac_clk);
        if(!expired || active || !selected)$fatal(1,"source expiry did not mute without fallback");
        command(4);rd_addr='h0c;#1;if(rd_data!=0)$fatal(1,"unexpected mailbox errors %d",rd_data);
        // Unknown/invalid state never silently reuses an old source epoch.
        command(8);command(1);command(4);rd_addr='h0c;#1;
        if(rd_data!=2)$fatal(1,"expired start/same-epoch configure were accepted");
        write('h18,56);command(1);repeat(30)@(negedge dac_clk);
        if(!data_valid || data_epoch!=56 || expired || time_invalid)$fatal(1,"new epoch did not recover warmup");
        write('h38,5);command(16);command(4);rd_addr='h0c;#1;
        if(rd_data!=3)$fatal(1,"uncertainty over four ticks was accepted");
        arm_toggle=0;repeat(8)@(negedge dac_clk);
        if(!time_invalid || active)$fatal(1,"unqualified mapping was armed");
        write('h18,57);command(1);repeat(30)@(negedge dac_clk);
        if(!data_valid || data_epoch!=57 || time_invalid)$fatal(1,"new epoch failed to recover fault");
        // An epoch command clears the controller before the producer sees its
        // new epoch. Hold old nonzero counts through that following DAC edge
        // to exercise the one-cycle stale-counter read, then reveal its clear.
        force dut.saturation_counts=256'd1;
        repeat(2)@(negedge dac_clk);
        if(!saturated)$fatal(1,"active epoch saturation did not latch");
        write('h18,58);
        fork
            begin
                wait(dut.epoch==58);
                repeat(2)@(negedge dac_clk);
                release dut.saturation_counts;
            end
            command(1);
        join
        repeat(30)@(negedge dac_clk);
        if(!data_valid || data_epoch!=58 || time_invalid || saturated || |saturation_counts)
            $fatal(1,"old saturation leaked into restarted epoch");
        command(4);rd_addr='hf4;#1;
        if(rd_data!=0)$fatal(1,"new epoch snapshot retained stale saturation");
        // The warmup exclusion must not mask a later real saturation event.
        force dut.saturation_counts=256'd1;
        repeat(2)@(negedge dac_clk);
        if(!saturated)$fatal(1,"new epoch saturation was masked after warmup");
        release dut.saturation_counts;
        $display("PASS absolute source controller: mapped time, independent descriptors, phase epoch continuity and expiry");$finish;
    end
    initial begin #1000000;$fatal(1,"timeout");end
endmodule
