`include "tb_common.svh"
module tb_spec_quant;
    logic clk=0,ctrl=0,rst_n=0,wr=0,allowed=0;
    always #5 clk=!clk;
    always #3 ctrl=!ctrl;
    logic [7:0] addr;
    logic [31:0] data;
    wire [31:0] readback;
    wire [33:0] applied;
    wire [1:0] format;
    logic [511:0] counts;
    spec_quant_control regs(ctrl,rst_n,clk,rst_n,wr,allowed,!allowed,addr,addr,
                            4'hf,data,readback,{224'd0,counts},applied,format);
    task automatic write(input [7:0] a,input [31:0] d);
        @(negedge ctrl);addr=a;data=d;wr=1;
        @(negedge ctrl);wr=0;
    endtask
    logic [15:0] x;
    wire [7:0] y[0:31];
    wire [31:0] clip;
    for(genvar i=0;i<32;i++) begin
        spec_quant_lane lane(clk,x,i[3:0],i>=16,y[i],clip[i]);
    end
    initial begin
        integer n,k,m,val,r;
        repeat(5) @(negedge ctrl);rst_n=1;
        write(4,1);
        addr=24;#1;
        `TB_CHECK_EQ(readback,1,"running rejects config")
        allowed=1;
        write(4,3);
        write(8,32'hfedcba98);
        write(12,1);
        addr=24;#1;
        `TB_CHECK_EQ(readback,3,"reject unknown mode and shifted IQ16")
        write(4,2);write(12,1);
        repeat(20) @(negedge ctrl);
        `TB_CHECK_EQ(applied,34'h2fedcba98,"ADC atomic commit")
        `TB_CHECK_EQ(format,2,"ctrl acknowledgement")
        counts={8{64'hfedcba9876543210}};
        allowed=0;write(12,2);
        repeat(20) @(negedge ctrl);
        counts=0;
        addr=8'h78;#1;
        `TB_CHECK_EQ(readback,32'h76543210,"snapshot low")
        addr=8'h7c;#1;
        `TB_CHECK_EQ(readback,32'hfedcba98,"snapshot high")
        for(n=-32768;n<32772;n++) begin
            @(negedge clk);x=n;
            val=n-4;
            if(val>=-32768) for(k=0;k<32;k++) begin
                m=1<<(k%16);
                r=((val<0 ? -val : val)+m/2)/m;
                if(val<0) r=-r;
                m=k>=16 ? 8 : 128;
                if(clip[k] !== (r < -m || r >= m)) $fatal(1,"clip %d %d",val,k);
                if(r < -m) r=-m;
                if(r >= m) r=m-1;
                if(y[k] !== r[7:0]) $fatal(1,"round %d %d",val,k);
            end
        end
        `TB_PASS("tb_spec_quant")
    end
endmodule
