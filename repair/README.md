# 多给一条反馈能帮模型改对 SQL 吗

**开发快照上，两组改稿都没有新增通过的查询。** 在[首轮](../model/README.md)未通过的 15 份初稿中，单纯要求自查的 A 组仍有 14 份未通过接口检查。收到具体反馈的 B 组有 3 份首次满足接口，但都分错了份额，另有 1 份原本可执行的查询改后被 SQLite 拒绝。算上保留的 1 份通过稿，能核对份额的查询从 A 的 2 份增至 B 的 4 份。详见[逐题结果与转移表](results.md)。

## 同一条查询为什么只在计算机快照通过

B 组的 `q3_example_link` 按署名位置和机构的关联对均分一份引用。它先用左连接保留作品，再根据 `institution_id != '__UNKNOWN__' OR pos IS NOT NULL` 筛选。某个署名缺少机构时，署名位置 `pos` 仍在，这一行能够保留。作品完全没有署名时，机构被填成未知，署名位置又为空，两项条件都不成立。这篇作品因此被删掉。按原要求，它应当把全部份额交给未知机构。

开发、计算机、经济、工程四份快照分别有 2、0、1、2 篇没有署名的论文。改稿分配不符的篇数也分别为 2、0、1、2。计算机快照恰好没有触发这个分支。由此可以说明该 SQL 在给定样本上的差异，不能把单个快照上的通过当成对任意输入都正确。

经济快照更容易误判。没有署名的 [W7253587036](https://openalex.org/W7253587036) 在快照中被引 0 次。即使漏掉它，各机构当前的引用总额也完全相同。模拟把它的引用数从 0 加到 1，未知机构应增加 1，查询增加 0。逐篇总量和机构归属集合也能发现遗漏。单篇模拟的作用在于说明哪个作品会让报表出现多大偏差。

对照这两份快照，可以把验收分成两步。SQLite 不再报错之后，还要根据原始口径核对逐篇份额。换数据时应专门保留无署名、署名缺机构、零引用三种边界。把三者混作一种缺失值，可能恰好漏掉模型写错的条件。

## 从同一份初稿出发

两支的原始请求、首稿和自查提示完全相同。自查提示用中英文告知首稿未通过，要求复核原始需求后重写。A 到此为止。B 多收到一段机器生成的 JSON。14 份来自开发快照的首个 SQLite 或输出接口错误，1 份来自开发快照中的单篇增量见证。首稿原本就通过的 `q3_english_full` 在两支均原样保留，不重复生成，不参与 15 对改稿的比较。

例如 `q3_english_author` 要求先按署名位置分，再把每个位置的份额分给各家机构。反馈中的 `W4392263700` 有 6 个署名位置，其中一个有 4 家机构。机构 `I19820366` 只出现在这个位置，因此每增加一次引用，应得 1/6 × 1/4 = 1/24。原稿给了 1/9。B 收到的补充信息只有署名结构、作品编号和各机构的增量差异。上述文字推导不在模型提示里。改稿把 DISTINCT 用在窗口函数中，SQLite 返回 `DISTINCT is not supported for window functions`。这是唯一一次单篇反馈，样本不足以估计这种反馈本身的平均效果。

本项是看到首轮四份快照的分数后，才设计并封存的追加实验。[协议](protocol.md)约定唯一的一次重写机会、配对次序和比较方式。[冻结清单](freeze.json)记录具体请求。生成时只向模型发送消息和解码参数，编号、分支标签和其他快照上的结果不在输入中。

2026-12-30 14:35:55 至 14:43:34 UTC，Qwen3-14B MLX 4 位模型在本机依次完成 30 次重写，全部自然结束。程序关闭网络，写入限于临时目录与生成证据目录。模型额外处理 19,972 个输入 token，生成 5,625 个 token，包含加载的整轮用时约 7 分 39 秒，权重核验另计。两支各有 15 次生成机会，B 额外使用了 544 个输入 token。

## 如何复核一条记录

在冻结清单中搜索 `b__q3_english_author`，可看到初稿和追加的反馈。[原始输出](evidence/raw.jsonl)记录完整渲染后的提示、回答、停止原因、token 数和时间。对照 [A 候选](evidence/candidates-a.jsonl)与 [B 候选](evidence/candidates-b.jsonl)时，两边的原始编号均为 `q3_english_author`，各自的 `request_id` 指向带有分支前缀的记录。原样保留的请求直接指向首轮记录。

[收据](evidence/receipt.json)列出 30 次生成和两份候选文件的摘要。两支打分互不借用对方的结果。程序核对编号、口径、快照、评分配置和每条 SQL 原文的摘要，确保首稿与改稿共 48 条候选、192 个判定没有缺项或错配。每份 SQL 在四个快照上各评一次，实际新增的模型调用只有 30 次。

## 不运行模型，也不执行 SQL

在本目录中运行以下命令。仅需 Python 3.10 以上及其标准库，默认从上一级的 `model/`、`experiments/` 和 `sharecheck/assets/` 获取首轮存档与快照。文件摘要用于检查是否有变化，无法单独证明生成时序或判分正确性。

```sh
python3 -I -B test_pair.py
python3 -I -B test_analyze.py
python3 -I -B pair.py check
python3 -I -B pair.py verify
python3 -I -B analyze.py --check results.md
```

`pair.py check` 复算原始评分文件中的开发行与反馈，`pair.py verify` 再从原文逐字节重建候选并核对用量。`analyze.py` 的输入是独立评分结果。要复算份额本身，可在项目根目录使用 ShareCheck 的受限评测器。

```sh
for arm in a b; do
  python3 -B run.py verify --report "repair/evidence/scores-$arm.json" --candidates "repair/evidence/candidates-$arm.jsonl"
done
```

## 从同一组请求重新生成

需要[首轮记录](../model/freeze.json)对应的 Apple Silicon 运行环境与本地权重。模型及第三方软件包需另备。以下命令在本目录中执行，环境变量 `MLX_PYTHON` 和 `MODEL_DIR` 分别指向解释器和模型目录。先用本地分词器核对完整对话模板，生成时沿用原模型工作进程。生成程序要求输出目录尚不存在，避免覆盖已存证据。

```sh
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
"$MLX_PYTHON" -I -B pair.py tokenize --model "$MODEL_DIR"
"$MLX_PYTHON" -I -B -u pair.py generate --model "$MODEL_DIR" --out independent-run
python3 -I -B pair.py verify --out independent-run
```

重新生成后，回到项目根目录，分支各自打分。新增结果单列保存。不同硬件或数值计算后端可能改变贪心解码的输出。

```sh
for arm in a b; do
  python3 -B run.py bench --split all --candidates "repair/independent-run/candidates-$arm.jsonl" --out "repair/independent-run/scores-$arm.json"
  python3 -B run.py verify --report "repair/independent-run/scores-$arm.json" --candidates "repair/independent-run/candidates-$arm.jsonl"
done
python3 -I -B repair/analyze.py --evidence repair/independent-run --out repair/independent-run.md
```
