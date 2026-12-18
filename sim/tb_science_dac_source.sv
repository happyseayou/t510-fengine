`timescale 1ns/1ps
module tb_science_dac_source;
    logic clk=0;always #5 clk=~clk;
    logic rst_n=0,enable=0,mode_wideband=0,model_load=0,sink_ready=1;
    logic [1:0] frequency_select=0;
    logic calibration_marker=0;
    logic [1:0] iq_mode=0;
    logic [15:0] rms_adu=512;
    logic [63:0] raw_sample0=0,source_epoch=1,reference_sample0=0,valid_until_sample0=64'd100000;
    logic [511:0] delay_q48_vec=0,delay_rate_q48_vec=0,phase_u64_vec=0,phase_rate_i64_vec=0;
    wire [1023:0] m_data;
    wire [63:0] m_sample0,m_source_epoch,invalid_sample_count,sink_refusal_count;
    wire m_valid,m_history_short,m_expired,fault;
    wire [255:0] saturation_count_vec;
    science_dac_source dut(.output_enable(1'b1),.*);
    integer i,n,fd,wide_arg,mode_arg,cycles,rate_arg,endpoint_arg,frequency_arg,marker_arg,zero_arg;
    string output_path;
    initial begin
        wide_arg=0;mode_arg=0;cycles=96;rate_arg=0;endpoint_arg=0;
        if($value$plusargs("WIDE=%d",wide_arg)) mode_wideband=wide_arg!=0;
        if($value$plusargs("IQMODE=%d",mode_arg)) iq_mode=mode_arg;
        if($value$plusargs("CYCLES=%d",cycles)) begin end
        if($value$plusargs("RATE=%d",rate_arg)) begin end
        if($value$plusargs("ENDPOINTS=%d",endpoint_arg)) begin end
        zero_arg=0;
        if($value$plusargs("ZERO_MODEL=%d",zero_arg)) begin end
        if(!$value$plusargs("OUTPUT=%s",output_path)) output_path="source-output.txt";
        frequency_arg=0;marker_arg=0;
        if($value$plusargs("FREQUENCY=%d",frequency_arg)) frequency_select=frequency_arg;
        if($value$plusargs("MARKER=%d",marker_arg)) calibration_marker=marker_arg;
        fd=$fopen(output_path,"w");
        for(i=0;i<8;i=i+1) begin
            // Includes sign, packed-boundary and fractional cases.
            delay_q48_vec[i*64 +: 64]=$signed(i-4)*64'sh0001400000000000;
            phase_u64_vec[i*64 +: 64]=64'h1000000000000000*i;
            delay_rate_q48_vec[i*64 +: 64]=wide_arg ? 0 : $signed(i-3)*64'sh0000000100000000;
            phase_rate_i64_vec[i*64 +: 64]=$signed(i-2)*64'sh0000010000000000;
            if(wide_arg && rate_arg)
                delay_rate_q48_vec[i*64+:64]=$signed(i-3)*64'sh0000000100000000;
            if(endpoint_arg) begin
                delay_rate_q48_vec[i*64+:64]=0;
                case(i)
                    0:delay_q48_vec[i*64+:64]=-64'sh0fff000000000000;
                    1:delay_q48_vec[i*64+:64]=-64'sh0ffec00000000000;
                    2:delay_q48_vec[i*64+:64]=-64'sh0004400000000000;
                    3:delay_q48_vec[i*64+:64]=-64'sh0000400000000000;
                    4:delay_q48_vec[i*64+:64]=64'sh0000400000000000;
                    5:delay_q48_vec[i*64+:64]=64'sh0003c00000000000;
                    6:delay_q48_vec[i*64+:64]=64'sh0ffec00000000000;
                    7:delay_q48_vec[i*64+:64]=64'sh0fff000000000000;
                endcase
            end
            if(zero_arg) begin
                delay_q48_vec[i*64+:64]=0;delay_rate_q48_vec[i*64+:64]=0;
                phase_u64_vec[i*64+:64]=0;phase_rate_i64_vec[i*64+:64]=0;
            end
        end
        repeat(3) @(negedge clk);
        rst_n=1;
        @(negedge clk);enable=1;model_load=1;reference_sample0=raw_sample0;
        for(n=0;n<cycles;n=n+1) begin
            @(posedge clk);#1;
            if(fault) $fatal(1,"unexpected source fault at tick %d",raw_sample0);
            if(m_valid) $fdisplay(fd,"%0d %0d %0256h",m_sample0,m_source_epoch,m_data);
            @(negedge clk);raw_sample0=raw_sample0+4;model_load=0;
            if(n==31) begin
                model_load=1;reference_sample0=raw_sample0;
                for(i=0;i<8;i=i+1) begin
                    delay_q48_vec[i*64+:64]=$signed(delay_q48_vec[i*64+:64])+$signed(delay_rate_q48_vec[i*64+:64])*raw_sample0;
                    phase_u64_vec[i*64+:64]=phase_u64_vec[i*64+:64]+phase_rate_i64_vec[i*64+:64]*raw_sample0;
                end
            end
        end
        if(saturation_count_vec!=0) $fatal(1,"unexpected saturation");
        valid_until_sample0=raw_sample0+8;reference_sample0=raw_sample0;model_load=1;
        repeat(20) begin @(posedge clk);#1;@(negedge clk);raw_sample0=raw_sample0+4;model_load=0;end
        if(!m_expired || m_valid) $fatal(1,"expired model remained valid");
        $fclose(fd);
        $display("PASS source waveform/expiry mode=%0d wide=%0d",iq_mode,mode_wideband);
        $finish;
    end
endmodule
