`timescale 1ns/1ps
module tb_coarse_metadata_pipeline;
    reg clk=0;always #5 clk=~clk;
    reg rst_n=0,clear=0,send=0,ready=1;
    reg [1:0] rate=2;
    reg [63:0] base=64'h1234fffff000;
    integer sent=0,seen=0,epoch=1,checked=0;
    reg [31:0] rng=32'h91b467ae;
    wire s_ready,m_valid;
    wire [63:0] m_sample0;
    wire [1343:0] m_extra;
    wire [255:0] delay_codes={8{32'sd268369920}}; // +4095 samples
    function automatic [1343:0] description(input integer frame, ep);
        reg [1343:0] value;
        begin
            for(integer w=0;w<42;w=w+1)value[w*32+:32]=32'h9ad78000^(frame*43+w)^(ep<<24);
            value[1280]=1;
            case(frame%5)
                0:value[255:224]=32'd32; // combine expiry with missing history
                1:value[255:224]=32'd1;
                2:value[255:224]=32'd2;
                3:value[255:224]=32'd8;
                4:value[255:224]=32'd64;
            endcase
            description=value;
        end
    endfunction
    wire [1343:0] dynamic_extra=description(sent<1025 ? 0 : (sent-1025)/1024,epoch);
    feng_coarse_delay dut(.clk(clk),.rst_n(rst_n),.clear(clear),.request(1'b0),
        .dynamic_selected(1'b1),.dynamic_valid(1'b1),.dynamic_extra(dynamic_extra),.static_source_epoch(64'd0),
        .frame_accept(),.frame_sample0(),.cfg_delay(delay_codes),.cfg_id(64'd0),.cfg_tag(64'd0),.cfg_crc(32'd0),
        .sample_rate_mode(rate),.s_data(1024'd0),.s_sample0(base+sent*(rate==1 ? 8 : 4)),.s_reference_sample0(64'd0),
        .s_valid(send),.s_ready(s_ready),.m_data(),.m_sample0(m_sample0),.m_extra(m_extra),.m_valid(m_valid),.m_ready(ready));
    reg [1343:0] expected;
    always @(posedge clk) if(rst_n && !clear)begin
        if(send && s_ready)sent<=sent+1;
        if(m_valid && ready)begin
            expected=description(seen/1024,epoch);
            if(seen<1024)expected[255:224]=(expected[255:224]&~32'd1)|32'd4;
            if(m_extra!==expected || m_sample0!==base+seen*(rate==1 ? 8 : 4))
                $fatal(1,"coarse metadata alignment epoch%0d beat%0d gotflags%h expected%h sample%h",epoch,seen,m_extra[255:224],expected[255:224],m_sample0);
            seen=seen+1;checked=checked+1;
        end
    end
    always @(negedge clk)begin
        rng={rng[30:0],rng[31]^rng[21]^rng[1]^rng[0]};
        ready=rng[3:0]!=0;
    end
    initial begin
        repeat(5)@(negedge clk);rst_n=1;
        repeat(5)@(negedge clk);send=1;
        for(integer segment=0;segment<3;segment=segment+1)begin
            wait(seen>=5200);@(negedge clk);clear=1;send=0;
            repeat(3)@(negedge clk);sent=0;seen=0;epoch=epoch+1;
            rate=segment[0] ? 2 : 1;base=base+64'h100000000;
            clear=0;send=1;
        end
        wait(seen>=5200);
        $display("PASS coarse metadata: %0d exact descriptions and timestamps, dynamic flags/history union, both rates, backpressure and queued clear",checked);$finish;
    end
    initial begin #1000000;$fatal(1,"coarse metadata timeout");end
endmodule
