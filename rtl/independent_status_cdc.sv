`default_nettype none
// Continuous acknowledged snapshots, rather than independent live u64 CDCs.
// A stalled source clock withdraws freshness before the coarse common wait.
module independent_status_cdc #(parameter integer WIDTH=256,MAX_AGE=128)(
    input wire source_clk,source_rst_n,input wire [WIDTH-1:0] source_status,
    input wire adc_clk,adc_rst_n,
    output logic [WIDTH-1:0] status,output wire fresh,output logic fault
);
    logic request,ack,busy,seen;
    logic [$clog2(MAX_AGE+1)-1:0] age;
    logic [WIDTH-1:0] held;
    (* ASYNC_REG="TRUE" *) logic [1:0] req_sync,ack_sync;
    always_ff @(posedge source_clk or negedge source_rst_n)
        if(!source_rst_n)begin req_sync<=0;ack<=0;end
        else begin
            req_sync<={req_sync[0],request};
            if(req_sync[1]!=ack)begin held<=source_status;ack<=req_sync[1];end
        end
    always_ff @(posedge adc_clk or negedge adc_rst_n)
        if(!adc_rst_n)begin request<=0;busy<=0;seen<=0;age<=MAX_AGE;ack_sync<=0;fault<=0;end
        else begin
            ack_sync<={ack_sync[0],ack};
            if(age<MAX_AGE)age<=age+1'b1;
            if(seen && age==MAX_AGE-1)fault<=1;
            if(!busy)begin request<=!request;busy<=1;end
            else if(ack_sync[1]==request)begin
                status<=held;seen<=1;age<=0;busy<=0;
                if(seen && status[64+:64]!=held[64+:64])fault<=0;
            end
        end
    assign fresh=seen && age<MAX_AGE && !fault;
endmodule
`default_nettype wire
