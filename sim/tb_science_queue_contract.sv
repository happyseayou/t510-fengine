`timescale 1ns/1ps
module tb_science_queue_contract;
reg clk=0;always #5 clk=~clk;
reg output_clk=0,output_run=1;
always #1.5515 if(output_run)output_clk=~output_clk;
reg [63:0]output_counter=64'h2fffffff0;
always @(posedge output_clk)if(rst_n)output_counter<=output_counter+1;
reg adc_clk=0;always #7 adc_clk=~adc_clk;
reg[63:0]adc_counter=64'hfffffff0;always @(posedge adc_clk) if(rst_n)adc_counter<=adc_counter+4;
reg rst_n=0,wr_en=0;reg[7:0]wr_addr=0,rd_addr=0;reg[31:0]wr_data=0;wire[31:0]rd_data;
wire[5:0]published,consumed;wire arm,cancel,reset_toggle;wire[12:0]read_addr;wire[31:0]read_data;wire[63:0]origin;
reg take=0;wire pending;wire[63:0]tag,id,ref_offset,until_offset,epoch,sourceid;wire[31:0]crc,rate;wire[511:0]delay,delay_rate,phase,phase_rate;
science_model_queue #(.SEPARATE_OUTPUT_CLOCK(1)) queue(.clk(clk),.rst_n(rst_n),.wr_en(wr_en),.wr_addr(wr_addr),.wr_data(wr_data),.wr_strb(4'hf),.rd_addr(rd_addr),.rd_data(rd_data),
 .f_clk(clk),.output_clk(output_clk),.source_clk(clk),.adc_clk(adc_clk),.f_rd_addr(read_addr),.f_rd_data(read_data),.source_rd_addr(13'd0),.source_rd_data(),.f_consumed_gray(consumed),.source_consumed_gray(6'd0),
 .published_gray(published),.arm_toggle(arm),.cancel_toggle(cancel),.reset_toggle(reset_toggle),.f_origin(64'd0),.f_active_id(64'd0),.f_output_id(output_counter),.f_frame_sample0(64'd0),.adc_sample0(adc_counter),.target_origin_sample0(origin),
 .f_active(1'b0),.f_expired(1'b0),.f_time_invalid(1'b0),.source_expired(1'b0),.source_time_invalid(1'b0));
science_model_reader reader(.clk(clk),.rst_n(rst_n),.reset_toggle(reset_toggle),.published_gray(published),.consumed_gray(consumed),.rd_addr(read_addr),.rd_data(read_data),
 .take(take),.pending(pending),.plan_tag(tag),.segment_id(id),.reference_offset(ref_offset),.until_offset(until_offset),.source_epoch(epoch),.source_model_id(sourceid),.config_crc(crc),.sample_rate_msps(rate),
 .delay_q48(delay),.delay_rate_q48(delay_rate),.phase_u64(phase),.phase_rate_i64(phase_rate));
function automatic[31:0]crc_word(input[31:0]prior,input[31:0]word);
reg[31:0]v;integer j;begin v=prior^word;for(j=0;j<32;j=j+1)v=(v>>1)^(v[0]?32'hedb88320:0);crc_word=v;end endfunction
reg[5:0]prior_gray=0,gray_delta;
always @(posedge clk)begin
 if(rst_n && queue.publishing)begin
  #1;gray_delta=published^prior_gray;
  if(gray_delta!=0 && (gray_delta & (gray_delta-1))!=0)$fatal(1,"publication pointer changed multiple Gray bits");
 end
 #1;prior_gray=published;
end
task write_reg(input[7:0]addr,input[31:0]value);begin @(negedge clk);wr_en=1;wr_addr=addr;wr_data=value;@(negedge clk);wr_en=0;end endtask
task check(input[7:0]addr,input[31:0]value);begin @(negedge clk);rd_addr=addr;#1;if(rd_data!==value)$fatal(1,"register %h expected %h got %h",addr,value,rd_data);end endtask
task reset_queue;begin write_reg(4,16);repeat(6)@(negedge clk);check(8'h54,0);end endtask
task load(input[31:0]segment,input[31:0]config_id,input[31:0]fs);
reg[31:0]words[0:143],sum;reg[63:0]ref64,end64;integer i;
begin
 for(i=0;i<144;i=i+1)words[i]=0;
 ref64=(segment-1)*64'd640000000;end64=segment*64'd640000000;
 words[0]=32'h53434d31;words[1]=1;words[2]=77;words[4]=segment;words[6]=ref64[31:0];words[7]=ref64[63:32];words[8]=end64[31:0];words[9]=end64[63:32];
 words[10]=9;words[12]=11+segment;words[14]=config_id;words[15]=fs;words[16]=32'h12345678+segment;
 write_reg(4,1);sum=32'hffffffff;
 for(i=0;i<144;i=i+1)begin write_reg(8,words[i]);sum=crc_word(sum,words[i]);end
 write_reg(8'h14,~sum);write_reg(4,2);
end endtask
reg[63:0]snapshot_value,snapshot_before,snapshot_after;
initial begin
 repeat(3)@(negedge clk);output_run=0;rst_n=1;
 snapshot_before=adc_counter;write_reg(4,32);repeat(15)@(negedge clk);
 if(!queue.snapshot_busy || queue.snapshot_valid)$fatal(1,"snapshot completed without output-domain ACK");
 output_run=1;repeat(15)@(negedge clk);snapshot_after=adc_counter;
 if(!queue.snapshot_valid || queue.snapshot_busy)$fatal(1,"output snapshot did not complete after clock resumed");
 check(8'h38,queue.held_output[31:0]);check(8'h3c,queue.held_output[63:32]);
 rd_addr=8'h70;#1;snapshot_value[31:0]=rd_data;rd_addr=8'h74;#1;snapshot_value[63:32]=rd_data;
 if(snapshot_value<snapshot_before || snapshot_value>snapshot_after)$fatal(1,"torn ADC snapshot across low-word carry");
 check(8'h7c,1);repeat(20)@(negedge clk);check(8'h70,snapshot_value[31:0]);check(8'h74,snapshot_value[63:32]);
 load(1,32'h1234,320);check(8'h54,1);load(2,32'h1235,320);check(8'h54,1);check(8'h24,1);
 reset_queue();load(1,32'h1234,320);load(2,32'h1234,160);check(8'h54,1);check(8'h24,2);
 reset_queue();load(1,32'h1234,320);load(2,32'h1234,320);check(8'h54,2);check(8'h18,0);
 write_reg(4,3);wait(!queue.publishing);check(8'h18,2);wait(pending);#1;
 if(id!=1||tag!=77||crc!=32'h1234||rate!=320||delay[31:0]!=32'h12345679)$fatal(1,"first immutable model copy mismatch");
 @(negedge clk);take=1;@(negedge clk);take=0;wait(!pending);wait(pending);#1;
 if(id!=2||ref_offset!=640000000||until_offset!=1280000000||delay[31:0]!=32'h1234567a)$fatal(1,"second model copy mismatch");
 write_reg(4,8);write_reg(4,32);repeat(15)@(negedge clk);check(8'h7c,2);
 reset_queue();for(integer s=1;s<=32;s=s+1)load(s,32'h1234,320);
 check(8'h54,32);check(8'h18,0);write_reg(4,3);rd_addr=0;#1;
 if(!rd_data[8])$fatal(1,"batch publication not marked busy");wait(!queue.publishing);check(8'h18,32);
 $display("PASS coherent CDC snapshots plus queue/reader: CRC and rate frozen, staged publication, immutable model copies");$finish;
end
initial begin #200000;$fatal(1,"timeout");end
endmodule
