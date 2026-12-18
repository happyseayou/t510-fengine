`timescale 1ns/1ps
module tb_science_source_guards;
    logic clk=0;always #5 clk=~clk;
    logic rst_n=0,enable=0,mode_wideband=0,model_load=0,sink_ready=1;
    logic [1:0] frequency_select=0;
    logic calibration_marker=0;
    logic [1:0] iq_mode=2;
    logic [15:0] rms_adu=512;
    logic [63:0] raw_sample0=0,source_epoch=1,reference_sample0=0,valid_until_sample0=100000;
    logic [511:0] delay_q48_vec=0,delay_rate_q48_vec=0,phase_u64_vec=0,phase_rate_i64_vec=0;
    wire [1023:0] m_data;
    wire [63:0] m_sample0,m_source_epoch,invalid_sample_count,sink_refusal_count;
    wire m_valid,m_history_short,m_expired,fault;
    wire [255:0] saturation_count_vec;
    science_dac_source dut(.output_enable(1'b1),.*);
    always @(posedge clk) if(rst_n) raw_sample0<=raw_sample0+4;
    task load;
        begin
            @(negedge clk);model_load=1;reference_sample0=raw_sample0;
            @(negedge clk);model_load=0;
        end
    endtask
    task recover;
        begin
            @(negedge clk);source_epoch=source_epoch+1;
            delay_q48_vec=0;delay_rate_q48_vec=0;
            repeat(3)@(negedge clk);load();repeat(16)@(negedge clk);
            if(fault || !m_valid || m_source_epoch!=source_epoch)$fatal(1,"new epoch recovery failed");
        end
    endtask
    initial begin
        repeat(3)@(negedge clk);rst_n=1;enable=1;
        load();repeat(16)@(negedge clk);
        if(!m_valid || fault)$fatal(1,"initial model failed");
        sink_ready=0;repeat(4)@(negedge clk);sink_ready=1;
        if(sink_refusal_count==0)$fatal(1,"sink refusal not counted");
        delay_q48_vec[63:0]=64'h1000000000000000;load();repeat(12)@(negedge clk);
        if(!fault || m_valid)$fatal(1,"out-of-range delay was valid");
        recover();
        delay_rate_q48_vec[63:0]=64'h0000000400000001;load();repeat(12)@(negedge clk);
        if(!fault || m_valid)$fatal(1,"out-of-budget shared fraction rate was valid");
        recover();
        @(negedge clk);raw_sample0=raw_sample0+4;repeat(12)@(negedge clk);
        if(!fault || m_valid)$fatal(1,"raw time discontinuity was valid");
        recover();
        rms_adu=65535;repeat(24)@(negedge clk);
        if(saturation_count_vec==0)$fatal(1,"source clipped without saturation count");
        rms_adu=512;recover();
        if(saturation_count_vec!=0 || sink_refusal_count!=0)$fatal(1,"new epoch did not reset counters");
        $display("PASS source guards range/rate/time/sink/saturation/epoch");$finish;
    end
    initial begin #100000;$fatal(1,"timeout");end
endmodule
