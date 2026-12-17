// pyvip_axi 验证环境顶层
//
//   master VIP <-> m_axi_* <-> [直通/寄存切片] <-> s_axi_* <-> slave VIP
//
// reg_slice_en = 0 : 所有通道直通
// reg_slice_en = 1 : 前向 valid/payload 寄存一拍，ready 组合直通
//                    （模拟带寄存器切片的 DUT，检验 ready 时序）
module axi_chan_slice #(
  parameter int WIDTH = 1
) (
  input  logic             aclk,
  input  logic             areset_n,
  input  logic             bypass,
  // source (upstream) side
  input  logic             s_valid,
  output logic             s_ready,
  input  logic [WIDTH-1:0] s_payload,
  // destination (downstream) side
  output logic             m_valid,
  input  logic             m_ready,
  output logic [WIDTH-1:0] m_payload
);
  logic             valid_r;
  logic [WIDTH-1:0] payload_r;

  always_ff @(posedge aclk or negedge areset_n) begin
    if (!areset_n) begin
      valid_r   <= 1'b0;
      payload_r <= '0;
    end
    else if (s_ready) begin
      valid_r   <= s_valid;
      payload_r <= s_payload;
    end
  end

  assign s_ready   = m_ready;
  assign m_valid   = bypass ? s_valid   : valid_r;
  assign m_payload = bypass ? s_payload : payload_r;
endmodule

