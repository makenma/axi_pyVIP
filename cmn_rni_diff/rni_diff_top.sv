`timescale 1ns/1ps
module rni_diff_top;
`ifndef RNI_PYTHON_ONLY
  import uvm_pkg::*;
  import rni_vendor_pkg::*;
`endif
  bit aclk = 0;
  bit areset_n = 0;
  bit ace_mode;
`ifdef RNI_PYTHON_ONLY
  initial ace_mode = $test$plusargs("ACE_MODE");
  `define RNI_AXI_SOURCE(python_signal, vendor_signal) python_signal
`else
  bit python_axi, go;
  rni_control_if control(go);
  wire vendor_done = control.vendor_done;
  `define RNI_AXI_SOURCE(python_signal, vendor_signal) (python_axi ? python_signal : vendor_signal)
`endif
  always #1ns aclk = ~aclk;
  initial begin
    repeat (20) @(negedge aclk);
    areset_n = 1;
  end

`ifndef RNI_PYTHON_ONLY
  svt_axi_if axi();
  svt_chi_if chi(aclk, areset_n);
  assign axi.common_aclk = aclk;
  assign axi.master_if[0].aresetn = areset_n;
`endif

  logic [7:0] py_awid;
  wire [7:0] awid = `RNI_AXI_SOURCE(py_awid, axi.master_if[0].awid[7:0]);
  logic [47:0] py_awaddr;
  wire [47:0] awaddr = `RNI_AXI_SOURCE(py_awaddr, axi.master_if[0].awaddr[47:0]);
  logic [7:0] py_awlen;
  wire [7:0] awlen = `RNI_AXI_SOURCE(py_awlen, axi.master_if[0].awlen[7:0]);
  logic [2:0] py_awsize;
  wire [2:0] awsize = `RNI_AXI_SOURCE(py_awsize, axi.master_if[0].awsize[2:0]);
  logic [1:0] py_awburst;
  wire [1:0] awburst = `RNI_AXI_SOURCE(py_awburst, axi.master_if[0].awburst[1:0]);
  logic py_awlock;
  wire awlock = `RNI_AXI_SOURCE(py_awlock, axi.master_if[0].awlock);
  logic [3:0] py_awcache;
  wire [3:0] awcache = `RNI_AXI_SOURCE(py_awcache, axi.master_if[0].awcache[3:0]);
  logic [2:0] py_awprot;
  wire [2:0] awprot = `RNI_AXI_SOURCE(py_awprot, axi.master_if[0].awprot[2:0]);
  logic [1:0] py_awdomain;
  wire [1:0] awdomain = `RNI_AXI_SOURCE(py_awdomain, axi.master_if[0].awdomain[1:0]);
  logic [3:0] py_awsnoop;
  wire [3:0] awsnoop = ace_mode ? `RNI_AXI_SOURCE(py_awsnoop, axi.master_if[0].awsnoop[3:0]) : '0;
  logic [3:0] py_awqos;
  wire [3:0] awqos = `RNI_AXI_SOURCE(py_awqos, axi.master_if[0].awqos[3:0]);
  logic [3:0] py_awuser;
  wire [3:0] awuser = `RNI_AXI_SOURCE(py_awuser, axi.master_if[0].awuser[3:0]);
  logic py_awtrace;
  wire awtrace = ace_mode ? `RNI_AXI_SOURCE(py_awtrace, axi.master_if[0].awtrace) : '0;
  logic py_awvalid;
  wire awvalid = `RNI_AXI_SOURCE(py_awvalid, axi.master_if[0].awvalid);
  wire awready;
  logic [127:0] py_wdata;
  wire [127:0] wdata = `RNI_AXI_SOURCE(py_wdata, axi.master_if[0].wdata[127:0]);
  logic [15:0] py_wstrb;
  wire [15:0] wstrb = `RNI_AXI_SOURCE(py_wstrb, axi.master_if[0].wstrb[15:0]);
  logic py_wlast;
  wire wlast = `RNI_AXI_SOURCE(py_wlast, axi.master_if[0].wlast);
  logic py_wuser;
  wire wuser = `RNI_AXI_SOURCE(py_wuser, axi.master_if[0].wuser);
  logic py_wtrace;
  wire wtrace = ace_mode ? `RNI_AXI_SOURCE(py_wtrace, axi.master_if[0].wtrace) : '0;
  logic py_wvalid;
  wire wvalid = `RNI_AXI_SOURCE(py_wvalid, axi.master_if[0].wvalid);
  wire wready;
  wire [7:0] bid;
  wire [1:0] bresp;
  wire [3:0] buser;
  wire btrace;
  wire bvalid;
  logic py_bready;
  wire bready = `RNI_AXI_SOURCE(py_bready, axi.master_if[0].bready);
  logic [7:0] py_arid;
  wire [7:0] arid = `RNI_AXI_SOURCE(py_arid, axi.master_if[0].arid[7:0]);
  logic [47:0] py_araddr;
  wire [47:0] araddr = `RNI_AXI_SOURCE(py_araddr, axi.master_if[0].araddr[47:0]);
  logic [7:0] py_arlen;
  wire [7:0] arlen = `RNI_AXI_SOURCE(py_arlen, axi.master_if[0].arlen[7:0]);
  logic [2:0] py_arsize;
  wire [2:0] arsize = `RNI_AXI_SOURCE(py_arsize, axi.master_if[0].arsize[2:0]);
  logic [1:0] py_arburst;
  wire [1:0] arburst = `RNI_AXI_SOURCE(py_arburst, axi.master_if[0].arburst[1:0]);
  logic py_arlock;
  wire arlock = `RNI_AXI_SOURCE(py_arlock, axi.master_if[0].arlock);
  logic [3:0] py_arcache;
  wire [3:0] arcache = `RNI_AXI_SOURCE(py_arcache, axi.master_if[0].arcache[3:0]);
  logic [2:0] py_arprot;
  wire [2:0] arprot = `RNI_AXI_SOURCE(py_arprot, axi.master_if[0].arprot[2:0]);
  logic [1:0] py_ardomain;
  wire [1:0] ardomain = `RNI_AXI_SOURCE(py_ardomain, axi.master_if[0].ardomain[1:0]);
  logic [3:0] py_arsnoop;
  wire [3:0] arsnoop = ace_mode ? `RNI_AXI_SOURCE(py_arsnoop, axi.master_if[0].arsnoop[3:0]) : '0;
  logic [3:0] py_arqos;
  wire [3:0] arqos = `RNI_AXI_SOURCE(py_arqos, axi.master_if[0].arqos[3:0]);
  logic [3:0] py_aruser;
  wire [3:0] aruser = `RNI_AXI_SOURCE(py_aruser, axi.master_if[0].aruser[3:0]);
  logic py_artrace;
  wire artrace = ace_mode ? `RNI_AXI_SOURCE(py_artrace, axi.master_if[0].artrace) : '0;
  logic py_arvalid;
  wire arvalid = `RNI_AXI_SOURCE(py_arvalid, axi.master_if[0].arvalid);
  wire arready;
  wire [7:0] rid;
  wire [127:0] rdata;
  wire [2:0] rresp;
  wire rlast;
  wire ruser;
  wire rtrace;
  wire rvalid;
  logic py_rready;
  wire rready = `RNI_AXI_SOURCE(py_rready, axi.master_if[0].rready);
