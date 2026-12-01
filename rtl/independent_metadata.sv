`default_nettype none
// Runs in the slow ADC domain, before the immutable descriptor enters PFB.
// The source interval is selected by this sample's time and an acknowledged
// DAC execution watermark; a live "current model" is never used as its ID.
module independent_metadata(
    input wire [1855:0] s_extra,
    input wire source_found,source_status_fresh,
    input wire [319:0] source_identity,
    input wire [255:0] source_status,
    output logic [1855:0] m_extra
);
    wire loopback=s_extra[1832];
    logic [31:0] source_flags;
    always_comb begin
        m_extra=s_extra;source_flags=0;
        if(loopback)begin
            source_flags=32'd64;
            if(source_status_fresh)begin
                if(source_status[193])source_flags=32'd32;
                else if(source_status[194] || source_status[196])source_flags=32'd64;
                else if(source_status[195])source_flags=32'd8;
                else if(source_status[197])source_flags=32'd4;
                else if(source_status[192] && source_found &&
                    source_status[127:64]==s_extra[447:384] && source_status[191:128]==s_extra[1408+:64] &&
                    source_identity[255:192]==s_extra[447:384] && source_identity[319:256]==s_extra[1408+:64] &&
                    source_identity[63:0]<=source_status[63:0])source_flags=32'd1;
            end
            m_extra[511:448]=source_found ? source_identity[63:0] : 64'd0;
            m_extra[1664+:64]=source_found ? source_identity[127:64] : 64'd0;
            m_extra[1728+:64]=source_found ? source_identity[191:128] : 64'd0;
            if(source_flags!=1)m_extra[255:224]=(s_extra[255:224]&~32'd1)|source_flags;
        end else begin
            m_extra[511:384]=0;m_extra[1664+:128]=0;
        end
        m_extra[1792+:32]=source_flags;
    end
endmodule
`default_nettype wire
