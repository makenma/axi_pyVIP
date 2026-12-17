// tvip-axi 与 pyvip_axi 的双端仿真对比：SV 侧 test/sequence
// 配置与场景与 tb/compare_sv.py 一一对应
`ifndef TB_AXI_COMPARE_PKG_SV
`define TB_AXI_COMPARE_PKG_SV
package tb_axi_compare_pkg;
  import  uvm_pkg::*;
  import  tue_pkg::*;
  import  tvip_axi_types_pkg::*;
  import  tvip_axi_pkg::*;

  class tb_axi_compare_configuration extends tue_configuration;
    `uvm_object_utils(tb_axi_compare_configuration)
    function new(string name = "tb_axi_compare_configuration");
      super.new(name);
    endfunction
  endclass

  class tb_axi_compare_test extends tue_test #(
    .CONFIGURATION  (tb_axi_compare_configuration )
  );
    tvip_axi_master_agent     master_agent;
    tvip_axi_master_sequencer master_sequencer;
    tvip_axi_slave_agent      slave_agent;
    tvip_axi_slave_sequencer  slave_sequencer;
    tvip_axi_vif              vif[2];

    function new(string name = "tb_axi_compare_test", uvm_component parent = null);
      super.new(name, parent);
    endfunction

    function tvip_axi_configuration create_axi_cfg(tvip_axi_vif vif);
      tvip_axi_configuration  axi_cfg;
      axi_cfg = tvip_axi_configuration::type_id::create("axi_cfg");
      axi_cfg.vif                       = vif;
      axi_cfg.protocol                  = TVIP_AXI4;
      axi_cfg.id_width                  = 4;
      axi_cfg.address_width             = 32;
      axi_cfg.data_width                = 64;
      axi_cfg.strobe_width              = 8;
      axi_cfg.max_burst_length          = 16;
      axi_cfg.qos_range[0]              = 0;
      axi_cfg.qos_range[1]              = 0;
      axi_cfg.response_ordering         = TVIP_AXI_IN_ORDER;
      axi_cfg.outstanding_responses     = 0;
      axi_cfg.enable_response_interleaving  = 0;
      axi_cfg.min_interleave_size       = 0;
      axi_cfg.max_interleave_size       = 0;
      axi_cfg.response_weight_okay      = 1;
      axi_cfg.response_weight_exokay    = 0;
      axi_cfg.response_weight_slave_error   = 0;
      axi_cfg.response_weight_decode_error  = 0;
      // 所有延迟固定为 0（与 Python 侧 DelayConfig 默认一致）
      axi_cfg.default_awready           = 1;
      axi_cfg.default_wready            = 1;
      axi_cfg.default_bready            = 1;
      axi_cfg.default_arready           = 1;
      axi_cfg.default_rready            = 1;
      axi_cfg.reset_by_agent            = 0;
      return axi_cfg;
    endfunction

    function void build_phase(uvm_phase phase);
      tvip_axi_vif  vif[2];
      super.build_phase(phase);
      void'(uvm_config_db #(tvip_axi_vif)::get(null, "", "vif[0]", vif[0]));
      void'(uvm_config_db #(tvip_axi_vif)::get(null, "", "vif[1]", vif[1]));
      this.vif  = vif;

      master_agent  = tvip_axi_master_agent::type_id::create("master_agent", this);
      master_agent.set_configuration(create_axi_cfg(vif[0]));

      slave_agent = tvip_axi_slave_agent::type_id::create("slave_agent", this);
      slave_agent.set_configuration(create_axi_cfg(vif[1]));
    endfunction

    function void connect_phase(uvm_phase phase);
      super.connect_phase(phase);
      master_sequencer  = master_agent.sequencer;
      slave_sequencer   = slave_agent.sequencer;
    endfunction

    function void end_of_elaboration_phase(uvm_phase phase);
      super.end_of_elaboration_phase(phase);
      uvm_config_db #(uvm_object_wrapper)::set(
        slave_sequencer, "run_phase", "default_sequence",
        tvip_axi_slave_default_sequence::type_id::get()
      );
    endfunction

    task run_phase(uvm_phase phase);
      tvip_axi_master_write_sequence write_sequence;
      tvip_axi_master_read_sequence  read_sequence;

      phase.raise_objection(this);

      // W1: id=1 addr=0x1000 len=4 size=8 INCR
      write_sequence  = tvip_axi_master_write_sequence::type_id::create("w1");
      write_sequence.access_type = TVIP_AXI_WRITE_ACCESS;
      write_sequence.id      = 1;
      write_sequence.address = 32'h0000_1000;
      write_sequence.burst_length  = 4;
      write_sequence.burst_size    = 8;
      write_sequence.burst_type    = TVIP_AXI_INCREMENTING_BURST;
      write_sequence.data          = '{64'h1111111111111111, 64'h2222222222222222,
                                       64'h3333333333333333, 64'h4444444444444444};
      write_sequence.strobe        = '{8'hff, 8'hff, 8'hff, 8'hff};
      write_sequence.start_delay   = 0;
      write_sequence.write_data_delay   = '{0, 0, 0, 0};
      write_sequence.response_ready_delay = '{0};
      write_sequence.start(master_sequencer);

      // W2: id=2 addr=0x2fc0 len=2 size=8 INCR
      write_sequence  = tvip_axi_master_write_sequence::type_id::create("w2");
      write_sequence.access_type = TVIP_AXI_WRITE_ACCESS;
      write_sequence.id      = 2;
      write_sequence.address = 32'h0000_2fc0;
      write_sequence.burst_length  = 2;
      write_sequence.burst_size    = 8;
      write_sequence.burst_type    = TVIP_AXI_INCREMENTING_BURST;
      write_sequence.data          = '{64'haa55aa55aa55aa55, 64'h55aa55aa55aa55aa};
      write_sequence.strobe        = '{8'hff, 8'hff};
      write_sequence.start_delay   = 0;
      write_sequence.write_data_delay   = '{0, 0};
      write_sequence.response_ready_delay = '{0};
      write_sequence.start(master_sequencer);

      // R1: id=3 addr=0x1000 len=4 size=8 INCR
      read_sequence = tvip_axi_master_read_sequence::type_id::create("r1");
      read_sequence.access_type = TVIP_AXI_READ_ACCESS;
      read_sequence.id      = 3;
      read_sequence.address = 32'h0000_1000;
      read_sequence.burst_length  = 4;
      read_sequence.burst_size    = 8;
      read_sequence.burst_type    = TVIP_AXI_INCREMENTING_BURST;
      read_sequence.start_delay   = 0;
      read_sequence.response_ready_delay = '{0, 0, 0, 0};
      `uvm_info("CMP", $sformatf("r1 access_type=%s", read_sequence.access_type.name()), UVM_NONE)
      read_sequence.start(master_sequencer);

      // R2: id=1 addr=0x2fc0 len=2 size=8 INCR
      read_sequence = tvip_axi_master_read_sequence::type_id::create("r2");
      read_sequence.access_type = TVIP_AXI_READ_ACCESS;
      read_sequence.id      = 1;
      read_sequence.address = 32'h0000_2fc0;
      read_sequence.burst_length  = 2;
      read_sequence.burst_size    = 8;
      read_sequence.burst_type    = TVIP_AXI_INCREMENTING_BURST;
      read_sequence.start_delay   = 0;
      read_sequence.response_ready_delay = '{0, 0};
      read_sequence.start(master_sequencer);

      // W3: id=0 addr=0x3000 len=1 size=8
      write_sequence  = tvip_axi_master_write_sequence::type_id::create("w3");
      write_sequence.access_type = TVIP_AXI_WRITE_ACCESS;
      write_sequence.id      = 0;
      write_sequence.address = 32'h0000_3000;
      write_sequence.burst_length  = 1;
      write_sequence.burst_size    = 8;
      write_sequence.burst_type    = TVIP_AXI_INCREMENTING_BURST;
      write_sequence.data          = '{64'hdeadbeefcafef00d};
      write_sequence.strobe        = '{8'hff};
      write_sequence.start_delay   = 0;
      write_sequence.write_data_delay   = '{0};
      write_sequence.response_ready_delay = '{0};
      write_sequence.start(master_sequencer);

      // R3: id=2 addr=0x3000 len=1 size=8
      read_sequence = tvip_axi_master_read_sequence::type_id::create("r3");
      read_sequence.access_type = TVIP_AXI_READ_ACCESS;
      read_sequence.id      = 2;
      read_sequence.address = 32'h0000_3000;
      read_sequence.burst_length  = 1;
      read_sequence.burst_size    = 8;
      read_sequence.burst_type    = TVIP_AXI_INCREMENTING_BURST;
      read_sequence.start_delay   = 0;
      read_sequence.response_ready_delay = '{0};
      read_sequence.start(master_sequencer);

      repeat (10) @(posedge vif[0].aclk);
      phase.drop_objection(this);
    endtask

    `uvm_component_utils(tb_axi_compare_test)
  endclass
endpackage
`endif
