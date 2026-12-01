`default_nettype none
// PL PPS timestamp, independently of observation start/stop. Capture bundles
// cross into control only after an acknowledged snapshot, never as live u64s.
module pps_sample_capture(
    input wire adc_clk,adc_rst_n,pps_in,reference_locked,
    input wire [63:0] adc_sample0,
    input wire ctrl_clk,ctrl_rst_n,wr_en,
    input wire [7:0] wr_addr,rd_addr,
    input wire [31:0] wr_data,
    input wire [3:0] wr_strb,
    output logic [31:0] rd_data,
    output wire time_valid
);
    (* ASYNC_REG="TRUE" *) logic [2:0] pps_sync;
    logic last_pps,seen;
    logic [63:0] sequence_number,pps_sample0;
    logic request,ack;
    (* ASYNC_REG="TRUE" *) logic [1:0] request_sync,ack_sync;
    logic [63:0] held_sequence,held_sample0,held_current_sample0;
    logic [1:0] held_flags;
    logic [63:0] snap_sequence,snap_sample0,snap_current_sample0;
    logic [1:0] snap_flags;
    logic busy,valid;
    logic [31:0] errors;
    assign time_valid=seen&&reference_locked&&(adc_sample0-pps_sample0<=64'd352000000);
    always_ff @(posedge adc_clk or negedge adc_rst_n)begin
        if(!adc_rst_n)begin
            pps_sync<=0;last_pps<=0;seen<=0;sequence_number<=0;pps_sample0<=0;
            request_sync<=0;ack<=0;held_sequence<=0;held_sample0<=0;held_current_sample0<=0;held_flags<=0;
        end else begin
            pps_sync<={pps_sync[1:0],pps_in};last_pps<=pps_sync[2];
            request_sync<={request_sync[0],request};
            if(pps_sync[2]&&!last_pps)begin sequence_number<=sequence_number+1;pps_sample0<=adc_sample0-64'd12;seen<=1;end
            if(request_sync[1]!=ack)begin
                held_sequence<=sequence_number;held_sample0<=pps_sample0;
                held_current_sample0<=adc_sample0;
                held_flags<={reference_locked,time_valid};ack<=request_sync[1];
            end
        end
    end
    always_comb begin
        rd_data=0;
        case(rd_addr)
            0:rd_data={28'd0,snap_flags,valid,busy};
            8:rd_data=snap_sample0[31:0];12:rd_data=snap_sample0[63:32];
            16:rd_data=snap_sequence[31:0];20:rd_data=snap_sequence[63:32];
            24:rd_data=32'd4;28:rd_data=32'd320000000;32:rd_data=errors;
            36:rd_data=32'h50505332;
            40:rd_data=snap_current_sample0[31:0];44:rd_data=snap_current_sample0[63:32];
            default:rd_data=0;
        endcase
    end
    always_ff @(posedge ctrl_clk or negedge ctrl_rst_n)begin
        if(!ctrl_rst_n)begin request<=0;ack_sync<=0;snap_sequence<=0;snap_sample0<=0;snap_current_sample0<=0;snap_flags<=0;busy<=0;valid<=0;errors<=0;end
        else begin
            ack_sync<={ack_sync[0],ack};
            if(busy&&ack_sync[1]==request)begin
                snap_sequence<=held_sequence;snap_sample0<=held_sample0;snap_flags<=held_flags;busy<=0;valid<=1;
                snap_current_sample0<=held_current_sample0;
            end
            if(wr_en)begin
                if(wr_addr==4&&wr_data==1&&wr_strb==15&&!busy)begin request<=!request;busy<=1;valid<=0;end
                else errors<=errors+1;
            end
        end
    end
endmodule
`default_nettype wire
