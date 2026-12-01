`default_nettype none
// One producer, one reader. Source and receiver instantiate separate queues;
// no other reader pointer or failure participates in this queue's capacity.
module independent_model_queue #(
    parameter [31:0] MODEL_MAGIC=32'h464d4432,
    parameter integer IMMUTABLE_REVISION=0
)(
    input wire clk,rst_n,wr_en,
    input wire [7:0] wr_addr,rd_addr,
    input wire [31:0] wr_data,
    input wire [3:0] wr_strb,
    output logic [31:0] rd_data,
    input wire consumer_clk,
    input wire [11:0] model_rd_addr,
    output logic [31:0] model_rd_data,
    input wire [5:0] consumed_gray,
    output logic [5:0] published_gray,
    output logic arm_toggle,cancel_toggle,reset_toggle,
    input wire expired,time_invalid,active,
    output logic [63:0] first_reference,
    output wire configurable,
    output logic descriptor_begin,descriptor_staged,
    output logic [4:0] descriptor_slot,
    output logic [319:0] descriptor_identity
);
    (* ASYNC_REG="TRUE" *) logic [5:0] consumed_meta,consumed_sync;
    (* ASYNC_REG="TRUE" *) logic [2:0] state_meta,state_sync;
    logic [5:0] staged,published,publish_target;
    logic loading,publishing,armed,cancelled;
    logic [6:0] loaded;
    logic [31:0] crc,expected_crc,errors;
    logic [31:0] header_magic,header_version,header_crc,header_rate;
    logic [63:0] revision,segment,reference_tick,until_tick,session_id,mapping_id;
    logic [63:0] previous_revision,last_id,last_until,session_hold,mapping_hold;
    logic [31:0] crc_hold,rate_hold;
    logic [7:0] initial_count;
    function automatic [5:0] gray_to_binary(input [5:0] g);
        integer i;begin gray_to_binary[5]=g[5];for(i=4;i>=0;i=i-1)gray_to_binary[i]=gray_to_binary[i+1]^g[i];end
    endfunction
    function automatic [31:0] crc_word(input [31:0] a,input [31:0] b);
        reg [31:0] v;integer i;begin v=a^b;for(i=0;i<32;i=i+1)v=(v>>1)^(32'hedb88320&{32{v[0]}});crc_word=v;end
    endfunction
    wire [5:0] consumed=gray_to_binary(consumed_sync);
    wire full=(staged-consumed)>=6'd32;
    wire terminal=cancelled||state_sync[1]||state_sync[2];
    assign configurable=!armed && staged==0 && !loading && !publishing && !state_sync[0];
    wire accept_word=wr_en&&wr_strb==15&&wr_addr==8'h08&&loading&&loaded<80&&!terminal&&!full;
    wire [11:0] write_address={staged[4:0],loaded};
    wire [31:0] bank_data[0:3];logic [1:0] select0,select1;
    always_ff @(posedge consumer_clk)begin
        select0<=model_rd_addr[11:10];select1<=select0;model_rd_data<=bank_data[select1];
    end
    genvar bank;
    generate for(bank=0;bank<4;bank=bank+1)begin: memory_bank
        (* ram_style="block",cascade_height=1 *) logic [31:0] memory[0:1023];
        logic [31:0] q0,q1;
        always_ff @(posedge clk)if(accept_word&&write_address[11:10]==bank)memory[write_address[9:0]]<=wr_data;
        always_ff @(posedge consumer_clk)begin q0<=memory[model_rd_addr[9:0]];q1<=q0;end
        assign bank_data[bank]=q1;
    end endgenerate
    always_comb begin
        rd_data=0;
        case(rd_addr)
            8'h00:rd_data={25'd0,full,publishing,cancelled,state_sync,armed};
            8'h0c:rd_data={25'd0,loaded};8'h10:rd_data=~crc;8'h14:rd_data=expected_crc;
            8'h18:rd_data={26'd0,published};8'h1c:rd_data={26'd0,consumed};8'h20:rd_data=errors;
            8'h24:rd_data=MODEL_MAGIC;8'h28:rd_data=first_reference[31:0];8'h2c:rd_data=first_reference[63:32];
            8'h30:rd_data=last_until[31:0];8'h34:rd_data=last_until[63:32];
            8'h38:rd_data=session_hold[31:0];8'h3c:rd_data=session_hold[63:32];
            8'h40:rd_data=mapping_hold[31:0];8'h44:rd_data=mapping_hold[63:32];
            8'h48:rd_data={26'd0,staged};8'h4c:rd_data={24'd0,initial_count};
            default:rd_data=0;
        endcase
    end
    always_ff @(posedge clk or negedge rst_n)begin
        if(!rst_n)begin
            consumed_meta<=0;consumed_sync<=0;state_meta<=0;state_sync<=0;
            staged<=0;published<=0;publish_target<=0;published_gray<=0;
            loading<=0;publishing<=0;armed<=0;cancelled<=0;loaded<=0;
            arm_toggle<=0;cancel_toggle<=0;reset_toggle<=0;first_reference<=0;
            crc<=32'hffffffff;expected_crc<=0;errors<=0;
            header_magic<=0;header_version<=0;header_crc<=0;header_rate<=0;
            revision<=0;segment<=0;reference_tick<=0;until_tick<=0;session_id<=0;mapping_id<=0;
            previous_revision<=0;last_id<=0;last_until<=0;session_hold<=0;mapping_hold<=0;
            crc_hold<=0;rate_hold<=0;initial_count<=0;
            descriptor_begin<=0;descriptor_staged<=0;descriptor_slot<=0;
        end else begin
            descriptor_begin<=0;descriptor_staged<=0;
            consumed_meta<=consumed_gray;consumed_sync<=consumed_meta;
            state_meta<={time_invalid,expired,active};state_sync<=state_meta;
            if(publishing)begin
                published<=published+6'd1;published_gray<=((published+6'd1)>>1)^(published+6'd1);
                if(published+6'd1==publish_target)publishing<=0;
            end
            if(wr_en)begin
                if(wr_strb!=15)errors<=errors+1;
                else if(wr_addr==4&&wr_data==8)begin
                    cancel_toggle<=!cancel_toggle;cancelled<=1;loading<=0;publishing<=0;
                end else if(wr_addr==4&&wr_data==16&&!state_sync[0]&&(!armed||terminal))begin
                    reset_toggle<=!reset_toggle;staged<=0;published<=0;publish_target<=0;published_gray<=0;
                    loading<=0;publishing<=0;armed<=0;cancelled<=0;loaded<=0;
                    first_reference<=0;last_id<=0;last_until<=0;initial_count<=0;errors<=0;
                    session_hold<=0;mapping_hold<=0;previous_revision<=0;crc_hold<=0;rate_hold<=0;
                end else if(terminal)errors<=errors+1;
                else case(wr_addr)
                    4:case(wr_data)
                        1:if(!loading&&!publishing&&!full)begin
                            loading<=1;loaded<=0;crc<=32'hffffffff;descriptor_begin<=1;descriptor_slot<=staged[4:0];
                        end else errors<=errors+1;
                        2:if(loading&&loaded==80&&expected_crc==~crc&&header_magic==MODEL_MAGIC&&header_version==2&&
                              (header_rate==160||header_rate==320)&&revision!=0&&segment>last_id&&session_id!=0&&mapping_id!=0&&
                              until_tick>reference_tick&&until_tick-reference_tick==64'd640000000&&reference_tick[1:0]==0&&
                              (last_id==0||(reference_tick==last_until&&session_id==session_hold&&mapping_id==mapping_hold&&
                              header_crc==crc_hold&&header_rate==rate_hold&&(!IMMUTABLE_REVISION||revision==previous_revision))))begin
                            staged<=staged+6'd1;loading<=0;last_id<=segment;last_until<=until_tick;
                            session_hold<=session_id;mapping_hold<=mapping_id;previous_revision<=revision;
                            crc_hold<=header_crc;rate_hold<=header_rate;
                            descriptor_staged<=1;descriptor_slot<=staged[4:0];
                            descriptor_identity<={mapping_id,session_id,until_tick,reference_tick,segment};
                            if(last_id==0)first_reference<=reference_tick;
                            if(!armed)initial_count<=initial_count+1;
                        end else errors<=errors+1;
                        3:if(!loading&&!publishing&&published!=staged)begin publish_target<=staged;publishing<=1;end else errors<=errors+1;
                        4:if(!armed&&!loading&&!publishing&&initial_count==32)begin armed<=1;arm_toggle<=!arm_toggle;end else errors<=errors+1;
                        default:errors<=errors+1;
                    endcase
                    8:if(accept_word)begin
                        loaded<=loaded+1;crc<=crc_word(crc,wr_data);
                        case(loaded)
                            0:header_magic<=wr_data;1:header_version<=wr_data;
                            2:revision[31:0]<=wr_data;3:revision[63:32]<=wr_data;
                            4:segment[31:0]<=wr_data;5:segment[63:32]<=wr_data;
                            6:reference_tick[31:0]<=wr_data;7:reference_tick[63:32]<=wr_data;
                            8:until_tick[31:0]<=wr_data;9:until_tick[63:32]<=wr_data;
                            10:session_id[31:0]<=wr_data;11:session_id[63:32]<=wr_data;
                            12:mapping_id[31:0]<=wr_data;13:mapping_id[63:32]<=wr_data;
                            14:header_crc<=wr_data;15:header_rate<=wr_data;
                            default:begin end
                        endcase
                    end else errors<=errors+1;
                    8'h14:expected_crc<=wr_data;
                    default:errors<=errors+1;
                endcase
            end
        end
    end
endmodule
`default_nettype wire
