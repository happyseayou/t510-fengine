`timescale 1ns/1ps
module tb_fengine_correction;
    reg clk=0; always #5 clk=~clk;
    reg rst_n=0, clear=0, request=0;
    reg [255:0] cfg_delay=0;
    reg [63:0] cfg_id=0;
    reg [1:0] rate=2;
    wire [1023:0] m_data;
    wire [63:0] m_sample0;
    wire [255:0] m_extra;
    reg [1023:0] s_data=0;
    reg [63:0] base_sample0=64'h00000003fffff000;
    reg [63:0] s_sample0=64'h00000003fffff000;
    reg s_valid=0, m_ready=1;
    wire s_ready, m_valid;
    integer input_index=0, checked=0, cycle=0, expect_index, expect_delay;
    integer code_check,rounded_check,coarse_checks=0;
    reg [31:0] expected_word;
    reg [31:0] rng=32'h84561234;
    function automatic [31:0] word_for(input integer n, input integer adc);
        reg [31:0] x;
        begin
            x=n+adc*32'h9e3779b9;
            x=x^(x<<13);x=x^(x>>17);x=x^(x<<5);
            word_for=(adc==0) ? ((n%4096==17)?32'h7fff8001:0) : x;
        end
    endfunction
    function automatic [1023:0] beat_for(input integer n);
        reg [1023:0] v;
        begin
            for (integer j=0;j<4;j=j+1) for (integer a=0;a<8;a=a+1)
                v[j*256+a*32+:32]=word_for(n+j,a);
            beat_for=v;
        end
    endfunction
    function automatic integer delay_for(input integer id, input integer adc);
        case (id)
            1: delay_for=adc-3;
            2: delay_for=(adc & 1) ? 4095 : -4095;
            default: delay_for=0;
        endcase
    endfunction
    feng_coarse_delay dut (
        .clk(clk),.rst_n(rst_n),.clear(clear),.request(request),.cfg_delay(cfg_delay),
        .cfg_id(cfg_id),.cfg_tag(64'd123),.cfg_crc(32'h98765432),.sample_rate_mode(rate),
        .s_data(s_data),.s_sample0(s_sample0),.s_valid(s_valid),.s_ready(s_ready),
        .m_data(m_data),.m_sample0(m_sample0),.m_extra(m_extra),.m_valid(m_valid),.m_ready(m_ready)
    );
    always @(posedge clk) if (rst_n && !clear) begin
        cycle<=cycle+1;
        if(input_index>20016 && input_index<21984 && !s_ready)$fatal(1,"coarse pipeline lost beat-per-clock throughput");
        if (s_valid && s_ready) begin
            input_index<=input_index+4;
            s_data<=beat_for(input_index+4);
            s_sample0<=base_sample0+(input_index+4)*((rate == 1) ? 2 : 1);
        end
        if (m_valid && m_ready) begin
            expect_index=(m_sample0-base_sample0)/((rate == 1) ? 2 : 1);
            for (integer j=0;j<4;j=j+1) for (integer a=0;a<8;a=a+1) begin
                expect_delay=delay_for(m_extra[63:0],a);
                expected_word=word_for(expect_index+j-expect_delay,a);
                if (m_data[j*256+a*32+:32] !== expected_word)
                    $fatal(1,"delay mismatch fs=%0d index=%0d lane=%0d model=%0d got=%h expected=%h",rate,expect_index+j,a,m_extra[63:0],m_data[j*256+a*32+:32],expected_word);
            end
            if (m_extra[255:224] !== 32'd1) $fatal(1,"unexpected coarse invalid flag");
            checked<=checked+1;
        end
    end
    reg ready_before;
    reg previous_stall=0;
    reg [1343:0] previous_output;
    always @(posedge clk) if (rst_n && !clear) begin
        if(previous_stall && {m_extra,m_sample0,m_data} !== previous_output)
            $fatal(1,"output changed while stalled");
        previous_stall<=m_valid && !m_ready;
        previous_output<={m_extra,m_sample0,m_data};
    end else previous_stall<=0;
    always @(negedge clk) if (rst_n) begin
        ready_before=s_ready;
        rng={rng[30:0],rng[31]^rng[21]^rng[1]^rng[0]};
        m_ready=(input_index>=20000 && input_index<=22000) || (rng[2:0] != 0);
        #1;if(s_ready !== ready_before)$fatal(1,"downstream READY leaked through the coarse pipeline");
    end
    initial begin
        for(integer whole=-4095;whole<=4095;whole=whole+1) begin
            for(integer fraction=0;fraction<6;fraction=fraction+1) begin
                case(fraction)
                    0:code_check=whole*65536;
                    1:code_check=whole*65536+1;
                    2:code_check=whole*65536+32767;
                    3:code_check=whole*65536+32768;
                    4:code_check=whole*65536+32769;
                    5:code_check=whole*65536+65535;
                endcase
                if(code_check>=-268369920 && code_check<=268369920)begin
                    rounded_check=((code_check<0?-code_check:code_check)+32768)/65536;
                    if(code_check<0)rounded_check=-rounded_check;
                    if(dut.integer_delay(code_check) !== $signed(14'(rounded_check)))$fatal(1,"coarse rounding contract");
                    coarse_checks=coarse_checks+1;
                end
            end
        end
        $display("PASS coarse rounding grid %0d fixed-point codes",coarse_checks);
        repeat(5) @(negedge clk); rst_n=1; s_valid=1; s_data=beat_for(0); s_sample0=base_sample0;
        wait(input_index>9000); @(negedge clk);
        for (integer a=0;a<8;a=a+1) cfg_delay[a*32+:32]=delay_for(1,a)*65536;
        cfg_id=1; request=1;
        wait(input_index>14000); @(negedge clk);
        for (integer a=0;a<8;a=a+1) cfg_delay[a*32+:32]=delay_for(2,a)*65536;
        cfg_id=2; request=0;
        wait(input_index>34000);
        if (checked<5000) $fatal(1,"insufficient checked words");
        $display("PASS coarse sequence: checked=%0d beats, eight ADCs, wrap, extrema, live apply, backpressure",checked);
        // Flush stream history while preserving the already committed model.
        @(negedge clk); clear=1; s_valid=0;
        @(negedge clk); clear=0; input_index=0; checked=0;
        // Reconfigure unity before the new 160 MS/s stream starts.
        cfg_delay=0; cfg_id=3; request=1;
        // Model 3 is unity, as represented by delay_for's default branch.
        rate=1; base_sample0=64'h00000005ffffe000; s_data=beat_for(0); s_sample0=base_sample0; s_valid=1;
        wait(input_index>24000);
        if (checked<4000) $fatal(1,"insufficient 160 MS/s words");
        $display("PASS coarse 160 MS/s timestamps and restart");
        $finish;
    end
    initial begin #2000000; $fatal(1,"correction bench timeout"); end
endmodule

module tb_fengine_rotate;
    reg clk=0; always #5 clk=~clk;
    reg rst_n=0, write=0;
    reg [15:0] index=0;
    reg [17:0] coefficient=0;
    reg [255:0] data=0;
    reg valid=0;
    wire [255:0] result;
    wire result_valid;
    wire [255:0] clips;
    integer checked=0;
    wire [319:0] side={32'd1,32'd0,64'd0,64'd0,64'd1,64'd0};
    feng_spectral_rotate dut(
        .cfg_clk(clk),.coeff_write(write),.coeff_bank(1'b1),.coeff_index(index),.coeff_data(coefficient),
        .clk(clk),.rst_n(rst_n),.clear(1'b0),.request(1'b1),.cfg_id(64'd1),
        .clip_counts(clips),.s_data(data),.s_bin(12'd256),.s_side(side),.s_valid(valid),.s_last(1'b0),
        .m_data(result),.m_valid(result_valid)
    );
    always @(posedge clk) if (result_valid) begin
        for (integer a=0;a<8;a=a+1)
            if (result[a*32+:32] !== {16'd123,16'd321}) $fatal(1,"rotator quadrant mismatch: %h",result[a*32+:32]);
        checked<=checked+1;
    end
    initial begin
        repeat(4) @(negedge clk); rst_n=1;
        for (integer a=0;a<8;a=a+1) begin
            index=a*8192+512; coefficient=0; write=1;
            @(negedge clk); index=a*8192+513; coefficient=65536;
            @(negedge clk);
        end
        write=0;
        for (integer a=0;a<8;a=a+1) data[a*32+:32]={-16'sd321,16'd123};
        valid=1; repeat(20) @(negedge clk); valid=0;
        repeat(8) @(negedge clk);
        if (checked!=20 || clips!=0) $fatal(1,"rotator valid/count error");
        $display("PASS eight-lane exact +90 degree rotator"); $finish;
    end
    initial begin #100000; $fatal(1,"rotation bench timeout"); end
endmodule

module tb_fengine_correction_registers;
    reg clk=0; always #5 clk=~clk;
    reg rst_n=0, wr=0, ack=0;
    reg [7:0] wa=0, ra=0;
    reg [31:0] wd=0;
    reg [3:0] strb=15;
    wire [31:0] rd;
    wire req, cw, bank, sr, sa;
    wire [255:0] delays, held;
    wire [63:0] id, tag;
    wire [31:0] crc;
    wire [15:0] ci; wire [17:0] cd;
    feng_correction_registers dut(.clk(clk),.rst_n(rst_n),.wr_en(wr),.wr_addr(wa),.wr_data(wd),.wr_strb(strb),
        .rd_addr(ra),.rd_data(rd),.request(req),.delay_bank(delays),.model_id(id),.model_tag(tag),.config_crc(crc),
        .coeff_write(cw),.coeff_bank(bank),.coeff_index(ci),.coeff_data(cd),.ack(ack),.effective_sample0(64'd8192),
        .clip_counts(held),.snapshot_request(sr),.snapshot_ack(sa));
    feng_correction_snapshot snap(.clk(clk),.rst_n(rst_n),.request(sr),.ack(sa),.live_counts({8{32'd123}}),.held_counts(held));
    task automatic put(input [7:0] a,input [31:0] d);
        @(negedge clk);wa=a;wd=d;wr=1;
        @(negedge clk);wr=0;
    endtask
    task automatic check(input [7:0] a,input [31:0] d);
        ra=a;#1;if(rd !== d)$fatal(1,"CSR %h got=%h expected=%h",a,rd,d);
    endtask
    initial begin
        repeat(4)@(negedge clk);rst_n=1;
        put(4,1);put(12,65536);put(4,2); // Partial load cannot commit.
        check(8'h28,0);check(8'h38,1);
        put(4,1);
        for(integer k=0;k<65536;k=k+1) put(12,(k&1)?0:65536);
        check(8'h10,65536);check(8'h14,32'h12722c95);
        put(8'h18,32'h12722c94);put(4,2); // Incorrect CRC.
        check(8'h28,0);check(8'h38,2);
        put(8'h18,32'h12722c95);put(8'hec,1);put(4,2); // Stale expected identity.
        check(8'h28,0);check(8'h38,3);
        put(8'hec,0);put(8'h40,32'h10000000);put(4,2); // Beyond range.
        check(8'h28,0);check(8'h38,4);
        put(8'h40,-32'sd268369920);put(8'h44,32'd268369920);
        put(8'h1c,32'h87654321);put(8'h20,123);put(4,2);
        check(8'h28,1);check(8'he0,32'h87654321);check(8'he4,123);
        if(!req || delays[31:0] !== -32'sd268369920 || delays[63:32] !== 32'd268369920)$fatal(1,"atomic commit");
        put(4,2);check(8'h28,1);check(8'h38,5); // Duplicate while waiting for ACK.
        @(negedge clk);ack=req;repeat(4)@(negedge clk);
        check(8'h00,8);check(8'h30,8192);
        put(8'hf8,1);repeat(10)@(negedge clk);check(8'hc0,123);check(8'h00,8);
        put(4,1);if(bank !== 0)$fatal(1,"inactive bank selection");put(4,4);check(8'h10,0);
        $display("PASS correction CSR CRC, partial/stale/range/busy rejection, atomic ACK and snapshot");$finish;
    end
    initial begin #2000000;$fatal(1,"CSR bench timeout");end
endmodule

module tb_fengine_rotate_vectors;
    reg clk=0;always #5 clk=~clk;
    reg rst_n=0,write=0,valid=0,last=0,clear=0;
    reg [15:0] index=0;reg [17:0] coeff=0;
    reg [255:0] data=0;
    reg [319:0] side=0;reg [11:0] bin_idx=0;
    wire [255:0] result,clips;wire [319:0] result_side;
    wire [11:0] result_bin;wire result_valid,result_last;
    integer expected_clips=0;
    reg stream_monitor=0;
    integer queued=0,received=0;
    reg [255:0] expected_data[0:1023];
    reg [319:0] expected_sides[0:1023];
    reg [11:0] expected_bins[0:1023];
    reg expected_last[0:1023];
    integer stream_clips[0:7];
    feng_spectral_rotate dut(.cfg_clk(clk),.coeff_write(write),.coeff_bank(1'b1),.coeff_index(index),.coeff_data(coeff),
        .clk(clk),.rst_n(rst_n),.clear(clear),.request(1'b0),.cfg_id(64'd1),.clip_counts(clips),
        .s_data(data),.s_bin(bin_idx),.s_side(side),.s_valid(valid),.s_last(last),
        .m_data(result),.m_bin(result_bin),.m_side(result_side),.m_valid(result_valid),.m_last(result_last));
    task automatic vector(input integer i,q,r,c,model,b);
        longint signed vi,vq,ri,rq;
        reg [31:0] expected;
        reg [319:0] expected_side;
        integer clipped;
        begin
            for(integer a=0;a<8;a=a+1)begin
                @(negedge clk);write=1;index=a*8192+b*2;coeff=r;
                @(negedge clk);index=a*8192+b*2+1;coeff=c;
            end
            @(negedge clk);write=0;bin_idx=b;last=1;
            side={32'd1,32'h12345678,64'd4096,64'd22,32'd0,model[31:0],64'd8192};
            data={8{q[15:0],i[15:0]}};valid=1;
            vi=i;vq=q;
            if(model==0)begin ri=vi*65536;rq=vq*65536;end
            else begin ri=vi*r-vq*c;rq=vi*c+vq*r;end
            ri=(ri<0)?-((-ri+32768)/65536):(ri+32768)/65536;
            rq=(rq<0)?-((-rq+32768)/65536):(rq+32768)/65536;
            clipped=(ri>32767 || ri< -32768)+(rq>32767 || rq< -32768);
            expected_clips=expected_clips+clipped;
            if(ri>32767)ri=32767;if(ri< -32768)ri=-32768;
            if(rq>32767)rq=32767;if(rq< -32768)rq=-32768;
            expected={rq[15:0],ri[15:0]};expected_side=side;
            if(clipped!=0)expected_side[319:288]=9;
            @(negedge clk);valid=0;last=0;
            wait(result_valid);#1;
            for(integer a=0;a<8;a=a+1)if(result[a*32+:32] !== expected)$fatal(1,"fixed rotate got=%h expected=%h",result[a*32+:32],expected);
            if(result_bin!==b[11:0] || result_side!==expected_side || !result_last)$fatal(1,"rotation metadata misalignment");
            repeat(6)@(negedge clk);
            for(integer a=0;a<8;a=a+1)if(clips[a*32+:32]!==expected_clips)$fatal(1,"rotation saturation count");
        end
    endtask
    function automatic integer stream_re(input integer k);
        case(k)
            0:stream_re=65536; 1:stream_re=32768; 2:stream_re=65535; 3:stream_re=-65536;
            4:stream_re=46341; 5:stream_re=-46341; 6:stream_re=131071; default:stream_re=-131072;
        endcase
    endfunction
    function automatic integer stream_im(input integer k);
        case(k)
            0:stream_im=0; 1:stream_im=65536; 2:stream_im=-65536; 3:stream_im=32768;
            4:stream_im=0; 5:stream_im=46341; 6:stream_im=0; default:stream_im=-131072;
        endcase
    endfunction
    // Independent signed magnitude reference: intentionally differs from the
    // RTL floor/guard/sticky implementation.
    function automatic longint signed reference_round(input longint signed v);
        reference_round=(v<0) ? -((-v+32768)/65536) : (v+32768)/65536;
    endfunction
    always @(posedge clk) begin
        #1;
        if(stream_monitor && result_valid)begin
            if(received>=queued)$fatal(1,"rotator produced an unqueued beat");
            if(result!==expected_data[received] || result_side!==expected_sides[received] ||
               result_bin!==expected_bins[received] || result_last!==expected_last[received])
                $fatal(1,"continuous rotation data/model/bin/last mismatch at %0d",received);
            received=received+1;
        end
    end
    task automatic continuous_vectors;
        integer b,r,c,model,vi,vq,clipped_cell,any_clip;
        longint signed ri,rq;
        begin
            for(integer k=0;k<8;k=k+1)for(integer a=0;a<8;a=a+1)begin
                b=k*512+17;
                @(negedge clk);write=1;index=a*8192+b*2;coeff=stream_re(k);
                @(negedge clk);index=a*8192+b*2+1;coeff=stream_im(k);
            end
            @(negedge clk);write=0;stream_monitor=1;
            for(integer a=0;a<8;a=a+1)stream_clips[a]=expected_clips;
            for(integer k=0;k<640;k=k+1)begin
                @(negedge clk);valid=(k<128 || k%5!=0);last=(k%17==0);
                model=(k%7==0)?0:1; b=(k%8)*512+17;
                bin_idx=b;side={32'd1,32'h12345678,32'd0,k[31:0],64'd22,32'd0,model[31:0],64'd8192};
                for(integer a=0;a<8;a=a+1)begin
                    data[a*32+:16]=(k*173+a*977+32768);
                    data[a*32+16+:16]=(k*7919-a*59);
                    vi=$signed(data[a*32+:16]);vq=$signed(data[a*32+16+:16]);
                    r=model==0?65536:stream_re(k%8);c=model==0?0:stream_im(k%8);
                    ri=vi;ri=ri*r;rq=vq;ri=ri-rq*c;
                    rq=vi;rq=rq*c;rq=rq+longint'(vq)*r;
                    ri=reference_round(ri);rq=reference_round(rq);
                    clipped_cell=(ri>32767 || ri< -32768)+(rq>32767 || rq< -32768);
                    if(valid)stream_clips[a]=stream_clips[a]+clipped_cell;
                    if(ri>32767)ri=32767;if(ri< -32768)ri=-32768;
                    if(rq>32767)rq=32767;if(rq< -32768)rq=-32768;
                    expected_data[queued][a*32+:32]={rq[15:0],ri[15:0]};
                    if(a==0)any_clip=0;
                    any_clip=any_clip|clipped_cell;
                end
                expected_bins[queued]=bin_idx;expected_last[queued]=last;expected_sides[queued]=side;
                if(any_clip!=0)expected_sides[queued][319:288]=9;
                if(valid)queued=queued+1;
            end
            @(negedge clk);valid=0;last=0;
            repeat(16)@(negedge clk);
            if(received!=queued)$fatal(1,"continuous rotation lost a beat: %0d/%0d",received,queued);
            for(integer a=0;a<8;a=a+1)if(clips[a*32+:32]!==stream_clips[a])$fatal(1,"continuous clip count lane=%0d",a);
            stream_monitor=0;
            // Saturating counters must count two clipped components without
            // wrapping, including when already at the maximum.
            force dut.clip_counts={8{32'hfffffffe}};
            @(negedge clk);release dut.clip_counts;
            bin_idx=3089;side={32'd1,32'd0,64'd0,64'd0,64'd1,64'd0};
            data={8{16'h8000,16'h8000}};valid=1;
            repeat(3)@(negedge clk);valid=0;
            repeat(16)@(negedge clk);
            if(clips!=={8{32'hffffffff}})$fatal(1,"saturating counter wrapped");
            // Flush a populated pipeline: no old model may leak after clear.
            valid=1;repeat(3)@(negedge clk);clear=1;valid=0;
            @(negedge clk);clear=0;
            repeat(16)begin @(negedge clk);if(result_valid || clips!=0)$fatal(1,"rotation clear did not flush");end
            $display("PASS %0d continuous/bubbled eight-lane rotation beats, metadata, counters, clear",received);
        end
    endtask
    initial begin
        repeat(4)@(negedge clk);rst_n=1;
        vector(-32768,32767,0,0,0,0); // Uninitialized model-zero bank is exact unity.
        vector(123,-321,0,65536,1,256);
        vector(123,-321,0,-65536,1,3840);
        vector(1,-1,32768,0,1,2048); // Half LSB rounds away from zero.
        vector(-32768,-32768,46341,46341,1,256); // Saturation with full precision sum.
        vector(32767,-32768,65536,0,1,3840);
        vector(-1357,2468,64277,-12785,1,256); // Positive-frequency fractional-delay coefficient.
        vector(-1357,2468,64277,12785,1,3840); // Negative-frequency sign reversal.
        vector(32767,32767,46341,-46341,1,2048);
        for(integer k=-5;k<=5;k=k+1)vector(k,-k,32768,0,1,1024);
        continuous_vectors;
        $display("PASS fixed rotation unity, quadrants, signed bins, rounding, saturation, sideband");$finish;
    end
    initial begin #100000;$fatal(1,"rotation vectors timeout");end
endmodule

module tb_fengine_correction_startup;
    reg clk=0;always #5 clk=~clk;
    reg rst_n=0,clear=0,request=1;
    reg [1:0] rate=2;
    reg [255:0] delays=0;
    reg [1023:0] input_data=0;
    reg [63:0] base=64'h00000007fffff800,input_time=64'h00000007fffff800;
    reg input_valid=0,ready=1;
    wire input_ready,valid;
    wire [1023:0] data;
    wire [63:0] sample0;
    wire [255:0] extra;
    integer n=0,checked=0,cycle=0,index,source_index;
    reg [31:0] random_state=32'habcd9876;
    reg invalid_history;
    function automatic integer coarse_for(input integer a);
        case(a)
            0,6:coarse_for=4095;
            1,7:coarse_for=-4095;
            2:coarse_for=1;
            3:coarse_for=-1;
            4:coarse_for=2;
            default:coarse_for=-2;
        endcase
    endfunction
    function automatic [31:0] word_for(input integer i,a);
        reg [31:0] x;
        begin x=i+a*32'h7f4a7c15;x=x^(x<<13);x=x^(x>>17);word_for=x^(x<<5);end
    endfunction
    function automatic [1023:0] beat_for(input integer i);
        reg [1023:0] x;
        begin
            for(integer j=0;j<4;j=j+1)for(integer a=0;a<8;a=a+1)x[j*256+a*32+:32]=word_for(i+j,a);
            beat_for=x;
        end
    endfunction
    feng_coarse_delay dut(.clk(clk),.rst_n(rst_n),.clear(clear),.request(request),.cfg_delay(delays),
        .cfg_id(64'd1),.cfg_tag(64'hfedcba9876543210),.cfg_crc(32'habcd1234),.sample_rate_mode(rate),
        .s_data(input_data),.s_sample0(input_time),.s_valid(input_valid),.s_ready(input_ready),
        .m_data(data),.m_sample0(sample0),.m_extra(extra),.m_valid(valid),.m_ready(ready));
    always @(posedge clk)if(rst_n && !clear)begin
        cycle<=cycle+1;
        if(input_valid && input_ready)begin
            n<=n+4;input_data<=beat_for(n+4);input_time<=base+(n+4)*(rate==1?2:1);
        end
        if(valid && ready)begin
            index=(sample0-base)/(rate==1?2:1);
            invalid_history=0;
            for(integer j=0;j<4;j=j+1)for(integer a=0;a<8;a=a+1)begin
                source_index=index+j-coarse_for(a);
                if(source_index<0)invalid_history=1;
                if(data[j*256+a*32+:32] !== (source_index<0?32'd0:word_for(source_index,a)))
                    $fatal(1,"startup/tie/ring history mismatch input=%0d sample=%0d",a,index+j);
            end
            if(extra[255:224] !== (invalid_history?32'd4:32'd1))$fatal(1,"startup flags");
            if(extra[63:0]!==1 || extra[127:64]!==64'hfedcba9876543210 || extra[223:192]!==32'habcd1234)
                $fatal(1,"startup correction identity");
            if(extra[191:128] !== base+4096*(rate==1?2:1))$fatal(1,"first complete model time");
            if(index!=checked*4)$fatal(1,"startup sample0 continuity");
            checked<=checked+1;
        end
    end
    always @(negedge clk)if(rst_n && !clear)begin
        random_state={random_state[30:0],random_state[31]^random_state[21]^random_state[1]^random_state[0]};
        ready=cycle%400<320 && random_state[0];
        input_valid=random_state[3:2]!=0;
    end
    initial begin
        delays[0*32+:32]=4095*65536;delays[1*32+:32]=-4095*65536;
        delays[2*32+:32]=32768;delays[3*32+:32]=-32768;
        delays[4*32+:32]=98304;delays[5*32+:32]=-98304;
        delays[6*32+:32]=4094*65536+32768;delays[7*32+:32]=-4094*65536-32768;
        repeat(5)@(negedge clk);rst_n=1;input_valid=1;input_data=beat_for(0);
        wait(n>15000);@(negedge clk);clear=1;input_valid=0;
        @(negedge clk);#1;if(valid)$fatal(1,"clear leaked old output");
        clear=0;n=0;checked=0;rate=1;base=64'h00000009fffff000;
        input_time=base;input_data=beat_for(0);input_valid=1;
        // Keep request and committed model unchanged across STOP/START.
        wait(n>15000);
        if(checked<2000)$fatal(1,"startup insufficient samples");
        $display("PASS startup history, signed ties/extrema, 64-bit time carry, stopped-model retention, input bubbles and long stalls");$finish;
    end
    initial begin #3000000;$fatal(1,"startup timeout");end
endmodule
