# CMN-700 RN-I 差分

测试使用 CMN-700 安装包的 `por_rni` RTL，启用 AXI S0，AXI 数据宽度 128 bit，CHI Issue E 数据宽度 256 bit。测试平台把 RN-I 的 CHI REQ、RSP、DAT、PEND、link activation 和 credit 接到 Synopsys CHI 对端。两轮 VCS 仿真使用同一构建、同一激励和同一 CHI 对端，AXI 主端分别使用 Synopsys AMBA VIP 和 `pyvip_axi`。

```bash
python3 cmn_rni_diff/run.py --work build/rni_campaign_01
python3 cmn_rni_diff/run.py --mode axi4 --backend vendor --work build/rni_vendor_smoke
```

需要 VCS、Synopsys AMBA SVT T-2022.06、CMN-700 RTL、cocotb 和 pyuvm。可用 `--cmn-root`、`--vip-root` 指定安装路径。脚本引用相邻 `chi_pyVIP` 的 CHI flit 编解码和 `hnf_ut` 的 CHI-E VIP 宽度配置、DAT 适配器。每次运行用一个新目录，里面有同源激励、构建日志、每个后端的 `run.log`、边界 `trace.json` 和逐模式差分日志。

检查器同时核对 AXI 地址、ID、WSTRB、写后回读、原始响应及 sideband，并比较 RNI 发出和接收的 CHI flit 字段。比较保留各通道内部顺序，AW 和 W 的相对节拍可因主端而异。两套主端都用 `AxiProtocolChecker` 检查 RNI 的 AXI 引脚，且通过条件包括无违规和全部请求完成。违规同时保存在 `trace.json` 的 `axi_protocol_violations` 中。

原厂差分的首轮用例是 AXI4 和 ACE-Lite 单拍写后回读。ACE-Lite 用例包含 DOMAIN、USER、TRACE，直连 Synopsys SN-F 验证无 snoop 路径。

## Python 独立复跑

```bash
python3 cmn_rni_diff/run.py --sim verilator --work build/rni_python_01
```

此入口使用同一份真实 RNI RTL。AXI4 和 ACE-Lite 普通读写使用 `chi_pyVIP` SN 对端。
`coherent` 用例使用无其他缓存节点的 `chi_pyVIP` HN 对端，核对 Inner Shareable
的四拍 `ARSNOOP=4` 读、CHI `ReadOnceCleanInvalid` 请求、两拍 CHI 数据和四拍 AXI
回读。每个用例单独保存 `run.log` 和 `trace.json`。VCS 原厂差分的结果单独统计。
