#!/bin/bash -f
# 双端对比的 SV 侧编译/运行脚本（VCS）
#
# 前提：
#   1. 已执行 tvip-axi/setup_submodules.sh（克隆 tue / tvip-common）
#   2. VCS 自带 UVM 的 DPI 源码含智能引号，新版 g++ 编译失败时，
#      把 UVM 目录拷到本地修复后用 $UVM_LOCAL 替代：
#        cp -r $VCS_HOME/etc/uvm-1.2 /tmp/uvm-1.2
#        python3 -c "p='/tmp/uvm-1.2/dpi/uvm_hdl_vcs.c';s=open(p,encoding='utf-8').read();open(p,'w',encoding='utf-8').write(s.replace('\u201c','\"').replace('\u201d','\"').replace('\u2018',\"'\").replace('\u2019',\"'\"))"
#   3. UVM_NO_DPI 用于绕开 DPI 编译（本 VIP 对比场景不需要 backdoor）

set -e
TVIP_AXI_HOME="$(cd "$(dirname "$0")/.." && pwd)"
export TVIP_AXI_HOME
export TUE_HOME=${TUE_HOME:-$TVIP_AXI_HOME/tue}
export TVIP_COMMON_HOME=${TVIP_COMMON_HOME:-$TVIP_AXI_HOME/tvip-common}
UVM_LOCAL=${UVM_LOCAL:-/tmp/uvm-1.2}
VCS=${VCS:-vcs}
WORK=$TVIP_AXI_HOME/compare/work
mkdir -p $WORK
cd $WORK

$VCS -full64 -lca -sverilog -timescale=1ns/1ps \
  +incdir+$UVM_LOCAL+$UVM_LOCAL/include \
  +define+UVM_NO_DEPRECATED+UVM_OBJECT_MUST_HAVE_CONSTRUCTOR+UVM_NO_DPI \
  -top tb_axi_compare_top -l compile.log \
  $UVM_LOCAL/uvm_pkg.sv \
  -f $TUE_HOME/compile.f -f $TVIP_COMMON_HOME/compile.f \
  -f $TVIP_AXI_HOME/compile.f -f $TVIP_AXI_HOME/compare/compile.f \
  $TVIP_AXI_HOME/compare/tb_axi_compare_top.sv \
  -o simv_cmp -Mdir=csrc_cmp

./simv_cmp -l simv_cmp.log +ntb_random_seed=1
grep EVT simv_cmp.log | tee sv_events.log
echo "SV 事件日志: $WORK/sv_events.log"
