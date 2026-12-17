// tvip-axi 与 pyvip_axi 的双端仿真对比：SV 侧顶层
// 场景与 tb/compare_sv.py 完全一致：固定延迟、固定数据的定向读写
module tb_axi_compare_top();
  timeunit 1ns;
  timeprecision 1ps;

  import  uvm_pkg::*;
  import  tue_pkg::*;
  import  tvip_axi_types_pkg::*;
  import  tvip_axi_pkg::*;
  import  tb_axi_compare_pkg::*;

  bit aclk  = 0;
  always #(5ns) aclk ^= 1'b1;

  bit areset_n  = 0;
  initial begin
    repeat (10) @(posedge aclk);
    areset_n  = 1;
  end

  tvip_axi_if axi_if[2](aclk, areset_n);

  // 直通连接（master if[0] -> slave if[1]），与 Python 侧 bypass 模式一致
  always_comb begin
    axi_if[1].awvalid = axi_if[0].awvalid;
    axi_if[0].awready = axi_if[1].awready;
    axi_if[1].awid    = axi_if[0].awid;
    axi_if[1].awaddr  = axi_if[0].awaddr;
    axi_if[1].awlen   = axi_if[0].awlen;
    axi_if[1].awsize  = axi_if[0].awsize;
    axi_if[1].awburst = axi_if[0].awburst;
    axi_if[1].awcache = axi_if[0].awcache;
    axi_if[1].awprot  = axi_if[0].awprot;
    axi_if[1].awqos   = axi_if[0].awqos;

    axi_if[1].wvalid  = axi_if[0].wvalid;
    axi_if[0].wready  = axi_if[1].wready;
    axi_if[1].wdata   = axi_if[0].wdata;
    axi_if[1].wstrb   = axi_if[0].wstrb;
    axi_if[1].wlast   = axi_if[0].wlast;

    axi_if[0].bvalid  = axi_if[1].bvalid;
    axi_if[1].bready  = axi_if[0].bready;
    axi_if[0].bid     = axi_if[1].bid;
    axi_if[0].bresp   = axi_if[1].bresp;

    axi_if[1].arvalid = axi_if[0].arvalid;
    axi_if[0].arready = axi_if[1].arready;
    axi_if[1].arid    = axi_if[0].arid;
    axi_if[1].araddr  = axi_if[0].araddr;
    axi_if[1].arlen   = axi_if[0].arlen;
    axi_if[1].arsize  = axi_if[0].arsize;
    axi_if[1].arburst = axi_if[0].arburst;
    axi_if[1].arcache = axi_if[0].arcache;
    axi_if[1].arprot  = axi_if[0].arprot;
    axi_if[1].arqos   = axi_if[0].arqos;

    axi_if[0].rvalid  = axi_if[1].rvalid;
    axi_if[1].rready  = axi_if[0].rready;
    axi_if[0].rid     = axi_if[1].rid;
    axi_if[0].rdata   = axi_if[1].rdata;
    axi_if[0].rresp   = axi_if[1].rresp;
    axi_if[0].rlast   = axi_if[1].rlast;
  end

  // ------------------------------------------------------------------
  // 总线事件打印：与 Python 侧 tb/compare_sv.py 的裸 monitor 格式一致。
  // cycle = areset_n 释放后的时钟上升沿计数（从 1 开始）
  // ------------------------------------------------------------------
  int unsigned cmp_cycle = 0;
  always @(posedge aclk or negedge areset_n) begin
    if (!areset_n) begin
      cmp_cycle <= 0;
    end
    else begin
      cmp_cycle <= cmp_cycle + 1;
      if (axi_if[0].awvalid && axi_if[0].awready) begin
        $display("EVT %0d AW id=0x%0h addr=0x%0h len=%0d size=%0d burst=%0d",
          cmp_cycle + 1, axi_if[0].awid, axi_if[0].awaddr,
          int'(axi_if[0].awlen) + 1, 2 ** int'(axi_if[0].awsize),
          int'(axi_if[0].awburst));
      end
      if (axi_if[0].wvalid && axi_if[0].wready) begin
        $display("EVT %0d W data=0x%0h strb=0x%0h last=%0d",
          cmp_cycle + 1, axi_if[0].wdata, axi_if[0].wstrb, axi_if[0].wlast);
      end
      if (axi_if[0].bvalid && axi_if[0].bready) begin
        $display("EVT %0d B id=0x%0h resp=%0d",
          cmp_cycle + 1, axi_if[0].bid, int'(axi_if[0].bresp));
      end
      if (axi_if[0].arvalid && axi_if[0].arready) begin
        $display("EVT %0d AR id=0x%0h addr=0x%0h len=%0d size=%0d burst=%0d",
          cmp_cycle + 1, axi_if[0].arid, axi_if[0].araddr,
          int'(axi_if[0].arlen) + 1, 2 ** int'(axi_if[0].arsize),
          int'(axi_if[0].arburst));
      end
      if (axi_if[0].rvalid && axi_if[0].rready) begin
        $display("EVT %0d R id=0x%0h data=0x%0h resp=%0d last=%0d",
          cmp_cycle + 1, axi_if[0].rid, axi_if[0].rdata,
          int'(axi_if[0].rresp), axi_if[0].rlast);
      end
    end
  end

  initial begin
    uvm_config_db #(tvip_axi_vif)::set(null, "", "vif[0]", axi_if[0]);
    uvm_config_db #(tvip_axi_vif)::set(null, "", "vif[1]", axi_if[1]);
    run_test("tb_axi_compare_test");
  end
endmodule
