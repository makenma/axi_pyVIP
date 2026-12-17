# pyvip_axi — 基于 pyuvm + cocotb 的 AXI4/AXI4-Lite/ACE-Lite VIP

`pyvip_axi` 参照 [tvip-axi](https://github.com/taichi-ishitani/tvip-axi)（SystemVerilog UVM AXI VIP）
的架构，用 **pyuvm 5.x + cocotb 2.x** 实现的 AXI VIP，供 Python 验证环境直接调用。

## 特性

* master / slave agent（active/passive）
* AXI4、AXI4-Lite 和 ACE-Lite 五通道主端请求
* 参数化宽度：ID / 地址 / 数据
* 延迟注入（对应 tvip 的 delay 机制，按权重随机）
    * 请求起始延迟、写数据间隔、响应起始/间隔延迟
    * 各通道 ready 延迟（AW/W/B/AR/R，支持 default ready 电平两种风格）
* 响应排序：in-order / out-of-order（按 id 队列随机调度）
* read interleave（响应交织）与 outstanding 响应数限制
* slave 端字节级后备存储：写后回读数据一致
* 写数据先于写地址（wvalid preceding awvalid）的监视与重组
* monitor 输出 address/request/response/item 四类 analysis 端口
* 主端、从端和 passive agent 默认运行引脚级协议检查
* 中途复位：driver/monitor 自动清理状态并恢复

## 目录

```
pyvip_axi/            VIP 包本体
  types.py            枚举与编解码（对应 tvip_axi_types_pkg）
  bus.py              AxiBus 信号映射（对应 tvip_axi_if，扁平化信号名）
  config.py           AxiConfig / DelayConfig（对应 tvip_axi_configuration）
  item.py             AxiItem / PayloadStore（对应 tvip_axi_item）
  memory.py           AxiMemory 字节级后备存储（对应 tvip_axi_memory）
  monitor.py          AxiMonitor（对应 tvip_axi_monitor_base）
  checker.py          AxiProtocolChecker（引脚级协议检查）
  master_driver.py    AxiMasterDriver（对应 tvip_axi_master_driver）
  slave_driver.py     AxiSlaveDriver（对应 tvip_axi_slave_driver）
  sequencer.py        master/slave sequencer（slave 侧 reactive）
  sequences.py        常用序列（对应 master access/write/read、slave default）
  agent.py            AxiMasterAgent / AxiSlaveAgent
tb/                   自测环境（对应 tvip-axi 的 sample env）
  axi_vip_top.sv      顶层：master 侧与 slave 侧信号 + 可选寄存切片桥
  test_axi.py         4 个正向 pyuvm 测试
  test_axi_checker.py 错误响应注入和协议诊断
  run_tests.py        cocotb_tools runner 入口
```

## 依赖

* Python >= 3.10
* pyuvm >= 5.0
* cocotb >= 2.0（及 cocotb_tools）
* 仿真器：Verilator（已验证 5.048）/ Icarus Verilog 等 cocotb 支持的仿真器

## 快速开始

```bash
python3 tb/run_tests.py verilator        # 跑正向和协议故障注入自测
PYVIP_AXI_SEED=123 python3 tb/run_tests.py verilator
```

## 在自己的环境里使用

### 1. 准备 DUT 顶层

VIP 通过**扁平化的信号名**访问总线（cocotb 不能直接访问 SV interface）。
把 `AxiBus.from_entity()` 指向你的 DUT，`prefix` 是信号名前缀：

```python
from pyvip_axi import AxiBus

bus = AxiBus.from_entity(dut, prefix="m_axi_")   # m_axi_awvalid, m_axi_wdata, ...
```

要求存在 `aclk` / `areset_n`（名字可通过 `clock_name=` / `reset_name=` 改）。
信号集与 tvip_axi_if 相同；没有的信号（如 Lite DUT 无 `awid`）允许缺失，
驱动/监视器会自动跳过。也可以用 `AxiBus(aclk, areset_n, {"awvalid": dut.some_sig, ...})`
显式指定映射。

### 2. 搭 uvm 环境

```python
import cocotb
import pyuvm
from pyuvm import uvm_test, uvm_env
from pyvip_axi import (
    AxiConfig, AxiBus, AxiMasterAgent, AxiSlaveAgent, AxiOrderingMode,
    AxiSlaveDefaultSequence, AxiMasterWriteSequence, AxiMasterReadSequence,
)

class MyEnv(uvm_env):
    def build_phase(self):
        m_cfg = AxiConfig.axi4(id_width=4, address_width=32, data_width=64,
                               max_burst_length=16)
        s_cfg = AxiConfig.axi4(id_width=4, address_width=32, data_width=64,
                               response_ordering=AxiOrderingMode.OUT_OF_ORDER)
        self.master = AxiMasterAgent("master", self, cfg=m_cfg,
                                     bus=AxiBus.from_entity(cocotb.top, "m_axi_"))
        self.slave = AxiSlaveAgent("slave", self, cfg=s_cfg,
                                   bus=AxiBus.from_entity(cocotb.top, "s_axi_"))

    def connect_phase(self):
        # 可选：把 monitor 的 item 流接到 scoreboard
        self.master.item_port.connect(self.scoreboard.analysis_export)

@pyuvm.test(timeout_time=100, timeout_unit="us")
class MyTest(uvm_test):
    def build_phase(self):
        self.env = MyEnv("env", self)

    async def run_phase(self):
        self.raise_objection()
        dut = cocotb.top
        clock = Clock(dut.aclk, 10, unit="ns")
        clock.start()
        dut.areset_n.value = 0
        await ClockCycles(dut.aclk, 8)
        dut.areset_n.value = 1

        # 启动 slave 默认序列（持续响应总线请求）
        cocotb.start_soon(
            AxiSlaveDefaultSequence("slave_default").start(self.env.slave.sequencer)
        )

        seqr = self.env.master.sequencer
        w = AxiMasterWriteSequence("w0", cfg=self.env.master.cfg,
                                   address=0x1000, data=[0xdead_beef_dead_beef],
                                   strobe=[0xFF])
        await w.start(seqr)
        r = AxiMasterReadSequence("r0", cfg=self.env.master.cfg, address=0x1000)
        await r.start(seqr)
        assert r.data == [0xdead_beef_dead_beef]

        self.drop_objection()
```

### 3. 常用 API

**序列**（都通过 `await seq.start(sequencer)` 启动）：

| 序列 | 用途 |
| --- | --- |
| `AxiMasterWriteSequence` / `AxiMasterReadSequence` | 单次写/读，构造参数指定字段，未指定的按 cfg 随机 |
| `AxiMasterAccessSequence` | 通用访问（access_type 可选） |
| `AxiItemSequence` | 发送一个手工构造的 item（精细控制延迟等） |
| `AxiSlaveDefaultSequence` | slave 持续响应（可继承并覆盖 `get_*_delay`/`get_response_status` 等钩子） |

序列结果：`seq.response`（响应码列表）、`seq.data`（读数据）、`seq.request_item`。

**item 级控制**：构造 `AxiMasterItem(name, cfg)` 后直接设置字段（`start_delay`、
`write_data_delay[]`、`response_ready_delay[]`…），用 `AxiItemSequence` 发送，
再 `await item.wait_for_done()`。未手工设置的字段可用 `item.randomize(**overrides)`
按 cfg 随机填充（overrides 先应用，其余随机）。

**配置项**（`AxiConfig`）：

| 字段 | 说明 |
| --- | --- |
| `protocol` | `AxiProtocol.AXI4` / `AXI4LITE` / `ACE_LITE` |
| `id_width` / `address_width` / `data_width` / `max_burst_length` | 宽度与突发限制 |
| `response_ordering` | `IN_ORDER` / `OUT_OF_ORDER`（slave 响应调度） |
| `outstanding_responses` | slave 同时在发的响应数上限（0=不限） |
| `enable_response_interleaving` + `min/max_interleave_size` | 读响应交织 |
| `response_weight_*` | OKAY/EXOKAY/SLVERR/DECERR 随机权重 |
| `request_start_delay` 等 | 各类延迟的 `DelayConfig` |
| `default_awready` 等 + `*_ready_delay` | 各通道 ready 电平风格与延迟 |

`DelayConfig(min, max, no_delay_weight, min_delay_weight, mid_delay_weight, max_delay_weight)`
按权重抽取 0 / min / [min,max] 均匀 / max，与 tvip 的 delay 语义一致。

**monitor 端口**：`address_item_port`（地址握手完成）、`request_item_port`
（请求全部完成）、`response_item_port` / `item_port`（响应完成）、
`request_begin_item_port`（地址 valid 出现，reactive slave 用）。

## 协议检查

`agent.checker` 在时钟传输沿独立采样 AW、W、B、AR、R，使用真实握手记录
每个 ID 已接受的请求。读写分别维护每 ID 的 FIFO，记录地址、burst 属性和已握手拍数。
AXI4 的 W 通道没有 ID，checker 按 AW 接受顺序配对 W，也会缓存先到的 W 拍。
BVALID 和每拍 RVALID 首次出现时检查队首并固定匹配关系。背压期间保留匹配，
只有 B 握手或带 RLAST 的 R 握手才会出队。提前出现的响应在整个等待期间都保持未匹配。

- B/R 无匹配的已接受请求、B 在 WLAST 握手前出现、RLAST 提前或缺失。
- 五个通道在背压期间的 VALID 和有效载荷稳定性，包括已绑定的 USER 和 TRACE。
- 四态仿真中的 X/Z、AXI4/Lite 响应编码、普通请求收到 EXOKAY。
- burst 类型、宽度、WRAP 对齐、4 KB 边界、WLAST 和 WSTRB 字节通道。
- 支持 W 先于 AW、不同 ID 的乱序与读交织，以及 ACE-Lite 单拍无数据读响应。
  ACE5-Lite 三位 RRESP 按 Prefetch 扩展检查，允许符合条件的 `PREFETCHED=0b100`。

违规会写入仿真日志和 `checker.violations`，也可通过 `checker.violation_port` 订阅。
每条违规含规则名、通道、周期、仿真时间和触发值。默认继续采样，便于一次收集多条错误。
配置 `protocol_checks_fail=True` 会在 pyuvm check phase 把已报告的错误升级为测试失败。
需要确认无悬挂请求时，在等待正常流量排空后调用
`agent.checker.assert_clean(require_idle=True)`。`protocol_checks_enable=False`
可关闭 agent 自带的 checker。

CMN RNI 回归要求 AXI checker 无错误且请求全部完成。协议检查负责响应时序与合法性，
现有 scoreboard 和差分 trace 继续核对返回数据及 AXI 到 CHI 的语义映射。

## ACE-Lite 与 CMN-700 RN-I

对带 ACE-Lite sideband 的 DUT，用 `AxiConfig.ace_lite(...)` 建立 master。
读写序列及 item 可设置 `domain`（`AxiDomain`）、`snoop`（读写各自的
AxSNOOP 编码）、`lock`、`bar`、`addr_user`、`addr_trace`。
写数据的 `data_user`、`data_trace` 是按拍列表。总线采用对应的
`awdomain`、`arsnoop`、`awuser`、`artrace`、`wuser`、`wtrace` 等扁平信号。
未绑定的可选 sideband 可保留默认值，显式发出的非零值需要有效信号及足够位宽。

序列和 monitor item 用 `response_raw` 保留完整的 B/R 响应值，
用 `response_user`、`response_trace` 保留每拍返回字段。
原有的 `response` 仍为低两位的 `AxiResponse` 列表。

[CMN RN-I 差分环境](cmn_rni_diff/README.md) 使用真实 CMN-700 RN-I 和 Synopsys
AMBA VIP 对比两种 Python 主端模式的请求和返回。

## 与 tvip-axi 的对应/差异

* 时序模型一致：`RisingEdge` 后驱动、`ReadOnly` 区采样；valid 与 ready 同周期
  为 1 时，本拍在下一个时钟沿完成（等价 SV clocking block 的 #1step 采样）。
* 没有 constraint solver：随机化通过 `item.randomize()/randomize_response()`
  实现，直接按配置抽取；不支持 inline constraint。
* ready 延迟的计数单位为"检测到 valid 后的时钟周期数"，与 SV 版本可能相差
  一个周期（clocking block 语义差异），不影响协议正确性。
* RAL adapter / predictor 未移植（pyuvm 的 reg 模块尚在演进）。

## 与 tvip-axi 的双仿真对比

`tvip-axi/compare/`（SV/VCS 侧）与 `tb/compare_sv.py`（Python/Verilator 侧）
实现了**完全相同的定向场景**（固定延迟、固定数据的 3 写 3 读，AXI4
64bit、IN_ORDER、全 0 延迟），两侧都用独立于 VIP 的裸总线 monitor 打印
五通道握手事件，用 `tb/compare_events.py` 对比：

* **事务序列与 payload 100% 一致**：23 条事件的通道顺序、id/addr/len/size/
  burst/data/strobe/resp/last 全部相同（含写后回读数据一致）。
* **节拍差异（已知、协议合法）**：cocotb 的 pending-write 可见性与 ReadOnly
  确认使 Python 侧每个"请求→响应"往返比 SV 多约 2 拍（响应驱动与请求完成
  在同一仿真时间步，但 RTL 侧晚 1-2 拍看到）；这是 cocotb BFM 的固有节拍，
  对 DUT 验证无影响。

复现方法（需要 VCS 与 tvip 子模块）：

```bash
cd tvip-axi && ./setup_submodules.sh        # 克隆 tue / tvip-common
./compare/run_vcs.sh                         # SV 侧 -> compare/work/sv_events.log
python3 tb/run_compare.py                    # Python 侧 -> build/verilator/py_events.log
python3 tb/compare_events.py tvip-axi/compare/work/sv_events.log build/verilator/py_events.log
```

仓库内附参考日志：`tb/sv_events.log.ref` / `tb/py_events.log.ref`。

对比过程中还发现并修复了一个移植 bug：`item.randomize(id=...)` 的显式
id 曾被清零（`tb/sv_events.log.ref` 中 SV 侧 id 序列 1/2/3/0/1/2 与
Python 侧最终一致）。

## 自测覆盖

`tb/test_axi.py`（Verilator + 20 个随机种子全部通过）：

1. `AxiWriteReadTest` — 定向读写 + item 级延迟控制（写数据间隔、bready 延迟）
2. `AxiDelayOooTest` — 全链路随机延迟、out-of-order、read interleave、
   outstanding 限制、寄存切片桥（reg_slice_en=1）、48 个并发随机突发回读比对
3. `AxiLiteTest` — AXI4-Lite 定向 + 随机部分 strobe
4. `AxiResetTest` — 传输中复位后恢复收发

## License

Apache-2.0（与 tvip-axi 一致）
