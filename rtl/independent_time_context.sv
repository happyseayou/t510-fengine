`default_nettype none
// Immutable receiver time binding. Seven u64s: receiver session, time mapping,
// sample anchor, TAI seconds, fractional ns, time flags, bound source epoch.
// Shadow data stays held until the receiving clock acknowledges the bundle.
module independent_time_context(
    input wire ctrl_clk,ctrl_rst_n,configurable,wr_en,
    input wire [1:0] input_flags,
    input wire [7:0] wr_addr,rd_addr,input wire [31:0] wr_data,input wire [3:0] wr_strb,
    output logic [31:0] rd_data,
    input wire adc_clk,adc_rst_n,
    output wire [447:0] context_data,output logic context_valid
);
    logic [447:0] shadow,applied;
    logic request,ack,request_valid,busy,valid;
    logic [31:0] errors;
    (* ASYNC_REG="TRUE" *) logic [1:0] req_sync,ack_sync;
    wire [63:0] flags=shadow[320+:64];
    wire shape=shadow[0+:64]!=0 && shadow[64+:64]!=0 && shadow[256+:64]<64'd1000000000 &&
        (flags & ~64'h107)==0 && ((flags&7)==1 || (flags&7)==2 || (flags&7)==4) &&
        (((flags&7)==4 && shadow[192+:128]==0) || ((flags&7)!=4 && shadow[192+:64]!=0)) &&
        ((flags[8] && shadow[384+:64]!=0) || (!flags[8] && shadow[384+:64]==0)) &&
        flags[8]==input_flags[0] && flags[0]==input_flags[1];
    generate for(genvar bank=0;bank<7;bank=bank+1)begin: adc_bank
        logic [63:0] payload;
        always_ff @(posedge adc_clk)if(req_sync[1]!=ack && request_valid)
            payload<=shadow[bank*64+:64];
        assign context_data[bank*64+:64]=payload;
    end endgenerate
    always_ff @(posedge adc_clk or negedge adc_rst_n)
        if(!adc_rst_n)begin req_sync<=0;ack<=0;context_valid<=0;end
        else begin
            req_sync<={req_sync[0],request};
            if(req_sync[1]!=ack)begin context_valid<=request_valid;ack<=req_sync[1];end
        end
    always_ff @(posedge ctrl_clk or negedge ctrl_rst_n)begin
        if(!ctrl_rst_n)begin shadow<=0;request<=0;request_valid<=0;busy<=0;valid<=0;errors<=0;ack_sync<=0;end
        else begin
            ack_sync<={ack_sync[0],ack};
            if(busy && ack_sync[1]==request)begin applied<=context_data;busy<=0;valid<=request_valid;end
            if(wr_en)begin
                if(wr_strb!=15 || busy)errors<=errors+1;
                else if(wr_addr==4 && wr_data==2)begin
                    request_valid<=0;request<=!request;busy<=1;valid<=0;
                end else if(!configurable)errors<=errors+1;
                else if(wr_addr==4 && wr_data==1 && shape)begin
                    request_valid<=1;request<=!request;busy<=1;valid<=0;
                end else if(wr_addr>=8'h10 && wr_addr<=8'h44 && wr_addr[1:0]==0)
                    shadow[(wr_addr-8'h10)*8+:32]<=wr_data;
                else errors<=errors+1;
            end
        end
    end
    always_comb begin
        rd_data=0;
        case(rd_addr)
            0:rd_data={30'd0,valid,busy};8:rd_data=errors;12:rd_data=32'h54494d32;
            default:begin
                if(rd_addr>=8'h10 && rd_addr<=8'h44 && rd_addr[1:0]==0)rd_data=shadow[(rd_addr-8'h10)*8+:32];
                if(valid && rd_addr>=8'h80 && rd_addr<=8'hb4 && rd_addr[1:0]==0)rd_data=applied[(rd_addr-8'h80)*8+:32];
            end
        endcase
    end
endmodule
`default_nettype wire
