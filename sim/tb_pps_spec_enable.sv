`timescale 1ps/1ps
// Focused board-level control path test. External IP and the scheduler are
// isolated here. tb_station_sync_scheduler checks the actual epoch handshake.
module tb_pps_spec_enable;
    reg adc=0,cmac=0,rst_n=0,pps=0,run=0;
    always #6250 adc=~adc;
    always begin #1551 cmac=1; #1552 cmac=0; end
    t510_fengine_board_top dut(.pps_in(pps));
    wire fft_up=dut.u_core.u_pfb_channelizer.u_feng_channelizer_4096.xfft_aresetn;
    reg watch=0;
    always @(negedge fft_up) if(watch) $fatal(1,"XFFT reset during scheduled stream");
    always @(posedge adc) begin
        #1;
        if(dut.pps_recent !== (dut.pps_seen_latched && dut.pps_age_cycles<100000000))
            $fatal(1,"registered PPS decision differs from stable age comparison");
    end
    task automatic edge_pps;
        @(negedge adc);pps=1;
        @(negedge adc);pps=0;
        repeat(2) @(negedge adc);
        if(!dut.pps_recent || dut.pps_age_cycles!==0) $fatal(1,"PPS did not refresh");
    endtask
    task automatic check_run(input bit value);
        @(negedge adc);run=value;
        #1;if(dut.u_core.spec_enable!==value) $fatal(1,"ADC release moved");
        @(posedge adc);#1;
        if(dut.u_core.spec_enable_adc_reg!==value) $fatal(1,"wrong source register delay");
        repeat(2) @(posedge cmac);#1;
        if(fft_up!==value) $fatal(1,"wrong XFFT enable after synchronization");
    endtask
    // Reproduce the old routed comparator pulse at the source register D.
    // Sample every possible first-stage phase on a 1 ps grid. A captured
    // zero would propagate to the second stage on the following CMAC edge.
    task automatic sweep(input integer start_ps,width_ps);
        integer old_low,new_low;
        old_low=0;new_low=0;
        @(posedge adc);
        #(start_ps);
        force dut.u_core.spec_enable=1'b0;
        for(integer i=0;i<3103;i=i+1) begin
            if(i==width_ps) release dut.u_core.spec_enable;
            if(dut.u_core.spec_enable===0)old_low++;
            if(dut.u_core.spec_enable_adc_reg!==1)new_low++;
            #1;
        end
        if(old_low!=width_ps || new_low!=0) $fatal(1,"phase sweep mismatch");
        $display("phase sweep: %0d ps, raw low %0d/3103, registered low %0d/3103",width_ps,old_low,new_low);
        repeat(3) @(posedge cmac);
    endtask
    initial begin
        force dut.adc_m_axis_clk=adc;
        force dut.data_rst_n=rst_n;
        force dut.cmac_tx_clk=cmac;
        force dut.cmac_tx_rst_n=rst_n;
        force dut.u_core.cmac_local_rst_n=0;
        force dut.all_adc_valid=1;
        force dut.u_core.mode=0;
        force dut.u_core.scheduled_sync_selected=1;
        force dut.u_core.scheduled_sync_release_stream_now=0;
        force dut.u_core.scheduled_sync_streaming=run;
        force dut.u_core.pfb_enable_sync=3;
        force dut.u_core.packet_stream_reset_pulse_cmac=0;
        force dut.u_core.tx_clear_pulse_cmac=0;
        repeat(4) @(negedge adc);rst_n=1;force dut.u_core.cmac_local_rst_n=21'h1fffff;
        repeat(6) @(negedge adc);
        if(dut.pps_recent!==0 || fft_up!==0)$fatal(1,"enabled before first PPS");
        edge_pps();check_run(1);watch=1;
        @(negedge adc);
        force dut.pps_age_cycles=28'd67108863;
        #1;release dut.pps_age_cycles;
        @(negedge adc);
        if(dut.pps_age_cycles!==67108864 || dut.pps_recent!==1)$fatal(1,"carry fault");
        sweep(1672,247);sweep(1927,324);sweep(2665,344);sweep(3091,495);
        edge_pps();
        // PPS arrival wins over expiry on the same ADC edge.
        @(negedge adc);pps=1;@(negedge adc);pps=0;@(negedge adc);
        force dut.pps_age_cycles=28'd99999999;
        #1;release dut.pps_age_cycles;
        @(negedge adc);
        if(dut.pps_age_cycles!==0 || dut.pps_recent!==1)$fatal(1,"PPS priority lost");
        watch=0;check_run(0);check_run(1);
        @(negedge adc);
        force dut.pps_age_cycles=28'd99999998;
        #1;release dut.pps_age_cycles;
        @(negedge adc);if(dut.pps_recent!==1)$fatal(1,"early expiry");
        @(negedge adc);
        if(dut.pps_recent!==0 || dut.u_core.spec_enable!==0 || dut.pps_age_cycles!==100000000)
            $fatal(1,"late expiry");
        run=0;
        repeat(3) @(negedge adc);
        if(fft_up!==0 || dut.pps_age_cycles!==100000000)$fatal(1,"timeout did not persist");
        edge_pps();check_run(1);check_run(0);
        $display("PASS PPS carry, refresh, timeout, stop/restart and SPEC enable CDC");
        $finish;
    end
    initial begin #2000000;$fatal(1,"timeout");end
endmodule
