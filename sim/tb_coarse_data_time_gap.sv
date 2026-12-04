`timescale 1ns/1ps
// Regression for the injected ADC valid gap recorded in the original witness.
// Inject one missing physical ADC beat after warmup, retaining the continuous
// raw clock. The ring counts accepted words while its time tag subtracts a
// fixed physical duration. No mismatched output may retain science validity.
module tb_coarse_data_time_gap;
    reg clk=0,rst_n=0,run=0;
    always #5 clk=~clk;
    integer tick=0,seen=0,mismatches=0,invalid_beats=0,witness;
    wire [63:0] input_time=tick*64'd4;
    wire valid=run && tick!=1300;
    wire [1023:0] data;
    wire ready,out_valid;
    wire [1023:0] output_data;
    wire [63:0] output_time;
    wire [1343:0] extra;
    wire [511:0] first_error;
    wire [1343:0] static_extra=1344'd1<<224;
    generate for(genvar sample=0;sample<4;sample=sample+1)begin: sample_code
        for(genvar adc=0;adc<8;adc=adc+1)begin: lane
            assign data[sample*256+adc*32+:32]=32'(input_time+sample);
        end
    end endgenerate
    feng_coarse_delay dut(
        .clk(clk),.rst_n(rst_n),.clear(1'b0),.request(1'b0),
        .integrity_new_observation(1'b0),.integrity_record(first_error),
        .dynamic_selected(1'b0),.dynamic_valid(1'b0),.dynamic_extra(1344'd0),
        .static_extra(static_extra),.static_source_epoch(64'd0),
        .frame_accept(),.frame_sample0(),.cfg_delay(256'd0),
        .cfg_id(64'd0),.cfg_tag(64'd0),.cfg_crc(32'd0),.sample_rate_mode(2'd2),
        .s_data(data),.s_sample0(input_time),.s_reference_sample0(64'd0),
        .s_valid(valid),.s_ready(ready),.m_data(output_data),.m_sample0(output_time),
        .m_extra(extra),.m_valid(out_valid),.m_ready(1'b1));
    always @(posedge clk)if(rst_n && run)begin
        tick<=tick+1;
        if(valid && !ready)$fatal(1,"unexpected backpressure obscures isolated valid-gap stimulus");
        if(out_valid)begin
            seen=seen+1;
            if(extra[230])invalid_beats=invalid_beats+1;
            if(output_data[31:0]!==output_time[31:0])begin
                if(extra[255:224]!==64)$fatal(1,"mislabeled payload retained science validity");
                if(mismatches==0)begin
                    witness=$fopen("coarse-gap-witness.json","w");
                    $fdisplay(witness,"{\"origin\":\"injected RTL simulation\",\"physical_missing_beats\":1,\"claimed_sample0\":\"%0d\",\"payload_sample0\":\"%0d\",\"correction_flags\":64,\"hardware_root_cause_proven\":false,\"science_qualified\":false}",output_time,output_data[31:0]);
                    $fclose(witness);
                end
                mismatches=mismatches+1;
            end
        end
    end
    initial begin
        repeat(5)@(negedge clk);rst_n=1;run=1;
        wait(seen==1800);@(negedge clk);run=0;
        if(mismatches!=1025 || invalid_beats<mismatches || first_error[191:128]!=5200 || first_error[255:192]!=5204)
            $fatal(1,"gap regression did not retain exact missing physical time and invalidation");
        $display("PASS coarse data/time gap: all %0d mismatched beats invalid; first expected/actual=5200/5204; hardware root cause remains unproven",mismatches);
        $finish;
    end
    initial begin #100000;$fatal(1,"gap witness timeout");end
endmodule
