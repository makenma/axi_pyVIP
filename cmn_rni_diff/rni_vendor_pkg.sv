`include "uvm_macros.svh"

interface rni_control_if(input bit go);
  bit vendor_done;
endinterface

package rni_vendor_pkg;
  import uvm_pkg::*;
  import svt_uvm_pkg::*;
  import svt_amba_uvm_pkg::*;
  import svt_chi_source_uvm_pkg::*;
  import svt_chi_sequence_uvm_pkg::*;
  import svt_axi_uvm_pkg::*;
  import svt_chi_uvm_pkg::*;

  class rni_axi_replay extends uvm_sequence #(svt_axi_master_transaction);
    `uvm_object_utils(rni_axi_replay)
    svt_axi_port_configuration cfg;
    bit ace;

    function new(string name="rni_axi_replay");
      super.new(name);
    endfunction

    task body();
      int fd, write_op, id_value, trace_value, user_value, domain_value;
      bit [47:0] address;
      bit [127:0] data_word;
      bit [15:0] byte_mask;
      string path;
      svt_axi_master_transaction txn;
      if (!$value$plusargs("STIMULUS=%s", path))
        `uvm_fatal("STIMULUS", "Missing STIMULUS path")
      fd = $fopen(path, "r");
      if (fd == 0)
        `uvm_fatal("STIMULUS", $sformatf("Cannot open %s", path))
      while ($fscanf(fd, "%d %h %h %h %h %d %d %h\n",
                     write_op, id_value, address, data_word, byte_mask,
                     domain_value, trace_value, user_value) == 8) begin
        txn = svt_axi_master_transaction::type_id::create("request");
        txn.port_cfg = cfg;
        start_item(txn);
        if (!txn.randomize() with {
          xact_type == (ace ? svt_axi_transaction::COHERENT :
                        (write_op ? svt_axi_transaction::WRITE : svt_axi_transaction::READ));
          if (ace) {
            coherent_xact_type == (write_op ? svt_axi_transaction::WRITENOSNOOP :
                                            svt_axi_transaction::READNOSNOOP);
            int'(domain_type) == domain_value;
          }
          id == id_value;
          addr == address;
          burst_length == 1;
          burst_size == svt_axi_transaction::BURST_SIZE_128BIT;
          burst_type == svt_axi_transaction::INCR;
          cache_type == 0;
          int'(prot_type) == 0;
          qos == 0;
          atomic_type == svt_axi_transaction::NORMAL;
          addr_user == user_value;
          trace_tag == trace_value;
          foreach (data[i]) data[i] == data_word;
          foreach (wstrb[i]) wstrb[i] == byte_mask;
          foreach (data_user[i]) data_user[i] == 0;
          data_trace_tag == 0;
        })
          `uvm_fatal("STIMULUS", $sformatf("AXI transaction %0h failed randomization", address))
        finish_item(txn);
        get_response(rsp);
      end
      if (!$feof(fd))
        `uvm_fatal("STIMULUS", "Malformed replay record")
      $fclose(fd);
    endtask
  endclass

  class rni_vendor_test extends uvm_test;
    `uvm_component_utils(rni_vendor_test)
    svt_chi_system_env chi;
    svt_axi_system_env axi;
    svt_axi_system_configuration axi_cfg;
    bit ace, python_axi;
    virtual rni_control_if control;

    function new(string name, uvm_component parent);
      super.new(name, parent);
    endfunction

    function void build_phase(uvm_phase phase);
      svt_chi_system_configuration chi_cfg = new("chi_cfg");
      svt_chi_node_configuration sn;
      svt_axi_port_configuration master;
      super.build_phase(phase);
      ace = $test$plusargs("ACE_MODE");
      python_axi = $test$plusargs("PYTHON_AXI");

      chi_cfg.create_sub_cfgs(0, 1, 0, 0);
      chi_cfg.num_hn = 0;
      chi_cfg.system_monitor_enable = 0;
      sn = chi_cfg.sn_cfg[0];
      sn.chi_interface_type = svt_chi_node_configuration::SN_F;
      sn.node_id = 2;
      sn.chi_spec_revision = svt_chi_node_configuration::ISSUE_E;
      sn.flit_data_width = 256;
      sn.req_flit_rsvdc_width = 4;
      sn.dat_flit_rsvdc_width = 4;
      sn.enable_mpam = 1;
      sn.poison_enable = 1;
      sn.rx_req_vc_flit_buffer_size[0] = 4;
      sn.rx_dat_vc_flit_buffer_size[0] = 4;
      sn.rx_ccf_wrap_order_enable = svt_chi_node_configuration::CCF_WRAP_ORDER_FALSE;
      sn.ll_protocol_checks_enable = 1;
      sn.pl_protocol_checks_enable = 1;
      sn.tx_link_deactivation_time = -1;
      uvm_config_db#(svt_chi_system_configuration)::set(this, "chi", "cfg", chi_cfg);
      uvm_config_db#(uvm_object_wrapper)::set(this, "chi.sn[0].sn_xact_seqr.run_phase",
          "default_sequence", svt_chi_sn_transaction_memory_sequence::type_id::get());
      chi = svt_chi_system_env::type_id::create("chi", this);

      if (!python_axi) begin
        if (!uvm_config_db#(virtual rni_control_if)::get(this, "", "control", control))
          `uvm_fatal("CONTROL", "Replay control interface is missing")
        axi_cfg = new("axi_cfg");
        axi_cfg.create_sub_cfgs(1, 0);
        axi_cfg.system_monitor_enable = 0;
        master = axi_cfg.master_cfg[0];
        master.is_active = 1;
        master.axi_interface_type = ace ? svt_axi_port_configuration::ACE_LITE :
                                         svt_axi_port_configuration::AXI4;
        master.ace_version = svt_axi_port_configuration::ACE_VERSION_2_0;
        master.id_width = 8;
        master.addr_width = 48;
        master.data_width = 128;
        master.protocol_checks_enable = 1;
        master.addr_user_width = 4;
        master.data_user_width = 1;
        master.resp_user_width = 4;
        master.awuser_enable = 1;
        master.aruser_enable = 1;
        master.wuser_enable = 1;
        master.buser_enable = 1;
        master.ruser_enable = 1;
        master.trace_tag_enable = ace;
        uvm_config_db#(svt_axi_system_configuration)::set(this, "axi", "cfg", axi_cfg);
        axi = svt_axi_system_env::type_id::create("axi", this);
      end
    endfunction

    task run_phase(uvm_phase phase);
      rni_axi_replay replay;
      phase.raise_objection(this);
      if (!python_axi) begin
        replay = rni_axi_replay::type_id::create("replay");
        replay.cfg = axi_cfg.master_cfg[0];
        replay.ace = ace;
        wait (control.go);
        replay.start(axi.master[0].sequencer);
        control.vendor_done = 1;
      end
      // The cocotb harness owns end-of-test and enforces a bounded timeout.
      wait (0);
    endtask
  endclass
endpackage