module axi_vip_top #(
  parameter int AW = 32,
  parameter int DW = 64,
  parameter int IW = 4,
  parameter int SW = DW / 8,
  parameter int RW = 2
) (
  input logic aclk,
  input logic areset_n,
  input logic reg_slice_en,

  // master VIP 连接侧（master 输出 -> top 输入）
  input  logic         m_axi_awvalid,
  output logic         m_axi_awready,
  input  logic [IW-1:0] m_axi_awid,
  input  logic [AW-1:0] m_axi_awaddr,
  input  logic [7:0]    m_axi_awlen,
  input  logic [2:0]    m_axi_awsize,
  input  logic [1:0]    m_axi_awburst,
  input  logic [3:0]    m_axi_awcache,
  input  logic [2:0]    m_axi_awprot,
  input  logic [3:0]    m_axi_awqos,

  input  logic         m_axi_wvalid,
  output logic         m_axi_wready,
  input  logic [DW-1:0] m_axi_wdata,
  input  logic [SW-1:0] m_axi_wstrb,
  input  logic          m_axi_wlast,

  output logic         m_axi_bvalid,
  input  logic         m_axi_bready,
  output logic [IW-1:0] m_axi_bid,
  output logic [1:0]    m_axi_bresp,

  input  logic         m_axi_arvalid,
  output logic         m_axi_arready,
  input  logic [IW-1:0] m_axi_arid,
  input  logic [AW-1:0] m_axi_araddr,
  input  logic [7:0]    m_axi_arlen,
  input  logic [2:0]    m_axi_arsize,
  input  logic [1:0]    m_axi_arburst,
  input  logic [3:0]    m_axi_arcache,
  input  logic [2:0]    m_axi_arprot,
  input  logic [3:0]    m_axi_arqos,

  output logic         m_axi_rvalid,
  input  logic         m_axi_rready,
  output logic [IW-1:0] m_axi_rid,
  output logic [DW-1:0] m_axi_rdata,
  output logic [RW-1:0] m_axi_rresp,
  output logic          m_axi_rlast,

  // slave VIP 连接侧（slave 输出 -> top 输入）
  output logic          s_axi_awvalid,
  input  logic          s_axi_awready,
  output logic [IW-1:0] s_axi_awid,
  output logic [AW-1:0] s_axi_awaddr,
  output logic [7:0]    s_axi_awlen,
  output logic [2:0]    s_axi_awsize,
  output logic [1:0]    s_axi_awburst,
  output logic [3:0]    s_axi_awcache,
  output logic [2:0]    s_axi_awprot,
  output logic [3:0]    s_axi_awqos,

  output logic          s_axi_wvalid,
  input  logic          s_axi_wready,
  output logic [DW-1:0] s_axi_wdata,
  output logic [SW-1:0] s_axi_wstrb,
  output logic          s_axi_wlast,

  input  logic          s_axi_bvalid,
  output logic          s_axi_bready,
  input  logic [IW-1:0] s_axi_bid,
  input  logic [1:0]    s_axi_bresp,

  output logic          s_axi_arvalid,
  input  logic          s_axi_arready,
  output logic [IW-1:0] s_axi_arid,
  output logic [AW-1:0] s_axi_araddr,
  output logic [7:0]    s_axi_arlen,
  output logic [2:0]    s_axi_arsize,
  output logic [1:0]    s_axi_arburst,
  output logic [3:0]    s_axi_arcache,
  output logic [2:0]    s_axi_arprot,
  output logic [3:0]    s_axi_arqos,

  input  logic          s_axi_rvalid,
  output logic          s_axi_rready,
  input  logic [IW-1:0] s_axi_rid,
  input  logic [DW-1:0] s_axi_rdata,
  input  logic [RW-1:0] s_axi_rresp,
  input  logic          s_axi_rlast
);

  localparam int AW_PAY_W = IW + AW + 8 + 3 + 2 + 4 + 3 + 4;
  localparam int W_PAY_W  = DW + SW + 1;
  localparam int B_PAY_W  = IW + 2;
  localparam int R_PAY_W  = IW + DW + RW + 1;

  logic [AW_PAY_W-1:0] aw_pay_in,  aw_pay_out;
  logic [W_PAY_W-1:0]  w_pay_in,   w_pay_out;
  logic [B_PAY_W-1:0]  b_pay_in,   b_pay_out;
  logic [AW_PAY_W-1:0] ar_pay_in,  ar_pay_out;
  logic [R_PAY_W-1:0]  r_pay_in,   r_pay_out;

  assign aw_pay_in = {
    m_axi_awid, m_axi_awaddr, m_axi_awlen, m_axi_awsize,
    m_axi_awburst, m_axi_awcache, m_axi_awprot, m_axi_awqos
  };
  assign ar_pay_in = {
    m_axi_arid, m_axi_araddr, m_axi_arlen, m_axi_arsize,
    m_axi_arburst, m_axi_arcache, m_axi_arprot, m_axi_arqos
  };
  assign w_pay_in = {m_axi_wdata, m_axi_wstrb, m_axi_wlast};
  assign b_pay_in = {s_axi_bid, s_axi_bresp};
  assign r_pay_in = {s_axi_rid, s_axi_rdata, s_axi_rresp, s_axi_rlast};

  axi_chan_slice #(.WIDTH(AW_PAY_W)) u_aw_slice (
    .aclk, .areset_n, .bypass(reg_slice_en),
    .s_valid(m_axi_awvalid), .s_ready(m_axi_awready), .s_payload(aw_pay_in),
    .m_valid(s_axi_awvalid), .m_ready(s_axi_awready), .m_payload(aw_pay_out)
  );

  axi_chan_slice #(.WIDTH(W_PAY_W)) u_w_slice (
    .aclk, .areset_n, .bypass(reg_slice_en),
    .s_valid(m_axi_wvalid), .s_ready(m_axi_wready), .s_payload(w_pay_in),
    .m_valid(s_axi_wvalid), .m_ready(s_axi_wready), .m_payload(w_pay_out)
  );

  axi_chan_slice #(.WIDTH(B_PAY_W)) u_b_slice (
    .aclk, .areset_n, .bypass(reg_slice_en),
    .s_valid(s_axi_bvalid), .s_ready(s_axi_bready), .s_payload(b_pay_in),
    .m_valid(m_axi_bvalid), .m_ready(m_axi_bready), .m_payload(b_pay_out)
  );

  axi_chan_slice #(.WIDTH(AW_PAY_W)) u_ar_slice (
    .aclk, .areset_n, .bypass(reg_slice_en),
    .s_valid(m_axi_arvalid), .s_ready(m_axi_arready), .s_payload(ar_pay_in),
    .m_valid(s_axi_arvalid), .m_ready(s_axi_arready), .m_payload(ar_pay_out)
  );

  axi_chan_slice #(.WIDTH(R_PAY_W)) u_r_slice (
    .aclk, .areset_n, .bypass(reg_slice_en),
    .s_valid(s_axi_rvalid), .s_ready(s_axi_rready), .s_payload(r_pay_in),
    .m_valid(m_axi_rvalid), .m_ready(m_axi_rready), .m_payload(r_pay_out)
  );

  assign {s_axi_awid, s_axi_awaddr, s_axi_awlen, s_axi_awsize,
          s_axi_awburst, s_axi_awcache, s_axi_awprot, s_axi_awqos} = aw_pay_out;
  assign {s_axi_arid, s_axi_araddr, s_axi_arlen, s_axi_arsize,
          s_axi_arburst, s_axi_arcache, s_axi_arprot, s_axi_arqos} = ar_pay_out;
  assign {s_axi_wdata, s_axi_wstrb, s_axi_wlast} = w_pay_out;
  assign {m_axi_bid, m_axi_bresp} = b_pay_out;
  assign {m_axi_rid, m_axi_rdata, m_axi_rresp, m_axi_rlast} = r_pay_out;

endmodule