`ifndef RNI_PYTHON_ONLY
  assign axi.master_if[0].awready = awready;
  assign axi.master_if[0].wready = wready;
  assign axi.master_if[0].bid = bid;
  assign axi.master_if[0].bresp = bresp;
  assign axi.master_if[0].buser = buser;
  assign axi.master_if[0].btrace = btrace;
  assign axi.master_if[0].bvalid = bvalid;
  assign axi.master_if[0].arready = arready;
  assign axi.master_if[0].rid = rid;
  assign axi.master_if[0].rdata = rdata;
  assign axi.master_if[0].rresp = {1'b0, rresp};
  assign axi.master_if[0].rlast = rlast;
  assign axi.master_if[0].ruser = ruser;
  assign axi.master_if[0].rtrace = rtrace;
  assign axi.master_if[0].rvalid = rvalid;
`endif
  `undef RNI_AXI_SOURCE

  logic rx_link_req;
  wire rx_link_ack;
  wire tx_link_req;
  logic tx_link_ack;
  logic rx_sactive;
  wire tx_sactive;
  logic [76:0] rx_rsp;
  logic rx_rsp_pend;
  logic rx_rsp_v;
  wire rx_rsp_crd;
  logic [425:0] rx_dat;
  logic rx_dat_pend;
  logic rx_dat_v;
  wire rx_dat_crd;
  wire [172:0] tx_req;
  wire tx_req_pend;
  wire tx_req_v;
  logic tx_req_crd;
  wire [76:0] tx_rsp;
  wire tx_rsp_pend;
  wire tx_rsp_v;
  logic tx_rsp_crd;
  wire [425:0] tx_dat;
  wire tx_dat_pend;
  wire tx_dat_v;
  logic tx_dat_crd;

  cmn_rni_adapter rni (
    .aclk, .areset_n, .ace_mode,
    .awid, .awaddr, .awlen, .awsize, .awburst,
    .awlock, .awcache, .awprot, .awdomain, .awsnoop,
    .awqos, .awuser, .awtrace, .awvalid, .awready,
    .wdata, .wstrb, .wlast, .wuser, .wtrace,
    .wvalid, .wready, .bid, .bresp, .buser,
    .btrace, .bvalid, .bready, .arid, .araddr,
    .arlen, .arsize, .arburst, .arlock, .arcache,
    .arprot, .ardomain, .arsnoop, .arqos, .aruser,
    .artrace, .arvalid, .arready, .rid, .rdata,
    .rresp, .rlast, .ruser, .rtrace, .rvalid,
    .rready, .rx_link_req, .rx_link_ack, .tx_link_req, .tx_link_ack,
    .rx_sactive, .tx_sactive, .rx_rsp, .rx_rsp_pend, .rx_rsp_v,
    .rx_rsp_crd, .rx_dat, .rx_dat_pend, .rx_dat_v, .rx_dat_crd,
    .tx_req, .tx_req_pend, .tx_req_v, .tx_req_crd, .tx_rsp,
    .tx_rsp_pend, .tx_rsp_v, .tx_rsp_crd, .tx_dat, .tx_dat_pend,
    .tx_dat_v, .tx_dat_crd
  );

  wire link_ready = rx_link_ack && tx_link_ack;

`ifdef RNI_PYTHON_ONLY
  // RN-I has no incoming SNP channel. The Python HN endpoint observes an idle
  // SNP lane and is configured with snoop generation disabled.
  logic [132:0] unused_snp;
  logic unused_snp_v, unused_snp_pend;
  wire unused_snp_crd = 1'b0;
