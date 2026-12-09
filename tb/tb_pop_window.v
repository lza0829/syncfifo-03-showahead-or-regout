`timescale 1ns/1ps
`include "../rtl/fifo_params.vh"

// Pop-window authority fixture.
//
// One identical pop edge is driven onto two read disciplines:
//   dut_sa : sync_fifo READ_REG=0  -> show-ahead combinational read (当拍窗)
//   dut_ro : sync_fifo READ_REG=1  -> registered read output     (下一拍窗)
// The fixture records several cycles before/after the edge (PW_CYC lines),
// prints the two "same-cycle read port words" as literal markers that must be
// opposite, and then runs consecutive pops on two independent queues:
//   dut_jia : 甲 queue, show-ahead, J[0..7] = 0x10..0x17
//   dut_yi  : 乙 queue, registered (sync_fifo_regout), Y[0..7] = 0xe0..0xe7
// All measured windows stay non-empty; empty-bypass and same-address
// read/write conflict are deliberately absent from this fixture.
module tb_pop_window;
    localparam integer DW   = `FIFO_DATA_W;
    localparam integer DEPTH = `FIFO_DEPTH;
    localparam integer AW   = `FIFO_ADDR_W;

    // Canonical edge words. W0=0xff and the regout reset literal 0x00 are
    // bitwise opposites, so the two tiers differ literally on the same cycle.
    localparam [DW-1:0] EDGE_W0 = 8'hff;
    localparam [DW-1:0] EDGE_W1 = 8'ha5;
    localparam [DW-1:0] EDGE_W2 = 8'h5a;
    localparam [DW-1:0] EDGE_W3 = 8'hc3;

    reg clk;
    reg rst_n;
    integer cyc;
    integer i;
    integer errors;
    integer trap_caught;
    reg [7:0] sa_same_word;
    reg [7:0] ro_same_word;
    reg [7:0] sa_post_word;
    reg [7:0] ro_post_word;

    initial clk = 1'b0;
    always #5 clk = ~clk;

    always @(posedge clk) begin
        if (!rst_n)
            cyc <= 0;
        else
            cyc <= cyc + 1;
    end

    // ------------------------------------------------------------------
    // Canonical shared stimulus bus (drives dut_sa + dut_ro identically)
    // ------------------------------------------------------------------
    reg               c_wr_en;
    reg               c_rd_en;
    reg [DW-1:0]      c_wr_data;
    wire [DW-1:0]     sa_rd;
    wire              sa_full, sa_empty, sa_af, sa_ae;
    wire [AW:0]       sa_level;
    wire [DW-1:0]     ro_rd;
    wire              ro_full, ro_empty, ro_af, ro_ae;
    wire [AW:0]       ro_level;

    sync_fifo #(
        .DATA_W(DW), .DEPTH(DEPTH), .ADDR_W(AW), .READ_REG(0)
    ) dut_sa (
        .clk(clk), .rst_n(rst_n),
        .wr_en(c_wr_en), .wr_data(c_wr_data), .rd_en(c_rd_en),
        .rd_data(sa_rd), .full(sa_full), .empty(sa_empty),
        .almost_full(sa_af), .almost_empty(sa_ae), .level(sa_level)
    );

    sync_fifo #(
        .DATA_W(DW), .DEPTH(DEPTH), .ADDR_W(AW), .READ_REG(1)
    ) dut_ro (
        .clk(clk), .rst_n(rst_n),
        .wr_en(c_wr_en), .wr_data(c_wr_data), .rd_en(c_rd_en),
        .rd_data(ro_rd), .full(ro_full), .empty(ro_empty),
        .almost_full(ro_af), .almost_empty(ro_ae), .level(ro_level)
    );

    // ------------------------------------------------------------------
    // 甲 / 乙 independent isolation queues with distinct data streams
    // ------------------------------------------------------------------
    reg               j_wr_en;
    reg               j_rd_en;
    reg [DW-1:0]      j_wr_data;
    wire [DW-1:0]     j_rd;
    wire              j_full, j_empty, j_af, j_ae;
    wire [AW:0]       j_level;

    reg               y_wr_en;
    reg               y_rd_en;
    reg [DW-1:0]      y_wr_data;
    wire [DW-1:0]     y_rd;
    wire              y_full, y_empty, y_af, y_ae;
    wire [AW:0]       y_level;

    sync_fifo #(
        .DATA_W(DW), .DEPTH(DEPTH), .ADDR_W(AW), .READ_REG(0)
    ) dut_jia (
        .clk(clk), .rst_n(rst_n),
        .wr_en(j_wr_en), .wr_data(j_wr_data), .rd_en(j_rd_en),
        .rd_data(j_rd), .full(j_full), .empty(j_empty),
        .almost_full(j_af), .almost_empty(j_ae), .level(j_level)
    );

    sync_fifo_regout #(
        .DATA_W(DW), .DEPTH(DEPTH), .ADDR_W(AW)
    ) dut_yi (
        .clk(clk), .rst_n(rst_n),
        .wr_en(y_wr_en), .wr_data(y_wr_data), .rd_en(y_rd_en),
        .rd_data(y_rd), .full(y_full), .empty(y_empty),
        .almost_full(y_af), .almost_empty(y_ae), .level(y_level)
    );

    // ------------------------------------------------------------------
    // Trace / check helpers
    // ------------------------------------------------------------------
    task automatic trace_sa(input integer seq, input [127:0] phase);
        begin
            $display("PW_CYC dut=sa cyc=%0d seq=%0d phase=%0s t=%0d rd_en=%b empty=%b full=%b af=%b ae=%b level=%0d rptr=%02x rd_data=%02x",
                     cyc, seq, phase, $time, c_rd_en, sa_empty, sa_full,
                     sa_af, sa_ae, sa_level, dut_sa.u_ptr.rptr, sa_rd);
        end
    endtask

    task automatic trace_ro(input integer seq, input [127:0] phase);
        begin
            $display("PW_CYC dut=ro cyc=%0d seq=%0d phase=%0s t=%0d rd_en=%b empty=%b full=%b af=%b ae=%b level=%0d rptr=%02x rd_data=%02x",
                     cyc, seq, phase, $time, c_rd_en, ro_empty, ro_full,
                     ro_af, ro_ae, ro_level, dut_ro.u_ptr.rptr, ro_rd);
        end
    endtask

    task automatic trace_jia(input integer seq, input [127:0] phase);
        begin
            $display("PW_CYC dut=jia cyc=%0d seq=%0d phase=%0s t=%0d rd_en=%b empty=%b full=%b af=%b ae=%b level=%0d rptr=%02x rd_data=%02x",
                     cyc, seq, phase, $time, j_rd_en, j_empty, j_full,
                     j_af, j_ae, j_level, dut_jia.u_ptr.rptr, j_rd);
        end
    endtask

    task automatic trace_yi(input integer seq, input [127:0] phase);
        begin
            $display("PW_CYC dut=yi cyc=%0d seq=%0d phase=%0s t=%0d rd_en=%b empty=%b full=%b af=%b ae=%b level=%0d rptr=%02x rd_data=%02x",
                     cyc, seq, phase, $time, y_rd_en, y_empty, y_full,
                     y_af, y_ae, y_level, dut_yi.u_fifo_regout.u_ptr.rptr, y_rd);
        end
    endtask

    task automatic check_eq8(input [8*80-1:0] tag, input [DW-1:0] got, input [DW-1:0] exp);
        begin
            if (got !== exp) begin
                $display("PW_CHECK_FAIL tag=%0s got=%02x exp=%02x", tag, got, exp);
                errors = errors + 1;
            end else begin
                $display("PW_CHECK_OK tag=%0s word=%02x", tag, got);
            end
        end
    endtask

    task automatic check_lamp(input [8*80-1:0] tag,
                              input [AW:0] lvl, input integer exp_lvl,
                              input emp, input exp_empty);
        begin
            if (lvl !== exp_lvl[AW:0] || emp !== exp_empty) begin
                $display("PW_LAMP_FAIL tag=%0s level=%0d exp=%0d empty=%b exp_empty=%b",
                         tag, lvl, exp_lvl, emp, exp_empty);
                errors = errors + 1;
            end else begin
                $display("PW_LAMP_OK tag=%0s level=%0d empty=%b", tag, lvl, emp);
            end
        end
    endtask

    task automatic c_push(input [DW-1:0] d);
        begin
            @(posedge clk); #1;
            c_wr_en = 1'b1;
            c_wr_data = d;
            @(posedge clk); #1;
            c_wr_en = 1'b0;
        end
    endtask

    task automatic j_push(input [DW-1:0] d);
        begin
            @(posedge clk); #1;
            j_wr_en = 1'b1;
            j_wr_data = d;
            @(posedge clk); #1;
            j_wr_en = 1'b0;
        end
    endtask

    task automatic y_push(input [DW-1:0] d);
        begin
            @(posedge clk); #1;
            y_wr_en = 1'b1;
            y_wr_data = d;
            @(posedge clk); #1;
            y_wr_en = 1'b0;
        end
    endtask

    // 甲：show-ahead，权威窗=弹出请求当拍 pop_req。
    task automatic j_pop_one(input integer k, input [DW-1:0] exp);
        begin
            @(posedge clk); #1;
            j_rd_en = 1'b1;
            trace_jia(k * 2, "pop_req");
            check_eq8("jia pop_req same-cycle authoritative", j_rd, exp);
            @(posedge clk); #1;
            trace_jia(k * 2 + 1, "pop_post");
            j_rd_en = 1'b0;
        end
    endtask

    // 乙：registered，权威窗=弹出沿之后下一拍 pop_post。
    task automatic y_pop_one(input integer k, input [DW-1:0] exp);
        reg [DW-1:0] stale;
        begin
            @(posedge clk); #1;
            y_rd_en = 1'b1;
            trace_yi(k * 2, "pop_req");
            if (k == 0)
                stale = 8'h00;
            else
                stale = 8'he0 + k[7:0] - 8'd1;
            check_eq8("yi pop_req holds previous output (not head)", y_rd, stale);
            @(posedge clk); #1;
            trace_yi(k * 2 + 1, "pop_post");
            check_eq8("yi pop_post next-cycle authoritative", y_rd, exp);
            y_rd_en = 1'b0;
        end
    endtask

    // ------------------------------------------------------------------
    // Stimulus
    // ------------------------------------------------------------------
    initial begin
        clk = 1'b0;
        rst_n = 1'b0;
        c_wr_en = 1'b0; c_rd_en = 1'b0; c_wr_data = 8'h00;
        j_wr_en = 1'b0; j_rd_en = 1'b0; j_wr_data = 8'h00;
        y_wr_en = 1'b0; y_rd_en = 1'b0; y_wr_data = 8'h00;
        errors = 0;
        trap_caught = 0;
        cyc = 0;

        $dumpfile("data/runs/pop_window.vcd");
        $dumpvars(0, tb_pop_window);

        $display("PW_BEGIN fixture=pop_window edge=EDGE_CANON");
        $display("PW_CFG dut=sa role=sa mode=showahead read_reg=0 policy=read_showahead collect_phase=req_same");
        $display("PW_CFG dut=ro role=ro mode=regout read_reg=1 policy=read_regout collect_phase=post1");
        $display("PW_CFG dut=jia role=jia queue=A mode=showahead read_reg=0 policy=read_showahead collect_phase=pop_req");
        $display("PW_CFG dut=yi role=yi queue=B mode=regout read_reg=1 policy=read_regout collect_phase=pop_post");
        $display("PW_EXPECT role=edge words=ff a5 5a c3");
        $display("PW_EXPECT role=jia words=10 11 12 13 14 15 16 17");
        $display("PW_EXPECT role=yi words=e0 e1 e2 e3 e4 e5 e6 e7");

        repeat (3) @(posedge clk);
        rst_n = 1'b1;
        @(posedge clk); #1;

        // Fill the canonical pair (identical edge stimulus).
        c_push(EDGE_W0);
        c_push(EDGE_W1);
        c_push(EDGE_W2);
        c_push(EDGE_W3);

        // Fill 甲 (8 distinct words) and 乙 (8 distinct words).
        for (i = 0; i < 8; i = i + 1)
            j_push(8'h10 + i[7:0]);
        for (i = 0; i < 8; i = i + 1)
            y_push(8'he0 + i[7:0]);

        // Multi-cycle pre-edge sampling: two settled cycles before the request.
        @(posedge clk); #1;
        trace_sa(0, "pre2");
        trace_ro(0, "pre2");
        check_lamp("canon pre2 sa", sa_level, 4, sa_empty, 1'b0);
        check_lamp("canon pre2 ro", ro_level, 4, ro_empty, 1'b0);

        @(posedge clk); #1;
        trace_sa(1, "pre1");
        trace_ro(1, "pre1");

        // ===== The same pop edge, both tiers =====
        // Request cycle starts at the preceding posedge; raise rd_en just after
        // settle and sample the "当拍读口字" for both disciplines.
        @(posedge clk); #1;
        c_rd_en = 1'b1;
        trace_sa(2, "req_same");
        trace_ro(2, "req_same");
        sa_same_word = sa_rd;
        ro_same_word = ro_rd;
        $display("PW_SAME_WORD mode=showahead dut=sa word=%02x", sa_same_word);
        $display("PW_SAME_WORD mode=regout    dut=ro word=%02x", ro_same_word);
        check_eq8("canon sa req_same = head W0 ff", sa_same_word, EDGE_W0);
        check_eq8("canon ro req_same = reset literal 00", ro_same_word, 8'h00);
        check_lamp("canon req_same sa level=4", sa_level, 4, sa_empty, 1'b0);
        check_lamp("canon req_same ro level=4", ro_level, 4, ro_empty, 1'b0);

        // Pop lands at this posedge; sample the next stable cycle.
        @(posedge clk); #1;
        trace_sa(3, "post1");
        trace_ro(3, "post1");
        sa_post_word = sa_rd;
        ro_post_word = ro_rd;
        $display("PW_NEXT_WORD mode=showahead dut=sa word=%02x (now W1)", sa_post_word);
        $display("PW_NEXT_WORD mode=regout    dut=ro word=%02x (stable W0)", ro_post_word);
        check_eq8("canon sa post1 = next head W1 a5", sa_post_word, EDGE_W1);
        check_eq8("canon ro post1 = captured W0 ff", ro_post_word, EDGE_W0);
        check_lamp("canon post1 sa level=3", sa_level, 3, sa_empty, 1'b0);
        check_lamp("canon post1 ro level=3", ro_level, 3, ro_empty, 1'b0);
        c_rd_en = 1'b0;

        // One more post-edge sample so the excerpt shows settling, not a glitch.
        @(posedge clk); #1;
        trace_sa(4, "post2");
        trace_ro(4, "post2");

        // Executable wrong-window trap evidence: each cross-applied window
        // must see a word that is NOT the truth first word.
        if (ro_same_word !== EDGE_W0)
            trap_caught = trap_caught + 1; // same-cycle rule on regout fails
        if (sa_post_word !== EDGE_W0)
            trap_caught = trap_caught + 1; // next-cycle rule on showahead fails
        $display("PW_TRAP wrong_window_cases=%0d same_rule_on_regout got=%02x exp=ff next_rule_on_showahead got=%02x exp=ff",
                 trap_caught, ro_same_word, sa_post_word);

        // ===== Consecutive pops on 甲 (A, showahead) and 乙 (B, regout) =====
        for (i = 0; i < 8; i = i + 1)
            j_pop_one(i, 8'h10 + i[7:0]);
        @(posedge clk); #1;
        $display("PW_LAMP end dut=jia empty=%b level=%0d full=%b", j_empty, j_level, j_full);
        check_lamp("jia drained empty/level0", j_level, 0, j_empty, 1'b1);

        for (i = 0; i < 8; i = i + 1)
            y_pop_one(i, 8'he0 + i[7:0]);
        @(posedge clk); #1;
        $display("PW_LAMP end dut=yi empty=%b level=%0d full=%b", y_empty, y_level, y_full);
        check_lamp("yi drained empty/level0", y_level, 0, y_empty, 1'b1);

        if (errors == 0 && trap_caught == 2) begin
            $display("WINDOW_TB_PASS edge_contrast=literal_opposite consecutive_jia=ok consecutive_yi=ok traps=%0d",
                     trap_caught);
        end else begin
            $display("WINDOW_TB_FAIL errors=%0d traps=%0d", errors, trap_caught);
        end
        $finish;
    end
endmodule
