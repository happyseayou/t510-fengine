`default_nettype none
// Small descriptor history, independent of receiver lifetime. Entries are
// invalidated at BEGIN, long before their CRC-verified atomic replacement.
// Current and next intervals are cached, so ordinary continuation needs no
// eight-frame invalid window. Lookup can reacquire after a receiver time jump.
module independent_source_calendar(
    input wire ctrl_clk,ctrl_rst_n,source_reset,descriptor_begin,descriptor_staged,
    input wire [4:0] descriptor_slot,input wire [319:0] descriptor_identity,
    input wire adc_clk,adc_rst_n,
    input wire [63:0] query_sample0,expected_epoch,expected_mapping,
    output wire [319:0] identity,output wire found
);
    logic [31:0] valid_mask;
    logic reset_seen;
    (* ASYNC_REG="TRUE" *) logic [31:0] valid_meta,valid_sync;
    (* ASYNC_REG="TRUE" *) logic [1:0] reset_sync;
    logic adc_reset_seen;
    wire [319:0] read_entry;
    logic [4:0] scan_slot;
    logic read_valid;
    generate for(genvar bank=0;bank<5;bank=bank+1)begin: history_bank
        (* ram_style="distributed" *) logic [63:0] entries[0:31];
        logic [63:0] data;
        always_ff @(posedge ctrl_clk)if(descriptor_staged)entries[descriptor_slot]<=descriptor_identity[bank*64+:64];
        always_ff @(posedge adc_clk)data<=entries[scan_slot];
        assign read_entry[bank*64+:64]=data;
    end endgenerate
    always_ff @(posedge ctrl_clk or negedge ctrl_rst_n)
        if(!ctrl_rst_n)begin valid_mask<=0;reset_seen<=0;end
        else if(source_reset!=reset_seen)begin valid_mask<=0;reset_seen<=source_reset;end
        else begin
            if(descriptor_begin)valid_mask[descriptor_slot]<=0;
            if(descriptor_staged)valid_mask[descriptor_slot]<=1;
        end
    logic [319:0] current_entry,next_entry;
    logic current_valid,next_valid;
    logic [63:0] held_epoch,held_mapping;
    wire current_covers=current_valid && current_entry[127:64]<=query_sample0 && query_sample0<current_entry[191:128];
    wire next_covers=next_valid && next_entry[127:64]<=query_sample0 && query_sample0<next_entry[191:128];
    wire binding_matches=held_epoch==expected_epoch && held_mapping==expected_mapping;
    assign found=binding_matches && (current_covers || next_covers);
    assign identity=next_covers ? next_entry : current_entry;
    always_ff @(posedge adc_clk or negedge adc_rst_n)begin
        if(!adc_rst_n)begin
            valid_meta<=0;valid_sync<=0;reset_sync<=0;adc_reset_seen<=0;
            scan_slot<=0;read_valid<=0;current_valid<=0;next_valid<=0;held_epoch<=0;held_mapping<=0;
        end else begin
            valid_meta<=valid_mask;valid_sync<=valid_meta;reset_sync<={reset_sync[0],source_reset};
            read_valid<=valid_sync[scan_slot];scan_slot<=scan_slot+1'b1;
            if(reset_sync[1]!=adc_reset_seen || !binding_matches)begin
                adc_reset_seen<=reset_sync[1];held_epoch<=expected_epoch;held_mapping<=expected_mapping;
                current_valid<=0;next_valid<=0;read_valid<=0;scan_slot<=0;
            end else begin
                if(next_covers)begin current_entry<=next_entry;current_valid<=1;next_valid<=0;end
                if(read_valid && read_entry[255:192]==expected_epoch && read_entry[319:256]==expected_mapping &&
                   read_entry[63:0]!=0 && read_entry[191:128]>read_entry[127:64])begin
                    if(read_entry[127:64]<=query_sample0 && query_sample0<read_entry[191:128])begin
                        if(!current_covers || current_entry[63:0]!=read_entry[63:0])begin
                            current_entry<=read_entry;current_valid<=1;next_valid<=0;
                        end
                    end else if(current_valid && read_entry[127:64]==current_entry[191:128] && read_entry[63:0]>current_entry[63:0])begin
                        next_entry<=read_entry;next_valid<=1;
                    end
                end
            end
        end
    end
endmodule
`default_nettype wire
