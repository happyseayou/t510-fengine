`timescale 1ns/1ps
module tb_pfb_credit_queue;
    reg clk=0,rst_n=0,clear=0,run=0,ready=0;
    always #1.5515 clk=~clk;
    wire issue_ready,valid;
    reg issue=0;
    reg [13:0] in_flight=0;
    reg [31:0] delayed[0:13];
    wire [31:0] output_data;
    integer sent=0,received=0,cycles=0,checked=0,epoch=1,stalls=0;
    reg was_stalled=0;
    reg [31:0] held;
    feng_pipeline_credit_queue #(.WIDTH(32)) dut(
        .clk(clk),.rst_n(rst_n),.clear(clear),.issue(issue),.issue_ready(issue_ready),
        .enqueue(in_flight[13]),.input_data(delayed[13]),
        .output_data(output_data),.valid(valid),.ready(ready));
    always @(posedge clk)begin
        if(!rst_n || clear)begin
            in_flight<=0;sent=0;received=0;was_stalled=0;
        end else begin
            in_flight<={in_flight[12:0],issue};
            for(integer i=1;i<14;i=i+1)delayed[i]<=delayed[i-1];
            delayed[0]<=(epoch<<24)|sent;
            if(issue)sent=sent+1;
            if(was_stalled && valid && output_data!==held)$fatal(1,"credit queue changed stalled head");
            was_stalled=valid && !ready;held=output_data;
            if(valid && ready)begin
                if(output_data!==((epoch<<24)|received))$fatal(1,"credit queue order mismatch");
                received=received+1;checked=checked+1;
            end
            if(dut.reserved>32 || dut.reserved!=sent-received-issue+(valid&&ready))
                $fatal(1,"credit did not include every in-flight cell");
            if(!issue_ready)stalls=stalls+1;
        end
    end
    always @(negedge clk)begin
        cycles=cycles+1;
        issue=run && issue_ready && cycles%7<6;
        ready=cycles>300 && (cycles%53<35 || !run);
    end
    task automatic reset_queue;
        @(negedge clk);clear=1;run=0;
        repeat(3)@(negedge clk);
        epoch=epoch+1;clear=0;run=1;
    endtask
    initial begin
        repeat(4)@(negedge clk);rst_n=1;run=1;
        repeat(200)@(negedge clk);
        if(dut.reserved!=32 || sent!=32)$fatal(1,"stalled FFT exceeded or failed to fill credit");
        reset_queue();
        repeat(12000)@(negedge clk);
        reset_queue();
        repeat(1000)@(negedge clk);
        @(negedge clk);run=0;
        wait(received==sent && in_flight==0);
        repeat(10)@(negedge clk);
        if(valid || dut.reserved!=0 || stalls==0 || checked<6000)$fatal(1,"credit queue incomplete coverage");
        $display("PASS credit queue: %0d ordered cells, full reservation, stalls, wrap and clear with in-flight data",checked);
        $finish;
    end
    initial begin #100000;$fatal(1,"credit queue timeout");end
endmodule
