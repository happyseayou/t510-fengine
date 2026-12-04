`timescale 1ns/1ps
module tb_feng_output_reservation;
    reg clk=0,rst_n=0,clear=0,reserve_frame=0,retire_beat=0,sink_read=0;
    always #1.5515 clk=~clk;
    wire capacity;
    wire [12:0] reserved;
    integer queued=0,promised=0,written=0,consumed=0,retired_meta=0,retired_sync=0;
    integer total_written=0,frames=0,max_queued=0,simultaneous=0;
    reg [31:0] rng=32'h81d2e7a5;
    wire [12:0] advertised_words=(written-retired_sync)&8191;
    feng_output_reservation dut(.clk(clk),.rst_n(rst_n),.clear(clear),
        .reserve_frame(reserve_frame),.retire_beat(retire_beat),.fifo_words(advertised_words),
        .reserved_beats(reserved),.capacity_available(capacity));

    // Independent physical queue plus promised future output. The write-side
    // advertised level uses delayed sink retirements, including counter wrap.
    // A frame grant is checked against all actual and future physical words.
    always @(posedge clk)begin
        if(!rst_n || clear)begin
            queued<=0;promised<=0;written<=0;consumed<=0;retired_meta<=0;retired_sync<=0;
        end else begin
            if(reserve_frame)begin
                if(!capacity || queued+promised+1024>4096)
                    $fatal(1,"frame grant exceeds physical space: queued=%0d promised=%0d",queued,promised);
                frames<=frames+1;
            end
            if(retire_beat && promised==0)$fatal(1,"unowned output beat");
            if(sink_read && queued==0)$fatal(1,"physical queue underflow");
            if(queued+int'(retire_beat)-int'(sink_read)>4096)$fatal(1,"physical queue overflow");
            promised<=promised+(reserve_frame ? 1024 : 0)-int'(retire_beat);
            queued<=queued+int'(retire_beat)-int'(sink_read);
            written<=written+int'(retire_beat);consumed<=consumed+int'(sink_read);
            retired_meta<=consumed;retired_sync<=retired_meta;
            total_written<=total_written+int'(retire_beat);
            if(queued>max_queued)max_queued<=queued;
            if(reserve_frame && retire_beat)simultaneous<=simultaneous+1;
        end
    end
    task automatic grant_frame;
        while(!capacity)@(negedge clk);
        reserve_frame=1;@(negedge clk);reserve_frame=0;
    endtask
    initial begin
        repeat(8)@(negedge clk);rst_n=1;
        // Fill three entire frames with a stopped sink, release just enough
        // space for a fourth grant, then stop the sink again immediately.
        // This reaches the real headroom boundary, rather than relying on
        // random traffic to put almost all 4096 words under pressure.
        @(negedge clk);grant_frame();grant_frame();grant_frame();
        while(promised!=0)begin retire_beat=1;@(negedge clk);end
        retire_beat=0;repeat(8)@(negedge clk);
        if(queued!=3072 || capacity)$fatal(1,"three-frame admission boundary was not exercised");
        sink_read=1;while(!capacity)@(negedge clk);sink_read=0;
        grant_frame();
        while(promised!=0)begin retire_beat=1;@(negedge clk);end
        retire_beat=0;repeat(8)@(negedge clk);
        if(queued<4000 || queued>4032 || capacity)$fatal(1,"near-full stopped-sink boundary failed");
        clear=1;@(negedge clk);clear=0;repeat(4)@(negedge clk);
        for(integer n=0;n<100000;n=n+1)begin
            @(negedge clk);
            rng={rng[30:0],rng[31]^rng[21]^rng[1]^rng[0]};
            clear=n==60000;
            reserve_frame=!clear && capacity && rng[0];
            retire_beat=!clear && promised>0 && rng[4:2]!=0;
            sink_read=!clear && queued>0 && n%20000>=6000 && rng[7:5]!=0;
        end
        @(negedge clk);reserve_frame=0;
        while(queued!=0 || promised!=0)begin
            retire_beat=promised>0;sink_read=queued>0;@(negedge clk);
        end
        retire_beat=0;sink_read=0;repeat(12)@(negedge clk);
        if(reserved!=0 || advertised_words!=0 || !capacity)$fatal(1,"empty queue did not recover admission");
        if(total_written<32768 || frames<30 || max_queued<4000 || simultaneous==0)
            $fatal(1,"insufficient wrap/backpressure/reservation coverage");
        $display("PASS output reservation: %0d words, %0d frames; sink stops, wrapped counters, concurrent grant/output, clear and drain; peak queue=%0d",total_written,frames,max_queued);
        $finish;
    end
    initial begin #1000000;$fatal(1,"output reservation timeout");end
endmodule
