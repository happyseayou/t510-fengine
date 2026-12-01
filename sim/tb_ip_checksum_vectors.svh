    task automatic check_ip_checksum_vectors;
        reg [31:0] rng,source_ip,destination_ip,expected;
        reg [15:0] length_word,id_word;
        begin
            rng=32'hc78135ae;
            for(integer n=0;n<20000;n=n+1)begin
                rng=(rng<<1)^{32{rng[31]}}&32'h04c11db7;source_ip=rng;
                rng=(rng<<1)^{32{rng[31]}}&32'h04c11db7;destination_ip=rng;
                length_word=n==0 ? 16'hffff : rng[15:0];
                id_word=n==0 ? 16'hffff : source_ip[31:16];
                if(n==0)begin source_ip=32'hffffffff;destination_ip=32'hffffffff;end
                expected=32'h4500+length_word+id_word+32'h4000+32'h4011+
                    source_ip[31:16]+source_ip[15:0]+destination_ip[31:16]+destination_ip[15:0];
                if(dut.ipv4_checksum_sum(length_word,id_word,source_ip,destination_ip)!==expected)
                    $fatal(1,"IPv4 checksum sum mismatch at vector%0d",n);
            end
            $display("PASS IPv4 checksum: 20000 independent sums including full carry");
        end
    endtask
