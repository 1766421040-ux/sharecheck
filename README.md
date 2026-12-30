# ShareCheck · 一次引用该分给谁？

**中文** · [English](README.en.md) · [离线复算](docs/REPRODUCE.md) · [SQL 接口](docs/CONTRACT.md)

**[在线演示 · 模拟增加一次引用](https://1766421040-ux.github.io/1766421040-ux/replay/sharecheck-sql.html)** · [模型改稿对照](https://1766421040-ux.github.io/1766421040-ux/replay/sharecheck.html) · [全部项目](https://1766421040-ux.github.io/1766421040-ux/#projects)

ShareCheck 帮你验收手写或模型生成的 SQLite 查询。选定机构计数口径后，它逐篇核对份额，指出**哪篇论文再多一次引用，会让哪家机构少记或多记多少**。这项检查适用于论文、署名与机构关系固定，且贡献按引用数线性相加的报表。

经济学快照里，[W7253587036](https://openalex.org/W7253587036) 没有署名记录，引用数为 0。[手写查询](examples/no_empty.sql) 用内连接匹配署名，漏了整篇论文。其他论文仍贡献给未知机构，所以**当前每家机构的合计全对**。只给这篇模拟增加一次引用，未知机构应从 1443/14 增至 1457/14，查询结果却停在 1443/14。

在仓库根目录运行以下两条命令。只需带 SQLite 的 Python 3.10+，无需联网、安装依赖或下载模型。

```sh
python3 run.py explain --split holdout-econ --policy author --sql-file examples/no_empty.sql
python3 run.py explain --split holdout-econ --policy author --sql-file examples/author.sql
```

第一条会指出 `W7253587036`，并显示 `__UNKNOWN__  候选增加 0，合同要求增加 1`，预期退出码为 1。[参考查询](examples/author.sql) 改用左连接并保留缺失署名的位置，第二条核对全部 200 篇后返回 0。加上 `--json` 可输出结构化结果。

**离线演示**　将[引用分配与 SQL 复盘](https://raw.githubusercontent.com/1766421040-ux/sharecheck/main/reports/showcase.html)或[模型改稿对照](https://raw.githubusercontent.com/1766421040-ux/sharecheck/main/comparison/replay.html)另存为 `.html`，用浏览器打开。前者可切换口径、模拟加一，后者可逐行比较模型回答。两个页面都使用存档数据。[页面导览](docs/SHOWCASE.md)

![Qwen3-14B 改稿对照。开发快照中，自查和附反馈两组各有 0/15 份改稿通过。](docs/preview.png)

图中是模型对照页的开发快照。选择 `q3_example_link`，再切到经济学快照，就能看到模型如何漏掉同一篇零引用论文。

## 同一篇论文，四种合理的分法

按主键去重后，还要决定每家机构分多少。`python3 run.py clarify` 从开发快照中选出 [W4401683907](https://openalex.org/W4401683907)。第一和第三条署名只关联甲，第二条同时关联甲和乙。只用这一篇就能区分全部六对口径。

| 规则 | SQL 目标口径 | 甲的增量 | 乙的增量 |
| --- | --- | ---: | ---: |
| 每家参与机构各记一次 | `full` | 1 | 1 |
| 所有不同机构均分 | `equal` | 1/2 | 1/2 |
| 先按署名位置均分，再在该位置的机构间均分 | `author` | 5/6 | 1/6 |
| 每个署名位置与机构的关联同权 | `link` | 3/4 | 1/4 |

按署名分时，甲得到 1/3 + 1/6 + 1/3。按关联分时，四条关联中三条指向甲。两种分法的总份额都等于 1，核对总额无法判断用对了哪个分母。程序优先选出能区分口径的最少篇数，并列出当前数据无法区分的口径对，最终规则由使用者指定。

候选 SQL 读不到引用数，只能返回 `work_id, institution_id, num, den`。程序按论文和机构精确累加 `num/den`（分子、分母均为正整数），再与 Python 从原始署名独立算出的份额比较。缺机构的署名归入 `__UNKNOWN__`，整篇无署名时补一个未知位置。

记分配矩阵为 $A$，列对应论文，行对应机构。引用向量 $c$ 产生汇总 $Ac$。仅给第 $i$ 篇加一次引用，增量 $A(c+e_i)-Ac=Ae_i$ 恰好是第 $i$ 列。**逐列相同就保证固定关系下任意非负整数引用数都得到相同汇总。** 更换关系后必须重查。按引用数筛选、排名或舍入的整份报表不在此保证内。[推导与接入示例](docs/CONTRACT.md) · [与去重及 SQL 反例方法的区别](docs/RELATED.md)

## 简单检查已经能发现多少错误？

[手写评测](experiments/protocol-v1.md)将 4 条参考查询分别配上 4 种目标口径，另加 8 个错误变体。24 个组合在 3 份保留快照上得到 72 项，其中 59 项的逐篇机构份额不符。

| 检查方法 | 发现错误 / 59 | 漏检 |
| --- | ---: | ---: |
| 只核对全表合计 | 34 | 25 |
| 核对当前每家机构的合计 | 58 | 1 |
| 再核对全表合计、逐篇总份额和逐篇机构集合 | 59 | 0 |
| 精确比较逐篇机构份额 | 59 | 0 |

这批数据上，联合检查和精确比较检出数相同。精确比较还能给出错分数值，并说明今后引用数变化时的结果。这里包含刻意配错的口径，比例不能用来估计实际错误率。[逐项结果与压力测试](docs/RESULTS.md)

## 模型改到能执行，份额算对了吗？

本地使用 Qwen3-14B（MLX，4 位）实际生成 **16 份首稿和 30 份改稿**。首轮将 4 种口径各问 4 次，每次换一种表述。每份快照均为 1 份通过、1 份分配不符、14 份未通过 SQLite 或输出接口检查。唯一能执行却分错的首稿把按署名均分写成按关联均分，在 800 篇中错了 111 篇。每份整表的当前机构合计已能发现这个错误。[首轮记录](model/results.md) · [原始回答](model/evidence/raw.jsonl)

**单篇测试可以看出联合检查的局限。** 单独取工程学快照中零引用的 [W4283583122](examples/qwen-one.json)。一条署名关联两家机构，另一条关联第三家。按署名应分得 1/4、1/4、1/2，[同一份首稿](examples/qwen-author.sql)却分给三家各 1/3。机构集合、当前值和总份额全对，下面的命令会返回 `combined=true`、`exact=false`，退出码为 1。单篇测试未并入整表评测。

```sh
python3 run.py audit --data examples/qwen-one.json --policy author --sql-file examples/qwen-author.sql
```

看到首轮结果后，对开发快照上未通过的 15 份首稿追加了配对实验，每支各改写一次。两支使用相同的首稿和自查提示，只有 B 额外看到一条开发快照的反馈。原先通过的 1 份原样保留，不算改稿。

| 每份首稿各有一次改写机会 | 开发快照新增通过 | 改后能核对份额但分错 | 改后不支持 |
| --- | ---: | ---: | ---: |
| A · 只要求自查 | **0/15** | 1 | 14 |
| B · 自查并附反馈 | **0/15** | 3 | 12 |

B 有 3 份从接口拒绝变成可核对但分错，另有 1 份反向变化。14 条反馈是接口错误，只有 1 条给出了具体错分。B 合计多用 544 个输入 token，这组结果无法单独估计错分反馈的平均效果。首轮、A、B 各保留 16 条记录，在四份快照上共得到 192 个判定，实际生成共 46 次。[配对方案](repair/README.md) · [逐题判定](repair/results.md) · [改稿原文](repair/evidence/raw.jsonl)

### 同一篇论文，另一条漏算路径

B 的 [`q3_example_link`](repair/evidence/candidates-b.jsonl) 按关联均分。它用了左连接，却又以 `institution_id != '__UNKNOWN__' OR pos IS NOT NULL` 过滤结果。署名缺机构时仍有位置编号，整篇无署名时两个条件都不成立。它和开头的手写查询因此漏掉同一篇论文。下列命令从存档直接提取模型 SQL，在 macOS 或 Linux 上复演，预期退出码为 1。

```sh
python3 -c '
import json
with open("repair/evidence/candidates-b.jsonl", encoding="utf-8") as rows:
    print(next(r["sql"] for r in map(json.loads, rows) if r["id"] == "q3_example_link"))
' | python3 run.py explain --split holdout-econ --policy link --sql-file /dev/stdin
```

把 `holdout-econ` 换成 `holdout-cs`，同一条 SQL 就能通过。计算机保留快照恰好没有缺署名的论文。做回归测试时，应分别保留整篇无署名、署名缺机构和零引用的样本。[两支对照说明](comparison/README.md)

## 只能读取机构汇总时

若能模拟一批论文各加一次引用，可用[随机筛查](docs/PROBES.md)找出增量不符的批次，再逐步对半缩小到一篇。未命中仍可能存在相互抵消的错分。

[事后补充实验](docs/ANCHOR.md)进一步假定分配固定、非负、线性且结果精确。在开发、计算机、经济学、工程学四份快照上，候选完全正确时，锚点法在当前汇总以外分别用 **60、65、68、52** 批加一查询确认相等，通用分块法需要 71、78、79、67 批。前者在允许任意非负有理分配、没有额外归属或守恒先验、每批每篇只加 0 或 1 的汇总观测模型中达到判等下界。这个下界不适用于定位反例的查询次数或实际耗时。

```sh
python3 run.py certificate --method anchor --policy author --sql-file examples/author.sql
```

## 数据、复算与接入

[OpenAlex 数据出处与抽样参数](sharecheck/assets/SOURCES.md)记录了 2026 年 12 月 30 日取得的四份快照，每份 200 篇，共 800 篇。CC0 1.0 适用于这些元数据。这里的计数规则由项目定义，线上记录之后可能变化。随附快照保留 ID、署名关系、主题和引用数，省略姓名、题名和全文。

```sh
python3 run.py replay --full
python3.13 -I -B repair/pair.py verify
python3.13 -I -B repair/analyze.py --check repair/results.md
python3.13 -I -B comparison/build.py --check
```

第一条重算主实验及附录，后面三条分别核对改稿原文与候选、配对结果和对照页。可将示例中的 `python3.13` 换成本机的 Python 3.10+ 解释器。离线核对只使用存档，重新生成回答需要另备模型权重与运行环境。

[完整复算与批量接入](docs/REPRODUCE.md) · [改稿 SQL 重新判分](repair/README.md) · [模型生成环境](model/protocol.md) · [自动检查](.github/workflows/replay.yml)

接入自己的查询时，用 `--sql-file` 传分配层 SQL，用 `--data` 替换示例快照。SQLite 的只读限制和资源上限不能替代对不可信查询的进程隔离。
