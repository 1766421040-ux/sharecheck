# 模型把署名数换成了关联数

Qwen3-14B 收到 16 个独立请求，生成 16 条非空候选，全部正常结束。同一批候选在四份快照上的判定一致。**1 条符合要求，1 条可以执行但分错了份额，14 条未通过 SQLite 或输出接口检查。** 详见[逐条汇总和反例](results.md)与[独立计分记录](../experiments/qwen-scores.json)。

## 一条能通过总量检查的错答

`q3_english_author` 要求按署名位置均分，再把每个位置的份额分给它对应的机构。模型将论文、署名和机构连接后统计每家机构的行数，分母取这篇论文连接后的全部行数。这样每条“署名与机构”的关联占一份，挂两家机构的署名就拿到了挂一家机构者的两倍。所有行仍恰好分完一份。

在计算机领域保留快照中，将 [W4406502506](https://openalex.org/W4406502506) 的引用数由 8 模拟增加到 9。按本题分配要求，机构 I4210108369 增加 1/3，I63739035 增加 1/6。模型查询让两者各增加 1/4。这两家机构的增量合计仍是 1/2，前者少得 1/12、后者多得 1/12。

这个错误在计算机保留快照上涉及 22 篇论文。核对全体总量、逐篇守恒、涉及哪些机构均无法检出。在本轮所有快照上，直接比较各机构的当前汇总也足以发现问题。单篇改动提供了可复演的解释，不能从本例推断只有逐篇审计才有效。

## 14 条候选为何没有进入比较

以开发快照中的首次报错归类。9 条在 SQLite 准备或执行时遭拒，其中 4 条把 DISTINCT 用在窗口函数内，2 条的栏名存在歧义，2 条引用不可见的列，1 条未通过评测器的授权限制。另外 3 条列结构不符，1 条标识无效，1 条没有给出正整数分子和分母。授权拒绝属于该环境的限制，不能一概归为 SQL 语法错误。

这轮任务衡量从自然语言直接输出规定格式 SQL 的能力。能真正检查份额的候选只有两条，因此模型结果适合展示具体错误。评价不同检查方法的漏检范围需另看有意构造的对照。两批结果分开报告。

## 怎样追到原始回答

模型每次只收到表结构、输出约束和本题分配要求。它没有接触 OpenAlex 数据、参考 SQL 或上一题的回答。16 个问题覆盖四种计量口径和四种表达方式。中文示例题还提供一个虚构的正确分配例子，不能把不同问法的差别简单归因于语言。

依次在[冻结计划](freeze.json)、[原始请求与回答](evidence/raw.jsonl)、[提取的 SQL](evidence/candidates.jsonl)里查同一编号。每条回答都按[预定规则](protocol.md)提取，保留原文，不作修补。[生成收据](evidence/receipt.json)记录耗时和文件摘要。保存摘要方便核对文件是否变动，不能独立证明时间先后。

## 不加载模型的复核

在本目录运行。Python 3.10 及以上，只用标准库。这些检查不执行 SQL，也不调用推理服务。

```sh
python3 -I -B test_collect.py
python3 -I -B test_summarize.py
python3 -I -B collect.py verify
python3 -I -B collect.py verify --rebuild regenerated.jsonl
```

最后一条命令将同一份原文重新提取到新文件，不会覆盖现有文件。记录按协议重算出的内容应与 `evidence/candidates.jsonl` 逐字节一致。通过此检查表示输入与输出存档相符。份额是否正确由 ShareCheck 独立计算。

## 重跑推理

需 Apple Silicon、安装清单中的 Python 依赖、与清单匹配的本地 MLX 权重。随包不提供模型或专用环境。以下两个环境变量分别指向解释器及模型目录。已有本地转换记录注明来源 [Qwen/Qwen3-14B](https://huggingface.co/Qwen/Qwen3-14B/tree/40c069824f4251a91eefaf281ebe4c544efd3e18)，相同参数规模或同为 4 位量化不足以说明文件相同。

```sh
"$MLX_PYTHON" -I -B collect.py generate --model "$MODEL_DIR" --out independent-run
python3 -I -B collect.py verify --out independent-run
```

若有同一架构的其他本地转换，使用下列命令另存新的权重、依赖和协议记录。新生成结果须单列，不得覆盖存档。即使都用贪心解码，数值计算后端、系统版本不同也可能改变结果。

```sh
"$MLX_PYTHON" -I -B collect.py freeze --model "$MODEL_DIR" --plan alternative.json
"$MLX_PYTHON" -I -B collect.py generate --plan alternative.json --model "$MODEL_DIR" --out alternative-run
python3 -I -B collect.py verify --plan alternative.json --out alternative-run
```

只有生成过程使用 MLX，工作进程采用离线加载并关闭远端模型代码。调用模式沿用 EvalAnchor 原本的本地独立工作进程设计，此处另写了单轮提示、冻结清单、提取与复核。

## 关联审计结果

独立评分器需使用未经编辑的 `evidence/candidates.jsonl`。另一份评测文件须包含全部四份快照对 16 条候选的逐项判定。以下命令从本目录读取独立评测的 JSON，按编号和 SQL 文本摘要逐条核对四份快照的 64 个判定，不会重新执行数据库查询。

```sh
python3 -I -B summarize.py ../experiments/qwen-scores.json --check results.md
```

核对最终汇总时，请保留每种口径的四种表述、未通过语句和不支持语句，避免只展示执行成功的子集。原始计分 JSON 的文件校验值也会写入汇总，若审计环境把额外计时写入文件或改变 JSON 排版，应另存新表比较实质差异。

## 启动记录

2026-12-30 首次启动时，工作进程导入 MLX 即返回 `No Metal device available`。沙箱无法访问 GPU，尚未加载权重，也未发出第一个模型请求。首次启动保留了空输出文件，后续尝试沿用相同的冻结清单。首次申请本机执行权限和一次重试都在命令执行前等待超时。

随后在允许访问本机 Metal 的受限进程中调用同一程序，关闭网络，并将写入范围限定为临时目录和证据目录。与首次准备时的冻结摘要一致。这是唯一实际发出模型请求的一轮。2026-12-30 14:24:55 至 14:29:39 UTC，整轮用时约 4 分 44 秒，另计模型文件校验。
