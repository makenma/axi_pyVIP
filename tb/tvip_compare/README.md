# 恢复 tvip-axi 对比环境

这里保存了本地 `tvip-axi/compare/` 的四个文件。上游仓库不包含这些文件。
在全新检出的 `axi_pyVIP` 根目录执行以下命令。已有本地对比环境时可跳过恢复步骤。

```bash
git clone https://github.com/taichi-ishitani/tvip-axi.git tvip-axi
git -C tvip-axi checkout --detach cd53d9275610438a1960e967b4b896c816d61ce6
(cd tvip-axi && ./setup_submodules.sh)
mkdir tvip-axi/compare
cp -p tb/tvip_compare/compile.f tb/tvip_compare/run_vcs.sh tb/tvip_compare/*.sv tvip-axi/compare/
```

按 `run_vcs.sh` 的说明配置 VCS 和 UVM。然后在 `axi_pyVIP` 根目录运行对比。

```bash
./tvip-axi/compare/run_vcs.sh
python3 tb/run_compare.py tvip-axi/compare/work/sv_events.log
```

Git 忽略独立的 `tvip-axi/` 仓库。修改其中的对比源码后，请同步更新本目录的对应文件。
