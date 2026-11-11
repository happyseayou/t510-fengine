`timescale 1ns/1ps
module tb_science_ingress;
    reg clk=0; always #5 clk=~clk;
    reg rst_n=0,clear=0,s_valid=0,m_ready=0;
    reg [1:0] rate=2;
    reg [1023:0] data_in=0;
    reg [63:0] time_in=0;
    wire s_ready,m_valid;
    wire [1023:0] data_out;
    wire [63:0] time_out,reference_out;
    reg [1151:0] expected[0:16383];
    integer sent=0,seen=0,checked=0;
    reg stalled=0;
    reg [1151:0] held;
    reg [63:0] random_time=64'hd51e7b92a476038f;
    feng_correction_ingress dut(.clk(clk),.rst_n(rst_n),.clear(clear),
        .sample_rate_mode(rate),.s_data(data_in),.s_sample0(time_in),.s_valid(s_valid),.s_ready(s_ready),
        .m_data(data_out),.m_sample0(time_out),.m_reference_sample0(reference_out),.m_valid(m_valid),.m_ready(m_ready));
    always @(posedge clk) begin
        if(!rst_n || clear) begin seen=sent;stalled=0;end
        else begin
            if(stalled && (!m_valid || {reference_out,time_out,data_out}!==held))
                $fatal(1,"ingress changed its output under backpressure");
            stalled=m_valid && !m_ready;held={reference_out,time_out,data_out};
            if(m_valid && m_ready) begin
                if(seen>=sent || {reference_out,time_out,data_out}!==expected[seen])
                    $fatal(1,"ingress payload/time mismatch rate=%0d item=%0d",rate,seen);
                seen=seen+1;checked=checked+1;
            end
            if(s_valid && s_ready) begin
                expected[sent]={time_in-(rate==1 ? 64'd8200 : 64'd4100),time_in,data_in};sent=sent+1;
            end
        end
    end
    task drive(input integer count,input integer gaps);
        begin
            for(integer i=0;i<count;i=i+1) begin
                @(negedge clk);
                random_time=random_time^(random_time<<13);random_time=random_time^(random_time>>7);random_time=random_time^(random_time<<17);
                m_ready=!gaps || i%7!=0;s_valid=!gaps || i%5!=0;
                // A stalled producer must keep its pending beat unchanged.
                if(s_ready || !s_valid) begin
                    case(i%16)
                        0:time_in=0;1:time_in=4099;2:time_in=4100;3:time_in=8200;
                        4:time_in=64'h0000000100000000;5:time_in=64'h0001000000000000;
                        6:time_in=64'hffffffffffffffff;7:time_in=64'h0000000000010000;
                        default:time_in=random_time;
                    endcase
                    for(integer lane=0;lane<32;lane=lane+1) data_in[lane*32+:32]=random_time[31:0]^(i*32+lane);
                end
            end
            @(negedge clk);s_valid=0;m_ready=1;
            repeat(3)@(negedge clk);
            if(seen!=sent)$fatal(1,"ingress did not drain");
        end
    endtask
    initial begin
        repeat(3)@(negedge clk);rst_n=1;
        for(integer mode=0;mode<2;mode=mode+1) begin
            rate=mode==0 ? 2 : 1;
            drive(4096,1);drive(1024,0);
            // Clear a deliberately occupied output, then restart at unrelated
            // timestamps. Stale payload is legal internally but never VALID.
            @(negedge clk);m_ready=0;s_valid=1;
            repeat(3)@(negedge clk);
            clear=1;s_valid=0;
            @(negedge clk);clear=0;m_ready=1;
            drive(128,0);
        end
        if(checked<8000)$fatal(1,"insufficient ingress checks");
        $display("PASS correction ingress %0d beats: both rates, 64-bit borrow/wrap, throughput, stalls and clear",checked);$finish;
    end
    initial begin #200000;$fatal(1,"ingress timeout");end
endmodule
