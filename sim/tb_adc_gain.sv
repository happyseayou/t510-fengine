`include "tb_common.svh"
module tb_adc_gain;
    logic clk=0, rst_n=0, clear=0;
    always #5 clk=~clk;
    logic [135:0] gain={8{17'd4096}};
    logic [1023:0] s_data=0;
    logic [63:0] s_sample0=0;
    logic s_valid=0, m_ready=0;
    wire s_ready,m_valid;
    wire [1023:0] m_data;
    wire [63:0] m_sample0;
    wire [255:0] counts;
    adc_time_gain dut(.*,.clip_counts(counts));
    logic request=0,snapshot_request=0;
    wire ack,snapshot_ack;
    wire [135:0] active_gain;
    wire [255:0] snapshot_counts;
    adc_gain_cdc cdc(.clk(clk),.rst_n(rst_n),.request(request),.snapshot_request(snapshot_request),
        .bank(gain),.clip_counts(counts),.ack(ack),.snapshot_ack(snapshot_ack),
        .active_gain(active_gain),.snapshot_counts(snapshot_counts));
    integer sent=0,received=0,cycles=0,clipped[0:7];
    logic [1023:0] expected[0:199];
    longint signed v,product,rounded;
    integer ch;
    logic [1023:0] held;
    logic held_valid=0;
    initial begin
        for(integer a=0;a<8;a=a+1) clipped[a]=0;
        repeat(4) @(negedge clk);rst_n=1;
        // Simultaneous distinct gains exercise lane mapping, rounding and saturation.
        gain={17'd65536,17'd16384,17'd8192,17'd4915,17'd4096,17'd2048,17'd512,17'd256};
        request=1;
        repeat(5) @(negedge clk);
        `TB_CHECK_EQ(ack,1'b1,"CDC ack")
        `TB_CHECK_EQ(active_gain,gain,"CDC bundled bank")
        while(received<200) begin
            m_ready=($urandom_range(0,3)!=0);
            s_valid=(sent<200 && $urandom_range(0,3)!=0);
            s_sample0=sent*4;
            for(integer j=0;j<64;j=j+1) s_data[j*16+:16]=$urandom;
            @(posedge clk);
            if(held_valid) `TB_CHECK_EQ(m_data,held,"backpressure holds output")
            held_valid=m_valid && !m_ready; held=m_data;
            if(s_valid && s_ready) begin
                for(integer j=0;j<64;j=j+1) begin
                    ch=(j/2)%8;v=$signed(s_data[j*16+:16]);
                    product=v*$unsigned(gain[ch*17+:17]);
                    rounded=((product<0 ? -product : product)+2048)/4096;
                    if(product<0) rounded=-rounded;
                    if(rounded>32767) begin rounded=32767;clipped[ch]++;end
                    if(rounded< -32768) begin rounded=-32768;clipped[ch]++;end
                    expected[sent][j*16+:16]=rounded;
                end
                sent++;
            end
            if(m_valid && m_ready) begin
                `TB_CHECK_EQ(m_data,expected[received],"TIME exact arithmetic")
                `TB_CHECK_EQ(m_sample0,received*4,"sample0 alignment")
                received++;
            end
            cycles++;
            if(cycles>2000) $fatal(1,"gain timeout");
            @(negedge clk);
        end
        s_valid=0;m_ready=1;
        for(integer a=0;a<8;a=a+1) `TB_CHECK_EQ(counts[a*32+:32],clipped[a],"per ADC clip count")
        snapshot_request=1;
        repeat(5) @(negedge clk);
        `TB_CHECK_EQ(snapshot_ack,1'b1,"snapshot ack")
        `TB_CHECK_EQ(snapshot_counts,counts,"coherent counter snapshot")
        clear=1;@(negedge clk);clear=0;
        `TB_CHECK_EQ(counts,256'd0,"clear counts")
        `TB_CHECK_EQ(active_gain,gain,"clear preserves gain")
        `TB_PASS("tb_adc_gain")
    end
endmodule
