`include "tb_common.svh"
// Production aperture + actual source/F executors. The DAC keeps producing
// while the receiver is cancelled, cleared, reloaded and armed again.
module tb_independent_control_plane;
    logic ctrl_clk=0,adc_clk=0,source_clk=0,ctrl_rst_n=0,adc_rst_n=0;
    always #2 ctrl_clk=~ctrl_clk;
    always #5 adc_clk=~adc_clk;
    always #7 source_clk=~source_clk;
    logic wr_en=0;logic [15:0] wr_addr=0,rd_addr=0;
    logic [31:0] wr_data=0;wire [31:0] rd_data;
    logic pps_in=0,reference_locked=1;
    logic [63:0] adc_sample0=0;
    always @(posedge adc_clk)if(!adc_rst_n)adc_sample0<=0;else adc_sample0<=adc_sample0+4;
    wire [12:0] receiver_rd_addr,source_rd_addr;
    wire [31:0] receiver_rd_data,source_rd_data;
    wire [5:0] receiver_consumed_gray,source_consumed_gray,receiver_published_gray,source_published_gray;
    wire receiver_arm,receiver_cancel,receiver_reset,source_arm,source_cancel,source_reset;
    wire receiver_active,receiver_expired,receiver_time_invalid,source_active,source_expired,source_time_invalid;
    wire receiver_loopback,receiver_time_valid,pps_time_valid;
    wire [63:0] receiver_first_reference,source_first_reference;
    independent_control_plane dut(
        .ctrl_clk(ctrl_clk),.ctrl_rst_n(ctrl_rst_n),.wr_en(wr_en),.wr_addr(wr_addr),.rd_addr(rd_addr),
        .wr_data(wr_data),.wr_strb(4'hf),.rd_data(rd_data),
        .adc_clk(adc_clk),.adc_rst_n(adc_rst_n),.adc_sample0(adc_sample0),.pps_in(pps_in),.reference_locked(reference_locked),
        .receiver_rd_addr(receiver_rd_addr),.receiver_rd_data(receiver_rd_data),
        .source_clk(source_clk),.source_rd_addr(source_rd_addr),.source_rd_data(source_rd_data),
        .receiver_consumed_gray(receiver_consumed_gray),.source_consumed_gray(source_consumed_gray),
        .receiver_published_gray(receiver_published_gray),.source_published_gray(source_published_gray),
        .receiver_arm(receiver_arm),.receiver_cancel(receiver_cancel),.receiver_reset(receiver_reset),
        .source_arm(source_arm),.source_cancel(source_cancel),.source_reset(source_reset),
        .receiver_active(receiver_active),.receiver_expired(receiver_expired),.receiver_time_invalid(receiver_time_invalid),
        .source_active(source_active),.source_expired(source_expired),.source_time_invalid(source_time_invalid),
        .receiver_first_reference(receiver_first_reference),.source_first_reference(source_first_reference),
        .receiver_loopback(receiver_loopback),.receiver_time_valid(receiver_time_valid),.pps_time_valid(pps_time_valid));

    wire pending,take,receiver_armed,model_ready,coarse_changed;
    wire [63:0] next_tag,next_id,next_ref,next_until,next_epoch,next_mapping,origin_sample0,model_id,model_tag,session_id,mapping_id,reference_sample0,valid_until_sample0;
    wire [31:0] next_crc,next_rate,config_crc;
    wire [511:0] next_delay,next_delay_rate,next_phase,next_phase_rate,phase_u64;
    wire [255:0] delay_q16;
    logic frame_accept=0;logic [63:0] frame_sample0=0;
    science_model_reader #(.WORD_COUNT(80)) reader(
        .clk(adc_clk),.rst_n(adc_rst_n),.reset_toggle(receiver_reset),.published_gray(receiver_published_gray),
        .consumed_gray(receiver_consumed_gray),.rd_addr(receiver_rd_addr),.rd_data(receiver_rd_data),.pending(pending),.take(take),
        .plan_tag(next_tag),.segment_id(next_id),.reference_offset(next_ref),.until_offset(next_until),
        .source_epoch(next_epoch),.source_model_id(next_mapping),.config_crc(next_crc),.sample_rate_msps(next_rate),
        .delay_q48(next_delay),.delay_rate_q48(next_delay_rate),.phase_u64(next_phase),.phase_rate_i64(next_phase_rate));
    science_f_model #(.ABSOLUTE_TIME(1)) receiver(
        .clk(adc_clk),.rst_n(adc_rst_n),.arm_toggle(receiver_arm),.cancel_toggle(receiver_cancel),.reset_toggle(receiver_reset),
        .time_valid(receiver_time_valid),.target_origin_sample0(receiver_first_reference),
        .frame_accept(frame_accept),.frame_sample0(frame_sample0),.pending(pending),
        .next_tag(next_tag),.next_id(next_id),.next_ref(next_ref),.next_until(next_until),
        .next_epoch(next_epoch),.next_source_id(next_mapping),.next_crc(next_crc),.next_rate(next_rate),
        .next_delay(next_delay),.next_delay_rate(next_delay_rate),.next_phase(next_phase),.next_phase_rate(next_phase_rate),
        .take(take),.armed(receiver_armed),.active(receiver_active),.expired(receiver_expired),.time_invalid(receiver_time_invalid),
        .origin_sample0(origin_sample0),.model_id(model_id),.model_tag(model_tag),.source_epoch(session_id),.source_model_id(mapping_id),
        .reference_sample0(reference_sample0),.valid_until_sample0(valid_until_sample0),.model_ready(model_ready),
        .config_crc(config_crc),.delay_q16(delay_q16),.phase_u64(phase_u64),.coarse_changed(coarse_changed));
    wire [31:0] source_status;
    wire [1023:0] source_data;
    wire [63:0] source_sample0,source_epoch,source_raw,invalid_start,invalid_until;
    wire data_valid,history_short,selected,calibrating,saturated;
    science_source_controller #(.ABSOLUTE_TIME(1),.MIN_MAP_LEAD_TICKS(128)) source(
        .ctrl_clk(ctrl_clk),.ctrl_rst_n(ctrl_rst_n),.wr_en(wr_en && wr_addr[15:8]==8'he7),
        .wr_addr(wr_addr[7:0]),.wr_data(wr_data),.wr_strb(4'hf),.rd_addr(rd_addr[7:0]),.rd_data(source_status),
        .dac_clk(source_clk),.dac_rst_n(adc_rst_n),.published_gray(source_published_gray),
        .arm_toggle(source_arm),.cancel_toggle(source_cancel),.reset_toggle(source_reset),
        .consumed_gray(source_consumed_gray),.model_rd_addr(source_rd_addr),.model_rd_data(source_rd_data),
        .sink_ready(1'b1),.data(source_data),.data_sample0(source_sample0),.data_epoch(source_epoch),
        .data_valid(data_valid),.history_short(history_short),.selected(selected),.calibrating(calibrating),
        .active(source_active),.expired(source_expired),.time_invalid(source_time_invalid),.raw_counter(source_raw),
        .saturation_counts(),.invalid_start_adc(invalid_start),.invalid_until_adc(invalid_until),.saturated(saturated));

    logic [31:0] vectors[0:7679],crcs[0:95];
    task write(input [15:0] a,input [31:0] d);
        begin @(negedge ctrl_clk);wr_addr=a;wr_data=d;wr_en=1;@(negedge ctrl_clk);wr_en=0;end
    endtask
    task source_command(input [31:0] value);
        integer timeout;begin
            write(16'he704,value);rd_addr=16'he704;#1;timeout=0;
            while(source_status[0] && timeout<100)begin @(negedge ctrl_clk);timeout=timeout+1;end
            if(timeout==100)$fatal(1,"source command acknowledgement timeout");
        end
    endtask
    task load_batch(input integer batch);
        integer model,word0;reg [15:0] base;begin
            base=batch==1 ? 16'hec00 : 16'he600;
            for(model=0;model<32;model=model+1)begin
                write(base+4,1);
                for(word0=0;word0<80;word0=word0+1)write(base+8,vectors[(batch*32+model)*80+word0]);
                write(base+20,crcs[batch*32+model]);write(base+4,2);
                rd_addr=base+32;#1;if(rd_data!=0)$fatal(1,"model rejected batch %0d model %0d",batch,model);
            end
            write(base+4,3);repeat(40)@(negedge ctrl_clk);
        end
    endtask
    task accept_frame(input [63:0] tick);
        begin @(negedge adc_clk);frame_sample0=tick;frame_accept=1;@(negedge adc_clk);frame_accept=0;repeat(12)@(negedge adc_clk);end
    endtask
    task pulse_pps;
        begin @(negedge adc_clk);pps_in=1;repeat(8)@(negedge adc_clk);pps_in=0;repeat(8)@(negedge adc_clk);end
    endtask
    logic protect_source=0;logic [63:0] previous_raw;
    always @(negedge source_clk)if(protect_source)begin
        if(source_epoch!=19 || !source_active || !data_valid || history_short || source_expired || source_time_invalid || saturated)
            $fatal(1,"receiver lifecycle disturbed the active source");
        if(source_raw!=previous_raw+4 || source_arm!=1 || source_cancel!=0 || source_reset!=0)
            $fatal(1,"source time or control reset during receiver lifecycle");
        previous_raw=source_raw;
    end
    integer n;
    initial begin
        $readmemh("independent-plane-models.mem",vectors);$readmemh("independent-plane-crcs.mem",crcs);
        repeat(8)@(negedge ctrl_clk);ctrl_rst_n=1;adc_rst_n=1;
        rd_addr=16'he624;#1;`TB_CHECK_EQ(rd_data,32'h464d4432,"receiver aperture")
        rd_addr=16'hec24;#1;`TB_CHECK_EQ(rd_data,32'h534d4432,"source aperture")
        rd_addr=16'he924;#1;`TB_CHECK_EQ(rd_data,32'h50505332,"PPS aperture")
        write(16'hea00,0);repeat(8)@(negedge adc_clk);
        if(!receiver_time_valid || receiver_loopback)$fatal(1,"external relative reception depends on DAC or PPS");
        pulse_pps();
        write(16'he710,1);write(16'he714,512);write(16'he718,19);source_command(1);
        write(16'he710,17);write(16'he728,0);write(16'he730,7);write(16'he738,4);source_command(16);
        write(16'he7f8,7);write(16'he720,65536);source_command(8);
        load_batch(0);load_batch(1);
        repeat(1000)@(negedge source_clk);
        write(16'he604,4);write(16'hec04,4);
        wait(source_active);repeat(64)@(negedge source_clk);
        accept_frame(65536);
        if(!receiver_active || receiver_time_invalid || session_id!=18 || source_epoch!=19)$fatal(1,"independent initial arm failed");
        // Configuration cannot silently change the meaning of a running stream.
        write(16'hea00,1);rd_addr=16'hea04;#1;
        `TB_CHECK_EQ(rd_data,1,"active receiver rejects input-kind changes")
        if(receiver_loopback)$fatal(1,"running receiver changed input binding");
        @(negedge source_clk);#1;previous_raw=source_raw;protect_source=1;
        write(16'he604,8);wait(!receiver_active);repeat(20)@(negedge adc_clk);
        write(16'he604,16);repeat(100)@(negedge adc_clk);
        rd_addr=16'he61c;#1;`TB_CHECK_EQ(rd_data,0,"receiver reader acknowledges reset")
        pulse_pps();
        load_batch(2);repeat(1000)@(negedge adc_clk);write(16'he604,4);
        repeat(16)@(negedge adc_clk);accept_frame(131072);
        if(!receiver_active || receiver_time_invalid || session_id!=20 || mapping_id!=7 || source_epoch!=19)
            $fatal(1,"receiver could not restart independently");
        write(16'he904,1);rd_addr=16'he900;#1;
        while(rd_data[0])@(negedge ctrl_clk);
        rd_addr=16'he910;#1;`TB_CHECK_EQ(rd_data,2,"PPS time survives receiver lifecycle")
        rd_addr=16'hec20;#1;`TB_CHECK_EQ(rd_data,0,"source queue has no receiver-induced errors")
        protect_source=0;write(16'hec04,8);repeat(30)@(negedge adc_clk);
        if(!receiver_active || receiver_time_invalid || !receiver_time_valid)
            $fatal(1,"source cancellation revoked external receiver time");
        `TB_PASS("tb_independent_control_plane")
    end
    initial begin #2000000;$fatal(1,"independent control integration timeout");end
endmodule
