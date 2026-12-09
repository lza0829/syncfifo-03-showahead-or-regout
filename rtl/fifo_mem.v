// Synchronous write, same-cycle readable storage for the queue body.
//
// READ_REG = 0 (default): combinational head read. rdata follows mem[raddr]
//   directly, so while the queue is non-empty the read port already drives the
//   current head in the pop-request cycle -> "当拍窗 / read_showahead".
// READ_REG = 1: registered read output. The head word is captured into
//   rdata_r at the pop edge and becomes stable only in the next cycle ->
//   "下一拍窗 / read_regout". The request-cycle read port still holds the
//   previous output (reset literal on the first pop) and must not be booked
//   as the popped head.
module fifo_mem #(
    parameter integer DATA_W   = 8,
    parameter integer DEPTH    = 16,
    parameter integer ADDR_W   = 4,
    parameter integer READ_REG = 0
) (
    input  wire                 clk,
    input  wire                 rst_n,
    input  wire                 we,
    input  wire [ADDR_W-1:0]    waddr,
    input  wire [DATA_W-1:0]    wdata,
    input  wire [ADDR_W-1:0]    raddr,
    input  wire                 rd_pop,
    output wire [DATA_W-1:0]    rdata
);
    reg [DATA_W-1:0] mem [0:DEPTH-1];
    reg [DATA_W-1:0] rdata_r;
    integer i;

    initial begin
        for (i = 0; i < DEPTH; i = i + 1)
            mem[i] = {DATA_W{1'b0}};
        rdata_r = {DATA_W{1'b0}};
    end

    // Synchronous write only; no asynchronous write path, so no inferred latch.
    always @(posedge clk) begin
        if (we)
            mem[waddr] <= wdata;
    end

    generate
        if (READ_REG == 0) begin : g_showahead
            // 当拍窗：读口组合直通当前队首指针所指存储字。
            assign rdata = mem[raddr];
        end else begin : g_regout
            // 下一拍窗：弹出沿把旧队首锁进输出寄存器，下一拍稳定。
            always @(posedge clk or negedge rst_n) begin
                if (!rst_n)
                    rdata_r <= {DATA_W{1'b0}};
                else if (rd_pop)
                    rdata_r <= mem[raddr];
            end
            assign rdata = rdata_r;
        end
    endgenerate
endmodule
