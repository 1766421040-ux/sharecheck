# 离线复算与接入

## 最短路径

在解压后的 ShareCheck 根目录运行。系统 `python3` 若低于 3.10，`run.py` 会依次寻找 PATH 中的 Python 3.14、3.13、3.12、3.11、3.10 和 python3，并要求能导入 `sqlite3`。直接使用模块和 `tools/` 脚本时，请把下文的 `python3.13` 换成本机可用的 Python 3.10 或更新版本。主评分存档使用 Python 3.12.16 与 SQLite 3.55.0，另在 Python 3.13.9 与 SQLite 3.51.0 核对。

```sh
python3 run.py replay
python3 run.py replay --full
```

第一条核对主代码与开发集摘要、所有快照、手写清单、单元测试、压力题、补充见证和逐项判分。第二条包含第一条，还在临时目录重做逐篇响应、单篇数据库、预算扫描、确定性对照、锚点计划、模型原文提取和页面。遇到差异会以非零退出码停止。两条命令均不需要联网，也不会重新运行推理。

冻结清单记录的是主实验前的文件。后续新增的文案、打包配置、`run.py`、报告校验、额外测试、确定性对照、模型和界面没有写回这份清单。校验依赖本地代码和文件，未提供远端时间证明。`--full` 会重算所有随附度量记录，对文本型错误消息或页面也做严格比对。不同 SQLite 版本可能改变查询执行和诊断文字，出现此类差异应保留原报告并在另一目录另存重算结果。

外接回调复核时发现，若候选始终多返回一个恒零组，曾经只有完整分块路径把它误报为数值前提冲突。后续修订将输出键差异单独报告，保留对截距导致数值不一致的检查。该修订只涉及事后确定性附录，主评测的 SQL 权重行不允许分子为零。复算数据和见证不变，详见 [外接回归检查](../tests/test_external_groups.py)。

## 安装核心程序

源码模式已经可直接运行。若要安装成命令行程序，可在自己的虚拟环境中使用本地源码。离线构建环境需要已安装 `setuptools>=65` 以及构建 wheel 的支持。

```sh
python3.13 -m pip install --no-index --no-build-isolation --no-deps .
sharecheck demo
sharecheck clarify --split holdout-econ
python3.13 -m sharecheck.explain --policy link --sql-file examples/qwen-author.sql
python3.13 -m sharecheck.certificate --method blocks --policy author --sql-file examples/author.sql
```

安装包包含 `sharecheck`、四份精简快照和数据许可说明。示例 SQL、前端、试验记录和复算工具保留在源码目录。`sharecheck` 对应 `python3.13 -m sharecheck`，`python3 run.py certificate` 对应 `python3.13 -m sharecheck.certificate`。`replay` 是源码目录中的工具。`setup.cfg` 禁止构建器额外猜测命名空间数据包，数据文件由 `pyproject.toml` 显式列出。

## 分步复算

以下示例都使用新文件。遇到已存在的报告，改用新的输出路径，避免把旧记录覆盖掉。

```sh
python3.13 -B -m unittest discover -s tests
python3.13 -B -m sharecheck bench --split all --out runs/hand.json
python3.13 -B -m sharecheck verify --report runs/hand.json
python3.13 -B tools/check_basis.py --report runs/hand.json --out runs/basis.json
python3.13 -B tools/sweep.py --report runs/hand.json --out runs/sweep.json
python3.13 -B tools/individual.py --out runs/individual.json
python3.13 -B tools/pressure_demo.py --out runs/stress.json --artificial runs/two.json
python3.13 -B tools/deterministic.py --report runs/hand.json --out runs/blocks.json
python3.13 -B tools/deterministic.py --synthetic --out runs/cancellations.json
python3.13 -B tools/check_anchor.py --verify experiments/anchor.json
python3.13 -B tools/extract_work.py --split holdout-cs --work-id W4406591308 --out runs/one.json
```

`tools/check_basis.py` 和 `tools/sweep.py` 都可加 `--stress` 处理 `runs/stress.json`。按约定单篇任务不使用压力候选。单篇规则、再取样与数据许可见 [单篇协议](../experiments/supplement-individual.md) 和 [来源说明](../sharecheck/assets/SOURCES.md)。

冻结版 `tools/sweep.py` 只检查默认种子路径等局部条件，单独运行会信任输入报告中的行集合与状态。对自行提供的报告，先运行 `verify` 核对整份结果，再做扫描。统一复算入口和新增附录先根据原始候选、预定切片顺序、来源、种子和预算调用 [完整记录校验](../sharecheck/evidence.py)，先验分母不取自待验报告。删行、改序、篡改状态、见证、耗费和汇总数的检查见 [测试](../tests/test_evidence.py)。

## 复核外部候选

全部 16 条提取结果原样保存在 `examples/qwen.jsonl`，与 `model/evidence/candidates.jsonl` 一致。此处只重放已保存的响应。模型本身、MLX 运行环境不在包内。重新生成需要满足 [生成协议](../model/protocol.md) 的环境与权重。

```sh
python3.13 -B -m sharecheck bench --split all --candidates examples/qwen.jsonl --out runs/qwen.json
python3.13 -B -m sharecheck verify --candidates examples/qwen.jsonl --report runs/qwen.json
python3.13 -B tools/check_basis.py --report runs/qwen.json --candidates examples/qwen.jsonl --out runs/qwen-basis.json
python3.13 -B tools/sweep.py --report runs/qwen.json --candidates examples/qwen.jsonl --out runs/qwen-sweep.json
python3.13 -B tools/individual.py --candidates examples/qwen.jsonl --out runs/qwen-individual.json
python3.13 -B tools/deterministic.py --report runs/qwen.json --candidates examples/qwen.jsonl --out runs/qwen-blocks.json
python3.13 -B tools/explain_qwen.py --out-dir runs/diagnosis
```

首轮生成时，模型无法读取判分结果。接入新候选时，按 [SQL 约定](CONTRACT.md) 写一行一个候选的 JSONL，换掉上述 `--candidates` 和 `--out` 路径即可。

事后诊断的最后一条命令固定读取归档的首轮分数与候选，重建 `experiments/qwen-diagnosis.json`、`examples/qwen-author.sql` 和 `examples/qwen-one.json`。独立的 `repair/` 附录拥有自己的实验入口，未纳入本页的首轮复算。

## 重建独立页面

```sh
python3.13 -B -m sharecheck export --candidates examples/qwen.jsonl --out runs/showcase.json
python3.13 -B tools/export_supplement.py --out runs/supplement.json
python3.13 -B tools/build_showcase.py runs/showcase.json --supplement runs/supplement.json --posthoc experiments --model-run model --external-label 'Qwen3-14B · 4 bit' --out runs/showcase.html
```

`export` 会重新评估候选，页面生成器只对结果做一致性核对。可将 `runs/showcase.html` 与 `reports/showcase.html` 逐字节比较。单独重建手写展示时，去掉 `export` 的 `--candidates` 以及生成器的 `--model-run` 和 `--external-label`。
