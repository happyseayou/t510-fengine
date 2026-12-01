`default_nettype none
// The production control aperture owns two independent queues. Receiver
// start/stop and pipeline clears have no connection to the source queue.
module independent_control_plane (
    input wire ctrl_clk,ctrl_rst_n,
    input wire wr_en,input wire [15:0] wr_addr,rd_addr,
    input wire [31:0] wr_data,input wire [3:0] wr_strb,
    output logic [31:0] rd_data,
    input wire adc_clk,adc_rst_n,pps_in,reference_locked,
    input wire [63:0] adc_sample0,
    input wire receiver_running,
    output wire pps_time_valid,
    output wire receiver_loopback,receiver_time_valid,
    output wire [447:0] receiver_context,
    output wire receiver_context_valid,
    input wire [63:0] source_query_sample0,source_query_epoch,source_query_mapping,
    output wire [319:0] source_query_identity,output wire source_query_found,
    input wire [12:0] receiver_rd_addr,source_rd_addr,
    output wire [31:0] receiver_rd_data,source_rd_data,
    input wire source_clk,
    input wire [5:0] receiver_consumed_gray,source_consumed_gray,
    output wire [5:0] receiver_published_gray,source_published_gray,
    output wire receiver_arm,receiver_cancel,receiver_reset,
    output wire source_arm,source_cancel,source_reset,
    input wire receiver_active,receiver_expired,receiver_time_invalid,
    input wire source_active,source_expired,source_time_invalid,
    output wire [63:0] receiver_first_reference,source_first_reference
);
    wire [31:0] receiver_registers,source_registers,pps_registers,time_registers;
    wire context_applied;
    wire source_descriptor_begin,source_descriptor_staged;
    wire [4:0] source_descriptor_slot;
    wire [319:0] source_descriptor_identity;
    logic [1:0] receiver_flags;
    logic [31:0] config_errors;
    (* ASYNC_REG="TRUE" *) logic [1:0] flags_meta,flags_sync;
    (* ASYNC_REG="TRUE" *) logic [1:0] applied_meta,applied_sync;
    wire queue_configurable;
    (* ASYNC_REG="TRUE" *) logic [1:0] receiver_running_sync;
    wire receiver_configurable=queue_configurable && !receiver_running_sync[1];
    always_ff @(posedge ctrl_clk or negedge ctrl_rst_n)
        if(!ctrl_rst_n)begin receiver_flags<=0;config_errors<=0;applied_meta<=0;applied_sync<=0;receiver_running_sync<=0;end
        else begin
            applied_meta<=flags_sync;applied_sync<=applied_meta;
            receiver_running_sync<={receiver_running_sync[0],receiver_running===1'b1};
            if(wr_en && wr_addr[15:8]==8'hea)begin
                if(wr_addr[7:0]==0 && wr_strb==15 && wr_data<4 && receiver_configurable)
                    receiver_flags<=wr_data[1:0];
                else config_errors<=config_errors+1;
            end
        end
    always_ff @(posedge adc_clk or negedge adc_rst_n)
        if(!adc_rst_n)begin flags_meta<=0;flags_sync<=0;end
        else begin flags_meta<=receiver_flags;flags_sync<=flags_meta;end
    assign receiver_loopback=flags_sync[0];
    assign receiver_time_valid=reference_locked && (!flags_sync[1] || pps_time_valid);
    assign receiver_context_valid=context_applied && receiver_context[328]==flags_sync[0] && receiver_context[320]==flags_sync[1];
    independent_model_queue receiver_queue (
        .clk(ctrl_clk),.rst_n(ctrl_rst_n),
        .wr_en(wr_en && wr_addr[15:8]==8'he6),.wr_addr(wr_addr[7:0]),
        .wr_data(wr_data),.wr_strb(wr_strb),.rd_addr(rd_addr[7:0]),.rd_data(receiver_registers),
        .consumer_clk(adc_clk),.model_rd_addr(receiver_rd_addr[11:0]),.model_rd_data(receiver_rd_data),
        .consumed_gray(receiver_consumed_gray),.published_gray(receiver_published_gray),
        .arm_toggle(receiver_arm),.cancel_toggle(receiver_cancel),.reset_toggle(receiver_reset),
        .active(receiver_active),.expired(receiver_expired),.time_invalid(receiver_time_invalid),
        .first_reference(receiver_first_reference),.configurable(queue_configurable)
    );
    independent_model_queue #(.MODEL_MAGIC(32'h534d4432),.IMMUTABLE_REVISION(1)) source_queue (
        .clk(ctrl_clk),.rst_n(ctrl_rst_n),
        .wr_en(wr_en && wr_addr[15:8]==8'hec),.wr_addr(wr_addr[7:0]),
        .wr_data(wr_data),.wr_strb(wr_strb),.rd_addr(rd_addr[7:0]),.rd_data(source_registers),
        .consumer_clk(source_clk),.model_rd_addr(source_rd_addr[11:0]),.model_rd_data(source_rd_data),
        .consumed_gray(source_consumed_gray),.published_gray(source_published_gray),
        .arm_toggle(source_arm),.cancel_toggle(source_cancel),.reset_toggle(source_reset),
        .active(source_active),.expired(source_expired),.time_invalid(source_time_invalid),
        .first_reference(source_first_reference),
        .descriptor_begin(source_descriptor_begin),.descriptor_staged(source_descriptor_staged),
        .descriptor_slot(source_descriptor_slot),.descriptor_identity(source_descriptor_identity)
    );
    pps_sample_capture pps_capture (
        .adc_clk(adc_clk),.adc_rst_n(adc_rst_n),.pps_in(pps_in),
        .reference_locked(reference_locked),.adc_sample0(adc_sample0),
        .ctrl_clk(ctrl_clk),.ctrl_rst_n(ctrl_rst_n),
        .wr_en(wr_en && wr_addr[15:8]==8'he9),.wr_addr(wr_addr[7:0]),
        .wr_data(wr_data),.wr_strb(wr_strb),.rd_addr(rd_addr[7:0]),.rd_data(pps_registers),
        .time_valid(pps_time_valid)
    );
    independent_time_context time_context (
        .ctrl_clk(ctrl_clk),.ctrl_rst_n(ctrl_rst_n),.configurable(receiver_configurable),.input_flags(receiver_flags),
        .wr_en(wr_en && wr_addr[15:8]==8'heb),.wr_addr(wr_addr[7:0]),.wr_data(wr_data),.wr_strb(wr_strb),
        .rd_addr(rd_addr[7:0]),.rd_data(time_registers),.adc_clk(adc_clk),.adc_rst_n(adc_rst_n),
        .context_data(receiver_context),.context_valid(context_applied));
    independent_source_calendar source_calendar (
        .ctrl_clk(ctrl_clk),.ctrl_rst_n(ctrl_rst_n),.source_reset(source_reset),
        .descriptor_begin(source_descriptor_begin),.descriptor_staged(source_descriptor_staged),
        .descriptor_slot(source_descriptor_slot),.descriptor_identity(source_descriptor_identity),
        .adc_clk(adc_clk),.adc_rst_n(adc_rst_n),.query_sample0(source_query_sample0),
        .expected_epoch(source_query_epoch),.expected_mapping(source_query_mapping),
        .identity(source_query_identity),.found(source_query_found));
    always_comb begin
        case(rd_addr[15:8])
            8'he6:rd_data=receiver_registers;
            8'he9:rd_data=pps_registers;
            8'hea:case(rd_addr[7:0])
                0:rd_data={30'd0,receiver_flags};
                4:rd_data=config_errors;
                8:rd_data={30'd0,applied_sync};
                12:rd_data={31'd0,receiver_configurable};
                8'h24:rd_data=32'h494e5032;
                default:rd_data=0;
            endcase
            8'hec:rd_data=source_registers;
            8'heb:rd_data=time_registers;
            default:rd_data=0;
        endcase
    end
endmodule
`default_nettype wire
