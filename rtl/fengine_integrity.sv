`default_nettype none

// A first-error record is immutable until a new observation. STOP/flush only
// clears local stream history, so software can inspect the original fault.
// See docs/INTEGRITY_DIAGNOSTICS.md for the versioned 512-bit record layout.
module feng_integrity_latch #(parameter integer STAGE=0)(
    input wire clk,rst_n,new_observation,event_valid,
    input wire [7:0] cause,
    input wire [63:0] previous_time,expected_time,actual_time,
    input wire [31:0] detail,
    input wire [63:0] model_id,receive_session_id,sync_generation,
    output logic fault,
    output wire [511:0] record
);
    logic [31:0] count;
    logic [511:0] first_record;
    // The wide payload samples speculatively while healthy. Only the narrow
    // fault register decides when to freeze it, so a time/identity comparator
    // never drives hundreds of first-record clock-enable pins. At the first
    // event edge the original inputs and the immediate fault still agree.
    // Unqualified speculative payload is never exposed through diagnostics.
    assign record=fault ? {first_record[511:64],count,first_record[31:0]} : 512'd0;
    always_ff @(posedge clk) begin
        if(!fault) begin
            first_record<=0;
            first_record[31:0]<={8'd0,8'(STAGE),cause,7'd0,1'b1};
            first_record[127:64]<=previous_time;
            first_record[191:128]<=expected_time;
            first_record[255:192]<=actual_time;
            first_record[287:256]<=detail;
            first_record[351:288]<=model_id;
            first_record[415:352]<=receive_session_id;
            first_record[479:416]<=sync_generation;
        end
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin fault<=0;count<=0;end
        else if(new_observation===1'b1) begin fault<=0;count<=0;end
        else if(event_valid) begin
            if(count!=32'hffffffff)count<=count+1'b1;
            fault<=1;
        end
    end
endmodule

// Check only actual transfers. Idle cycles and legal VALID/READY stalls do
// not advance physical time or manufacture samples. Modulo-64-bit carry is
// intentional; checking only a frame-grid residue would miss whole-frame jumps.
module feng_time_integrity #(parameter integer STAGE=0)(
    input wire clk,rst_n,clear,new_observation,enable,accept,
    input wire [63:0] sample0,
    input wire [15:0] stride,
    input wire external_fault,
    input wire [31:0] detail,
    input wire [63:0] model_id,receive_session_id,sync_generation,
    output wire invalid,fault,
    output wire [511:0] record
);
    logic seen;
    logic [63:0] previous_time,expected_time;
    wire mismatch=enable && !clear && accept && seen && sample0!=expected_time;
    wire external_event=enable && !clear && external_fault;
    assign invalid=fault || mismatch || external_event;
    feng_integrity_latch #(.STAGE(STAGE)) first_error(
        .clk(clk),.rst_n(rst_n),.new_observation(new_observation),
        .event_valid(mismatch || external_event),.cause(external_event ? 8'd2 : 8'd1),
        .previous_time(seen ? previous_time : 64'd0),.expected_time(seen ? expected_time : sample0),.actual_time(sample0),
        .detail(detail),.model_id(model_id),.receive_session_id(receive_session_id),
        .sync_generation(sync_generation),.fault(fault),.record(record));
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n)begin seen<=0;previous_time<=0;expected_time<=0;end
        else if(clear || new_observation===1'b1 || !enable)seen<=0;
        else if(accept)begin
            seen<=1;previous_time<=sample0;expected_time<=sample0+{48'd0,stride};
        end
    end
endmodule

// Check the full FFT bin index, TLAST and frame-metadata ownership before the
// rotator. A jump by four bins would pass the old two-bit pack-slot check.
module feng_fft_integrity # (parameter integer STAGE=4)(
    input wire clk,rst_n,clear,new_observation,enable,valid,last,metadata_present,
    input wire [11:0] bin_index,
    input wire [15:0] frame_stride,
    input wire [63:0] sample0,model_id,receive_session_id,sync_generation,
    output wire invalid,fault,
    output wire [511:0] record
);
    logic [11:0] expected_bin;
    logic seen_frame;
    logic [63:0] frame_time,next_frame_time,frame_model,frame_session;
    wire first_cell=expected_bin==0;
    wire time_mismatch=first_cell ? (seen_frame && sample0!=next_frame_time) : sample0!=frame_time;
    wire identity_mismatch=!first_cell && (model_id!=frame_model || receive_session_id!=frame_session);
    wire event_valid=enable && !clear && valid &&
        (bin_index!=expected_bin || last!=(expected_bin==12'd4095) || !metadata_present || time_mismatch || identity_mismatch);
    assign invalid=fault || event_valid;
    feng_integrity_latch #(.STAGE(STAGE)) first_error(
        .clk(clk),.rst_n(rst_n),.new_observation(new_observation),.event_valid(event_valid),
        .cause(!metadata_present ? 8'd5 : bin_index!=expected_bin ? 8'd3 :
            last!=(expected_bin==12'd4095) ? 8'd4 : time_mismatch ? 8'd1 : 8'd6),
        .previous_time(seen_frame ? frame_time : 64'd0),
        .expected_time(seen_frame ? (first_cell ? next_frame_time : frame_time) : sample0),.actual_time(sample0),
        .detail({6'd0,last,metadata_present,expected_bin,bin_index}),
        .model_id(model_id),.receive_session_id(receive_session_id),.sync_generation(sync_generation),
        .fault(fault),.record(record));
    always_ff @(posedge clk or negedge rst_n)begin
        if(!rst_n)begin expected_bin<=0;seen_frame<=0;frame_time<=0;next_frame_time<=0;frame_model<=0;frame_session<=0;end
        else if(clear || new_observation===1'b1 || !enable)begin expected_bin<=0;seen_frame<=0;end
        else if(valid)begin
            expected_bin<=expected_bin+1'b1;
            if(first_cell)begin
                seen_frame<=1;frame_time<=sample0;frame_model<=model_id;frame_session<=receive_session_id;
                next_frame_time<=sample0+(frame_stride===16'd8192 ? 64'd8192 : 64'd4096);
            end
        end
    end
endmodule

// Passive SPEC6 FIFO boundary probe. Each local handshake transfers four bins.
// 16 packets x 64 beats form a spectrum. Track position independently of the
// DUT's packet counter and descriptor selection. Nothing feeds back into AXIS.
module feng_spec_fifo_integrity #(parameter integer STAGE=6)(
    input wire clk,rst_n,clear,new_observation,
    input wire valid,ready,half_rate,
    input wire [63:0] sample0,model_id,receive_session_id,sync_generation,
    input wire [31:0] chan0,
    output wire [511:0] record
);
    // Sample locally before comparing. A clear on the next cycle must not
    // discard the last accepted beat. A new observation discards old history.
    logic transfer;
    logic [63:0] stamp,model,session,generation;
    logic [31:0] channel;
    logic half;
    always_ff @(posedge clk) begin
        stamp<=sample0; channel<=chan0; half<=half_rate;
        model<=model_id; session<=receive_session_id; generation<=sync_generation;
    end
    logic [9:0] beat;
    logic seen;
    logic [63:0] previous,expected;
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin transfer<=0;beat<=0;seen<=0;end
        else begin
            transfer<=valid && ready && !clear && !new_observation;
            if(new_observation || clear) begin beat<=0;seen<=0;end
            else if(transfer) begin beat<=beat+1'b1;seen<=1;end
        end
    end
    always_ff @(posedge clk) if(transfer) begin
        previous<=stamp;
        if(!seen) expected<=stamp;
        else if(&beat) expected<=expected+(half ? 64'd8192 : 64'd4096);
    end
    wire bad_time=seen && stamp!=expected;
    wire bad_channel=channel!={20'd0,beat[9:6],8'd0};
    feng_integrity_latch #(.STAGE(STAGE)) first_error(
        .clk(clk),.rst_n(rst_n),.new_observation(new_observation),
        .event_valid(transfer && (bad_time || bad_channel)),
        .cause(bad_time ? 8'd1 : 8'd7),
        .previous_time(seen ? previous : stamp),.expected_time(seen ? expected : stamp),
        .actual_time(stamp),.detail({channel[15:0],5'd0,|channel[31:16],beat}),
        .model_id(model),.receive_session_id(session),.sync_generation(generation),
        .fault(),.record(record));
endmodule

// Two clock-domain snapshots are individually coherent. ACK is synchronized
// only after the source has frozen its bundle. They share a request sequence,
// but are not claimed to have been taken on the same physical clock edge.
module feng_integrity_registers #(parameter integer ADC_SLOTS=3,CMAC_SLOTS=3)(
    input wire ctrl_clk,ctrl_rst_n,
    input wire wr_en,input wire [15:0] wr_addr,rd_addr,
    input wire [31:0] wr_data,input wire [3:0] wr_strb,
    output logic [31:0] rd_data,
    input wire adc_clk,adc_rst_n,cmac_clk,cmac_rst_n,
    input wire [ADC_SLOTS*512-1:0] adc_records,
    input wire [CMAC_SLOTS*512-1:0] cmac_records,
    input wire [511:0] fifo_write_record,fifo_read_record
);
    localparam integer SLOTS=ADC_SLOTS+CMAC_SLOTS+2;
    logic request,adc_ack,cmac_ack,valid;
    logic [31:0] sequence_number,errors;
    (* ASYNC_REG="TRUE" *) logic [1:0] adc_req_sync,cmac_req_sync;
    (* ASYNC_REG="TRUE" *) logic [1:0] adc_ack_sync,cmac_ack_sync;
    logic [(ADC_SLOTS+1)*512-1:0] adc_held,adc_snapshot;
    logic [(CMAC_SLOTS+1)*512-1:0] cmac_held,cmac_snapshot;
    wire busy=adc_ack_sync[1]!=request || cmac_ack_sync[1]!=request;
    // Append the two probes without renumbering the original six slots.
    wire [SLOTS*512-1:0] snapshot={
        adc_snapshot[ADC_SLOTS*512+:512],cmac_snapshot[CMAC_SLOTS*512+:512],
        cmac_snapshot[CMAC_SLOTS*512-1:0],adc_snapshot[ADC_SLOTS*512-1:0]};
    always_ff @(posedge adc_clk or negedge adc_rst_n)begin
        if(!adc_rst_n)begin adc_req_sync<=0;adc_ack<=0;adc_held<=0;end
        else begin
            adc_req_sync<={adc_req_sync[0],request};
            if(adc_req_sync[1]!=adc_ack)begin adc_held<={fifo_read_record,adc_records};adc_ack<=adc_req_sync[1];end
        end
    end
    always_ff @(posedge cmac_clk or negedge cmac_rst_n)begin
        if(!cmac_rst_n)begin cmac_req_sync<=0;cmac_ack<=0;cmac_held<=0;end
        else begin
            cmac_req_sync<={cmac_req_sync[0],request};
            if(cmac_req_sync[1]!=cmac_ack)begin cmac_held<={fifo_write_record,cmac_records};cmac_ack<=cmac_req_sync[1];end
        end
    end
    always_ff @(posedge ctrl_clk or negedge ctrl_rst_n)begin
        if(!ctrl_rst_n)begin
            request<=0;valid<=0;sequence_number<=0;errors<=0;
            adc_ack_sync<=0;cmac_ack_sync<=0;adc_snapshot<=0;cmac_snapshot<=0;
        end else begin
            adc_ack_sync<={adc_ack_sync[0],adc_ack};cmac_ack_sync<={cmac_ack_sync[0],cmac_ack};
            if(!busy && !valid && sequence_number!=0)begin
                adc_snapshot<=adc_held;cmac_snapshot<=cmac_held;valid<=1;
            end
            if(wr_en && wr_addr[15:8]==8'hed)begin
                if(wr_addr[7:0]==8'h04 && wr_strb==15 && wr_data==1 && !busy && sequence_number!=32'hffffffff)begin
                    request<=!request;valid<=0;
                    if(sequence_number!=32'hffffffff)sequence_number<=sequence_number+1'b1;
                end else if(errors!=32'hffffffff)errors<=errors+1'b1;
            end
        end
    end
    integer word_index;
    always_comb begin
        rd_data=0;word_index=0;
        if(rd_addr[15:8]==8'hed)case(rd_addr[7:0])
            8'h00:rd_data={30'd0,valid,busy};
            8'h08:rd_data=sequence_number;
            8'h0c:rd_data=errors;
            8'h10:rd_data=32'h494e5431; // INT1
            8'h14:rd_data=32'd2;
            8'h18:rd_data=SLOTS;
            8'h1c:rd_data=32'd64;
            8'h20:rd_data=32'd15; // time, full bin/TLAST, packet binding, SPEC FIFO probes
            default:begin end
        endcase
        else if(rd_addr>=16'hee00 && rd_addr<16'hee00+SLOTS*64 && rd_addr[1:0]==0)begin
            word_index=(rd_addr-16'hee00)>>2;
            rd_data=snapshot[word_index*32+:32];
        end
    end
endmodule

`default_nettype wire
