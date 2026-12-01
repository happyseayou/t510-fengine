`include "tb_common.svh"
module tb_independent_metadata;
    logic ctrl_clk=0,adc_clk=0,source_clk=0,run_source=1,rst_n=0;
    always #3 ctrl_clk=~ctrl_clk;
    always #5 adc_clk=~adc_clk;
    always #7 if(run_source)source_clk=~source_clk;
    localparam [63:0] BASE=64'h8000000000000190;
    localparam [63:0] TICKS=640000000;
    logic source_reset=0,descriptor_begin=0,descriptor_staged=0;
    logic [4:0] descriptor_slot=0;logic [319:0] descriptor_identity=0;
    logic [63:0] query_sample0=BASE+256,expected_epoch=19,expected_mapping=7;
    wire [319:0] identity;wire found;
    independent_source_calendar calendar(.ctrl_clk(ctrl_clk),.ctrl_rst_n(rst_n),.source_reset(source_reset),
        .descriptor_begin(descriptor_begin),.descriptor_staged(descriptor_staged),.descriptor_slot(descriptor_slot),.descriptor_identity(descriptor_identity),
        .adc_clk(adc_clk),.adc_rst_n(rst_n),.query_sample0(query_sample0),.expected_epoch(expected_epoch),.expected_mapping(expected_mapping),
        .identity(identity),.found(found));
    logic [255:0] source_status=0;wire [255:0] status;wire fresh,fault;
    independent_status_cdc #(.MAX_AGE(32)) snapshot(.source_clk(source_clk),.source_rst_n(rst_n),.source_status(source_status),
        .adc_clk(adc_clk),.adc_rst_n(rst_n),.status(status),.fresh(fresh),.fault(fault));
    logic [1855:0] s_extra=0;wire [1855:0] m_extra;
    independent_metadata metadata(.s_extra(s_extra),.source_found(found),.source_identity(identity),.source_status(status),
        .source_status_fresh(fresh),.m_extra(m_extra));
    task entry(input integer n);
        begin
            @(negedge ctrl_clk);descriptor_slot=n%32;descriptor_begin=1;
            @(negedge ctrl_clk);descriptor_begin=0;
            // BEGIN invalidates the old slot before its atomic replacement.
            repeat(8)@(negedge ctrl_clk);
            descriptor_identity={64'd7,64'd19,BASE+(n+1)*TICKS,BASE+n*TICKS,64'(n+1)};descriptor_staged=1;
            @(negedge ctrl_clk);descriptor_staged=0;
        end
    endtask
    task settle;begin repeat(100)@(negedge adc_clk);end endtask
    initial begin
        repeat(6)@(negedge ctrl_clk);rst_n=1;
        s_extra[255:224]=1;s_extra[447:384]=19;s_extra[1344+:64]=64'h8000000000000011;
        s_extra[1408+:64]=7;s_extra[1472+:64]=BASE;s_extra[1824+:32]=32'h102;
        source_status={64'd1,64'd7,64'd19,64'd1};
        entry(0);entry(1);settle();
        `TB_CHECK(found && fresh,"history acquired with acknowledged applied source")
        `TB_CHECK_EQ(m_extra[511:448],1,"source ID follows sample time")
        `TB_CHECK_EQ(m_extra[1664+:64],BASE,"source reference is retained above 2^63")
        `TB_CHECK_EQ(m_extra[1792+:32],1,"actually applied source is valid")
        @(negedge adc_clk);query_sample0=BASE+TICKS;#1;
        `TB_CHECK(found,"next source interval is prefetched")
        `TB_CHECK_EQ(m_extra[511:448],2,"boundary selects the next interval without reacquiring history")
        `TB_CHECK_EQ(m_extra[255:224],64,"publication cannot impersonate DAC application")
        source_status[63:0]=2;settle();
        `TB_CHECK_EQ(m_extra[255:224],1,"source becomes valid after actual execution acknowledgement")
        // Overwrite an old ring slot and seek after a long receiver stop.
        for(integer n=2;n<35;n=n+1)entry(n);
        source_status[63:0]=35;query_sample0=BASE+34*TICKS+12;settle();
        `TB_CHECK_EQ(m_extra[511:448],35,"receiver can reacquire source after calendar wrap")
        `TB_CHECK_EQ(m_extra[255:224],1,"calendar wrap preserves qualified identity")
        expected_epoch=20;s_extra[447:384]=20;settle();
        `TB_CHECK_EQ(m_extra[255:224],64,"wrong source binding is invalid")
        expected_epoch=19;s_extra[447:384]=19;settle();
        @(negedge source_clk);run_source=0;repeat(48)@(negedge adc_clk);
        `TB_CHECK(fault && !fresh,"stalled DAC clock revokes source freshness")
        `TB_CHECK_EQ(m_extra[255:224],64,"stale execution cannot produce valid metadata")
        run_source=1;settle();`TB_CHECK(fault && !fresh,"clock recovery alone cannot clear a phase/time discontinuity")
        s_extra[1824+:32]=2;s_extra[255:224]=1;#1;
        `TB_CHECK_EQ(m_extra[255:224],1,"external reception is independent of source failure")
        `TB_CHECK_EQ(m_extra[511:384],0,"external header has no source identity")
        `TB_CHECK_EQ(m_extra[1664+:128],0,"external header has no source interval")
        `TB_CHECK_EQ(m_extra[1792+:32],0,"external header has no source validity claim")
        source_status[127:64]=20;settle();`TB_CHECK(!fault && fresh,"new source epoch explicitly recovers execution freshness")
        `TB_PASS("tb_independent_metadata")
    end
    initial begin #100000;$fatal(1,"source provenance timeout");end
endmodule