`else
  assign rx_link_req = chi.sn_if[0].TXLINKACTIVEREQ;
  assign chi.sn_if[0].TXLINKACTIVEACK = rx_link_ack;
  assign chi.sn_if[0].RXLINKACTIVEREQ = tx_link_req;
  assign tx_link_ack = chi.sn_if[0].RXLINKACTIVEACK;
  assign rx_sactive = chi.sn_if[0].TXSACTIVE;
  assign chi.sn_if[0].RXSACTIVE = tx_sactive;

  assign chi.sn_if[0].RXREQFLIT = tx_req[161:0];
  assign chi.sn_if[0].RXREQFLITPEND = tx_req_pend;
  assign chi.sn_if[0].RXREQFLITV = tx_req_v;
  assign tx_req_crd = chi.sn_if[0].RXREQLCRDV;
  assign rx_rsp = {4'b0, chi.sn_if[0].TXRSPFLIT};
  assign rx_rsp_pend = chi.sn_if[0].TXRSPFLITPEND;
  assign rx_rsp_v = chi.sn_if[0].TXRSPFLITV;
  assign chi.sn_if[0].TXRSPLCRDV = rx_rsp_crd;
  assign chi.sn_if[0].RXDATFLITPEND = tx_dat_pend;
  assign chi.sn_if[0].RXDATFLITV = tx_dat_v;
  assign tx_dat_crd = chi.sn_if[0].RXDATLCRDV;
  assign rx_dat_pend = chi.sn_if[0].TXDATFLITPEND;
  assign rx_dat_v = chi.sn_if[0].TXDATFLITV;
  assign chi.sn_if[0].TXDATLCRDV = rx_dat_crd;
  chi_switch_dat_codec #(.VIP_WIDTH($bits(chi.sn_if[0].TXDATFLIT))) dat_codec (
    .clk(aclk), .resetn(areset_n),
    .vip_tx(chi.sn_if[0].TXDATFLIT), .fabric_tx(rx_dat),
    .fabric_rx(tx_dat), .fabric_rx_valid(tx_dat_v), .vip_rx(chi.sn_if[0].RXDATFLIT)
  );
  // The direct SN endpoint handles the no-snoop smoke. A real RSP from
  // RN-I here would require a home-node endpoint that accepts it.
  assign tx_rsp_crd = 1'b0;
  always @(posedge aclk) if (areset_n && tx_rsp_v && tx_rsp[42:38] != 0)
    $fatal(1, "Unexpected RN-I TXRSP on direct SN topology: %h", tx_rsp);

  initial begin
    python_axi = $test$plusargs("PYTHON_AXI");
    ace_mode = $test$plusargs("ACE_MODE");
    uvm_config_db#(virtual svt_axi_if)::set(null, "uvm_test_top.axi", "vif", axi);
    uvm_config_db#(virtual svt_chi_if)::set(null, "uvm_test_top.chi", "vif", chi);
    uvm_config_db#(virtual rni_control_if)::set(null, "uvm_test_top", "control", control);
    run_test("rni_vendor_test");
  end
`endif
endmodule
