`default_nettype none
// Independent DAC/ADC short captures. Each side stores its OWN data-time tags;
// trigger synchronizer latency is never used as a time-map calibration.
module science_capture_bank (
    input wire clk,rst_n,request,abort_toggle,
    input wire [2:0] channel,input wire [10:0] requested_beats,
    input wire [127:0] selected_data,input wire [63:0] sample0,input wire valid,
    output logic ack,output logic [63:0] first_sample0,
    output logic [10:0] captured_beats,output logic fault,
    input wire rd_clk,input wire [11:0] rd_index,output wire [31:0] rd_data
);
    (* ASYNC_REG="TRUE" *) logic [1:0] req_sync,abort_sync;
    logic req_seen,abort_seen,running;
    logic [63:0] last_sample0;
    wire capture=running && valid && captured_beats<requested_beats;
    wire [31:0] bank_data[0:3];
    logic [1:0] read_bank;
    genvar g;
    generate for(g=0;g<4;g=g+1) begin : bank
        (* ram_style="block" *) logic [31:0] mem[0:1023];
        logic [31:0] read_q;
        always_ff @(posedge clk) if(capture) mem[captured_beats[9:0]]<=selected_data[g*32+:32];
        always_ff @(posedge rd_clk) read_q<=mem[rd_index[11:2]];
        assign bank_data[g]=read_q;
    end endgenerate
    always_ff @(posedge rd_clk) read_bank<=rd_index[1:0];
    assign rd_data=bank_data[read_bank];
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            req_sync<=0;abort_sync<=0;req_seen<=0;abort_seen<=0;running<=0;
            ack<=0;first_sample0<=0;captured_beats<=0;fault<=0;last_sample0<=0;
        end else begin
            req_sync<={req_sync[0],request};abort_sync<={abort_sync[0],abort_toggle};
            if(abort_sync[1]!=abort_seen) begin
                abort_seen<=abort_sync[1];running<=0;fault<=1;ack<=req_sync[1];
            end else if(req_sync[1]!=req_seen) begin
                req_seen<=req_sync[1];running<=1;captured_beats<=0;fault<=0;
            end else if(capture) begin
                if(captured_beats==0) first_sample0<=sample0;
                else if(sample0!=last_sample0+4) fault<=1;
                last_sample0<=sample0;captured_beats<=captured_beats+1;
                if(captured_beats+1==requested_beats) begin running<=0;ack<=req_seen;end
            end
        end
    end
endmodule

module science_timing_capture (
    input wire ctrl_clk,ctrl_rst_n,
    input wire wr_en,input wire [7:0] wr_addr,input wire [31:0] wr_data,input wire [3:0] wr_strb,
    input wire [7:0] rd_addr,output logic [31:0] rd_data,
    input wire dac_clk,dac_rst_n,input wire [1023:0] dac_data,input wire [63:0] dac_sample0,input wire dac_valid,
    input wire adc_clk,adc_rst_n,input wire [1023:0] adc_data,input wire [63:0] adc_sample0,input wire adc_valid
);
    logic request,abort_toggle;
    logic [2:0] dac_channel,adc_channel,held_dac_channel,held_adc_channel;
    logic [10:0] beats,held_beats;
    logic [11:0] read_index;
    logic [31:0] errors;
    wire dac_ack,adc_ack,dac_fault,adc_fault;
    wire [63:0] dac_first,adc_first;
    wire [10:0] dac_count,adc_count;
    wire [31:0] dac_read,adc_read;
    (* ASYNC_REG="TRUE" *) logic [1:0] dac_ack_sync,adc_ack_sync;
    wire busy=(dac_ack_sync[1]!=request)||(adc_ack_sync[1]!=request);
    logic [127:0] chosen_adc;
    always_comb for(integer i=0;i<4;i=i+1) chosen_adc[i*32+:32]=adc_data[i*256+held_adc_channel*32+:32];
    science_capture_bank dac_bank(.clk(dac_clk),.rst_n(dac_rst_n),.request(request),.abort_toggle(abort_toggle),
        .channel(held_dac_channel),.requested_beats(held_beats),.selected_data(dac_data[held_dac_channel*128+:128]),
        .sample0(dac_sample0),.valid(dac_valid),.ack(dac_ack),.first_sample0(dac_first),
        .captured_beats(dac_count),.fault(dac_fault),.rd_clk(ctrl_clk),.rd_index(read_index),.rd_data(dac_read));
    science_capture_bank adc_bank(.clk(adc_clk),.rst_n(adc_rst_n),.request(request),.abort_toggle(abort_toggle),
        .channel(held_adc_channel),.requested_beats(held_beats),.selected_data(chosen_adc),
        .sample0(adc_sample0),.valid(adc_valid),.ack(adc_ack),.first_sample0(adc_first),
        .captured_beats(adc_count),.fault(adc_fault),.rd_clk(ctrl_clk),.rd_index(read_index),.rd_data(adc_read));
    always_ff @(posedge ctrl_clk or negedge ctrl_rst_n) begin
        if(!ctrl_rst_n) begin
            request<=0;abort_toggle<=0;dac_channel<=0;adc_channel<=0;held_dac_channel<=0;held_adc_channel<=0;
            beats<=1024;held_beats<=1024;read_index<=0;errors<=0;dac_ack_sync<=0;adc_ack_sync<=0;
        end else begin
            dac_ack_sync<={dac_ack_sync[0],dac_ack};adc_ack_sync<={adc_ack_sync[0],adc_ack};
            if(wr_en) begin
                if(wr_strb!=15) errors<=errors+1;
                else if(wr_addr==4 && wr_data==2) abort_toggle<=!abort_toggle;
                else if(busy) errors<=errors+1;
                else case(wr_addr)
                    8'h04: if(wr_data==1 && beats>0 && beats<=1024) begin
                        held_dac_channel<=dac_channel;held_adc_channel<=adc_channel;held_beats<=beats;request<=!request;
                    end else errors<=errors+1;
                    8'h10: if(wr_data<8) dac_channel<=wr_data[2:0];else errors<=errors+1;
                    8'h14: if(wr_data<8) adc_channel<=wr_data[2:0];else errors<=errors+1;
                    8'h18: if(wr_data>0 && wr_data<=1024) beats<=wr_data[10:0];else errors<=errors+1;
                    8'h1c: if(wr_data<4096) read_index<=wr_data[11:0];else errors<=errors+1;
                    default:errors<=errors+1;
                endcase
            end
        end
    end
    always_comb begin
        rd_data=0;
        case(rd_addr)
            8'h00:rd_data=32'h43415031;
            8'h08:rd_data={28'd0,adc_fault,dac_fault,!busy,busy};
            8'h0c:rd_data=errors;
            8'h10:rd_data={29'd0,held_dac_channel};8'h14:rd_data={29'd0,held_adc_channel};
            8'h18:rd_data={21'd0,held_beats};8'h1c:rd_data={20'd0,read_index};
            8'h20:rd_data=dac_read;8'h24:rd_data=adc_read;
            8'h28:rd_data=busy ? 0 : dac_first[31:0];8'h2c:rd_data=busy ? 0 : dac_first[63:32];
            8'h30:rd_data=busy ? 0 : adc_first[31:0];8'h34:rd_data=busy ? 0 : adc_first[63:32];
            8'h38:rd_data=busy ? 0 : {21'd0,dac_count};8'h3c:rd_data=busy ? 0 : {21'd0,adc_count};
            default:rd_data=0;
        endcase
    end
endmodule
`default_nettype wire
