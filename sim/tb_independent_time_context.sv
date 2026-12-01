`include "tb_common.svh"
module tb_independent_time_context;
    logic ctrl_clk=0,adc_clk=0,run_adc=1,ctrl_rst_n=0,adc_rst_n=0,configurable=1,wr_en=0;
    always #3 ctrl_clk=~ctrl_clk;
    always #5 if(run_adc)adc_clk=~adc_clk;
    logic [1:0] input_flags=1;
    logic [7:0] wr_addr=0,rd_addr=0;logic [31:0] wr_data=0;wire [31:0] rd_data;
    wire [447:0] context_data;wire context_valid;
    independent_time_context dut(.ctrl_clk(ctrl_clk),.ctrl_rst_n(ctrl_rst_n),.adc_clk(adc_clk),.adc_rst_n(adc_rst_n),
        .configurable(configurable),.input_flags(input_flags),.wr_en(wr_en),.wr_addr(wr_addr),.wr_data(wr_data),.wr_strb(4'hf),
        .rd_addr(rd_addr),.rd_data(rd_data),.context_data(context_data),.context_valid(context_valid));
    task write(input [7:0] a,input [31:0] d);
        begin @(negedge ctrl_clk);wr_en=1;wr_addr=a;wr_data=d;@(negedge ctrl_clk);wr_en=0;end
    endtask
    task load(input [447:0] payload);
        begin for(integer i=0;i<14;i=i+1)write(8'h10+i*4,payload[i*32+:32]);end
    endtask
    task wait_ack;
        integer timeout;begin
            rd_addr=0;#1;timeout=0;
            while(rd_data[0] && timeout<50)begin @(negedge ctrl_clk);timeout=timeout+1;end
            if(timeout==50)$fatal(1,"time context ack timeout");
        end
    endtask
    logic [447:0] first,second,broken;
    initial begin
        first={64'd19,64'h102,64'd123,64'd1790000000,64'h800000000000000c,64'h800000000000001d,64'h8000000000000011};
        second=first;second[0+:64]=64'h8000000000000022;
        repeat(6)@(negedge ctrl_clk);ctrl_rst_n=1;adc_rst_n=1;
        load(first);write(4,1);wait_ack();
        `TB_CHECK(context_valid,"ADC accepted time context")
        `TB_CHECK_EQ(context_data,first,"atomic context retains all uint64 fields")
        for(integer i=0;i<14;i=i+1)begin rd_addr=8'h80+i*4;#1;`TB_CHECK_EQ(rd_data,first[i*32+:32],"coherent applied readback") end
        configurable=0;write(8'h10,32'd9);rd_addr=8;#1;`TB_CHECK_EQ(rd_data,1,"active context is immutable")
        `TB_CHECK_EQ(context_data,first,"rejected write leaves ADC binding unchanged")
        configurable=1;load(second);
        @(negedge adc_clk);run_adc=0;write(4,1);repeat(16)@(negedge ctrl_clk);
        rd_addr=0;#1;`TB_CHECK_EQ(rd_data,1,"stopped ADC clock cannot acknowledge context")
        `TB_CHECK_EQ(context_data,first,"bundle cannot tear while apply is pending")
        run_adc=1;wait_ack();`TB_CHECK_EQ(context_data,second,"new context applies atomically")
        configurable=0;write(4,2);wait_ack();
        `TB_CHECK(!context_valid,"active time validity can be revoked")
        configurable=1;broken=second;broken[256+:64]=1000000000;load(broken);write(4,1);
        rd_addr=8;#1;`TB_CHECK_EQ(rd_data,2,"nanosecond fraction range is enforced")
        `TB_CHECK(!context_valid,"invalid time context never becomes valid")
        `TB_PASS("tb_independent_time_context")
    end
    initial begin #20000;$fatal(1,"time context timeout");end
endmodule
