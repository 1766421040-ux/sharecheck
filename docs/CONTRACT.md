# 什么能被判定

一个候选需要给出一条**按论文与机构分配一单位引用**的 SQLite 查询，检查器在外层乘以引用数并按机构汇总。可以把现有报表的分配层或 SQL Agent 产生的分配层接进来。只有聚合后报表、没有可执行分配层时，不能直接把整个报表 SQL 交给 `audit`。若系统另有稳定的“模拟加一后返回精确汇总”接口，可接下文的回调。

[最初的交换说明](INTERFACE.md) 是主评测锁定前给模型与界面的接口。它把表结构简写为主键与类型，且没有列出派生的 `combined` 检查。这里补全运行细节。旧说明、主评测输入和结果照原样保留。

## 表结构和政策

以下定义与 [SQLite 执行器](../sharecheck/sqlite_runner.py) 一致。没有隐式 rowid，也没有引用数字段。

```sql
CREATE TABLE works(work_id TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE byline(
  work_id TEXT NOT NULL, pos INTEGER NOT NULL, PRIMARY KEY(work_id,pos)
) WITHOUT ROWID;
CREATE TABLE affiliations(
  work_id TEXT NOT NULL, pos INTEGER NOT NULL, institution_id TEXT NOT NULL,
  PRIMARY KEY(work_id,pos,institution_id)
) WITHOUT ROWID;
CREATE TABLE topics(
  work_id TEXT NOT NULL, topic_id TEXT NOT NULL, field_id TEXT NOT NULL,
  PRIMARY KEY(work_id,topic_id)
) WITHOUT ROWID;
```

每条署名从 1 编号，某条没有机构时 `byline` 有行而 `affiliations` 没行。无署名时只有 `works` 保留该篇。参考合同把前者的机构集合补成 `{__UNKNOWN__}`，把后者当作有一条只关联未知机构的署名。这些补齐操作必须由 SQL 自行实现。不同署名位置上的未知机构计为同一机构。主题不增加机构份额。若业务希望排除未知、合并大学系统或只按通讯作者计，须建立另一份合同。

给定一篇论文，有 $m$ 条补齐后的署名，各自的机构集合为 $S_p$。记 $U=\bigcup_{p=1}^m S_p$，$L=\sum_{p=1}^m \lvert S_p\rvert$。机构 $g$ 的单位份额如下。

| 模式 | 公式 | 解释 |
| --- | --- | --- |
| `full` | $\mathbf{1}[g\in U]$ | 每家参与机构均获完整一份，跨组求和会重复 |
| `equal` | $\mathbf{1}[g\in U]/\lvert U\rvert$ | 每家参与机构同权 |
| `author` | $\sum_{p:g\in S_p}1/(m\,\lvert S_p\rvert)$ | 先按署名位置等分，再按该位置的机构等分 |
| `link` | $\sum_p \mathbf{1}[g\in S_p]/L$ | 所有署名与机构的关联同权 |

SQL 严格返回 `work_id, institution_id, num, den` 四列。两个 ID 必须来自快照全局字典，机构另允许 `__UNKNOWN__`。不限制为合同中该篇原本关联的机构，否则无法检测写错去向。分子与分母均为 SQLite 正整数。重复行累加，同一对的多行用 `fractions.Fraction` 精确求和。无行表示权重为 0，返回数值 0 的行本身不合接口。若一个机构完全无行，视为缺组。若有行且该机构所有论文均为零引用，视为存在的零值组。

候选只执行一次。Python 持有引用向量，SQLite 只产生权重。在 SQL 内对机构计数、分组、窗口计算，若最终输出满足协议，就按实际返回的整数检查。SQL 内部的截断、溢出或不完整排序可能影响本次权重，此处的精确性只从最终整数开始。重跑得到不同结果应先检查 SQL 排序是否完整及 SQLite 版本。对用指标做筛选、排名、累计去重、舍入、非线性变换的业务报表，本系统不给出等价判定。

## 为什么逐份额核对足够

机构为行，论文为列。候选矩阵 $A$ 来自 SQLite，合同矩阵 $B$ 从原始嵌套署名独立生成。固定作品和全部关系后，引用向量 $c$ 映射到 $Ac$ 与 $Bc$。若 $A=B$，任一非负整数向量都给出相同汇总。反过来，对每篇 $i$ 分别输入只有第 $i$ 位为 1 的向量 $e_i$，输出就是该列，因此所有输入都一致意味着每列一致。即使只允许从现值增加一次，$(A-B)(c+e_i)-(A-B)c=(A-B)e_i$ 仍能读出某列。

检查器直接比较按 (论文, 机构) 索引的稀疏表。散列表比较预期随非零项数线性增长，另计精确分数运算和 SQL 执行成本。找出一篇误分即可形成最少一次指标改动的见证。若当前结果已经不同，零次改动已经足以说明报表不同。一次增量的用途是指出**哪篇论文错分到了哪里**。

## 当用户尚未选择口径

同一篇论文给四种政策各产生一个机构增量向量。至多有六个政策对。把某一对的向量是否不同写成一位，论文 $i$ 的位集合记作 $M_i$。所有论文的并集 $T$ 就是这批数据上能区分的政策对。未进入 $T$ 的政策对无论再展示多少篇也分不开，应明确返回 `unresolved`。

按作品 ID 升序扫描，维护 $F[S]$，表示已看过的论文中恰好覆盖集合 $S$ 时最好的展示方案。方案依次比较篇数、署名与机构关联数之和、ID 元组的字典序。未知署名也计一条关联。初始只有空集方案。处理论文 $i$ 时保留旧方案，并对每个旧状态 $S$ 尝试加入它，更新 $F[S\cup M_i]$。两条方案若当前覆盖集相同，余下论文对两者能增加的区分完全一致，加入相同的后缀也不会反转前述比较次序，所以只保留其中更好的方案即可。最终返回 $F[T]$。

最多 64 个状态，扫描时每个状态最多尝试一次加入。有效的最短方案每多一篇至少新增一个可区分的政策对，因而不超过六篇。小样本最优性用 [枚举子集](../tests/test_core.py) 核对。开发片答案为 [W4401683907](https://openalex.org/W4401683907)，仅 1 篇、4 条关联就可区分全部六对。若用户有第五种规则，当前四选一不再覆盖其需求。

## 文件与函数

单个自定义快照使用 `--data`。必须含 `schema, id, source, works`。论文、机构、主题 ID 分别为 W、I、T 加 1 至 24 位正整数字符，领域为相同的正整数字符。引用数为非负 64 位有符号整数范围内的 JSON 整数。作品 ID 在快照内唯一，主题在同一篇内唯一。示例可保存为 `runs/one.json`。

```json
{
  "schema":"sharecheck.data.v1",
  "id":"one",
  "source":{"kind":"illustrative"},
  "works":[
    {"work_id":"W1","citations":0,"byline":[["I1"],["I1","I2"],["I1"]],"topics":[]}
  ]
}
```

批量候选为每行一条 UTF-8 JSON，字段 `id, policy, sql` 必需，其他元数据不进入判分。ID 仅含英文字母、数字、点、下划线、连字符，长度 1 至 96，文件内唯一。空白 SQL 保留为 `unsupported`。重复 JSON 键、非法 ID、政策不存在等属于输入文件错误，整批拒绝，避免改变分母。

```python
from pathlib import Path
from sharecheck import Candidate, audit, clarify, snapshot
from sharecheck.certificate import certify
from sharecheck.contract import reference
from sharecheck.probe import oracle
from sharecheck.sqlite_runner import materialize

s = snapshot("holdout-econ")
sql = Path("examples/no_empty.sql").read_text(encoding="utf-8")
row = audit(s, Candidate("trial", "author", sql))
print(row["status"], row["witness"]["work_id"])  # fail W7253587036
print(clarify(snapshot())["cost"])               # 4

# 仅在受信适配器内部持有候选权重。外层检查器只得到查询函数。
observe = oracle(materialize(s, sql), s.citations)
result = certify(s.citations, observe, reference(s, "author"),
                 assume_nonnegative_linear=True)
print(result["status"])                        # counterexample
```

外部 `observe(ids)` 接收由不重复作品 ID 组成的元组。空元组读初始状态。每次从同一初始状态给这些作品各加一次引用，返回 `dict[str, int | Fraction]`，组键固定且含零值组。不能让上次更改累积到下一次。只有候选分配确实固定、非负、线性，且数值精确时才可设置 `assume_nonnegative_linear=True`。外部系统若有缓存漂移、脱敏噪声、额外常数截距、带符号份额或舍入，必须另做分析。模拟接口不能证明真实系统具备这些条件。示例全程在内存里运行，没有改动源数据。

外部汇总接口可以固定保留一行没有任何论文贡献的组。例如只有 W1、引用数为 3、应全部分给 I1 时，候选每次都额外返回 `__UNKNOWN__=0`，这相当于一行全零的线性系数。它符合回调的数值前提，输出键却不符合合同。此时确定性检查返回 `current_disagreement` 和 `current_key_difference`，分别列出候选独有与合同独有的键，不生成单篇错分见证。这个约定不放宽 SQL 权重行必须为正数的限制。

需要区分三种现象。某次增量才增加或删去一个组，违反固定组键要求。缺少一条当前值为零、但确有正权重的合同分组时，模拟加一可以产生真实差异。若整套分块增量全部一致，初始汇总在两边缺键补零后却仍数值不同，则与固定线性前提矛盾，程序提示检查截距或其他非线性来源。锚点法的证明还需要初始值本身，不能仅因锚点增量一致就断言存在截距。[外接回调回归用例](../tests/test_external_groups.py) 逐一覆盖这些情况。

## 结果怎么读

| 字段 | 通过条件 |
| --- | --- |
| `total` | 按现有引用数求所有机构合计，候选与参考一致 |
| `current` | 所有机构键及当前各组数值一致 |
| `per_work` | 每篇给所有机构的总份额与合同一致。全计时未必是 1 |
| `support` | 每篇有正份额的机构集合一致 |
| `combined` | 以上四项同时通过 |
| `exact` | 每篇在每个机构的份额完全一致 |

`audit` 的状态为 `pass`、`fail` 或 `unsupported`。`witness_source=probe` 表示随机筛查后定位，`exact` 表示筛查未检出而逐份额比较找到了该篇。见证中的 `before` 和 `after` 是整张快照的机构合计，`delta` 才是一篇新增 1 次引用带来的变动。`actual_present` 与 `expected_present` 区分零值组和缺组。数值均为分数字符串。

`probe` 与 `certificate` 返回 `counterexample`、`current_disagreement`、`inconclusive` 或 `unsupported`。只有经过充分校验的确定性方案还能返回 `certified`。`current_disagreement` 表示初始汇总已不同，本次没有得到单篇差异。单条命令退出码 0 表示通过或确证，1 表示有差异，2 表示输入错误或不支持，3 表示没有结论。`demo` 和批量命令在成功生成报告时返回 0，批量中的个别失败应读取 JSON。

主报告的 `point.calls` 与 `summary.point_calls` 统计单篇抽查扩大到 `point.cap` 后的调用，含基线、命中即停。种子扫描中的 `point_calls` 只统计原预算，`cap_calls` 才对应扩大预算。主报告 `miss_point` 仅指原预算的遗漏，`miss_point_at_cap` 才指扩大预算。计数例和对照见 [实验结果](RESULTS.md)。

`export` 的 `examples` 保留开发片 4 个手写主例、2 个额外压力题和全部外部开发例。`source`、`scenario`、`error`、`witness_source` 指明来源、用途、错误和定位方式。`reference_sql` 是按 4 个合同逐一验证过的手写参照。导出中 `no_empty` 的历史短注“从署名表开始”指内连接后只剩有署名的记录。实际 SQL 从 `works` 开始，用 `JOIN byline` 丢掉了完全无署名的作品。补充案例另存 `experiments/supplement.json`。

## 即时诊断

`python3 run.py explain --policy author --sql-file examples/qwen-author.sql --split holdout-eng` 把一条物化结果与四个合同分别比较。追加 `--json` 或 `--out 新路径.json` 可读完整结构。也可从 `sharecheck.explain` 导入 `explain(data, sql, policy="author")`。命令在请求口径明确时采用与 `audit` 相同的精确判据。若没指定口径，返回 `policy_required`，退出码 3，附带可用于澄清的最小论文集。

候选若与多个口径匹配，显示全部匹配项。若请求口径有差异，从明细中优先选择一篇零引用的错分论文，再按阅读所需的关联条数和 ID 升序选取，实际重算整表前后结果。这是便于阅读的事后展示规则，不会替换预先登记的随机探测、精确回退见证或评测数字。对于不合接口的输入，程序显示拒绝原因，不给出候选口径匹配结论。

## 支持范围与资源上限

SQL 限制在单条只读查询、四张内存表和明确允许的内置函数。函数清单见 `sharecheck/sqlite_runner.py` 的 `FUNCTIONS`。文本至多 16,384 字节，输出至多 20,000 行，执行器约八百万条虚拟机指令后中止。分母最小公倍数位长上限 4096，单对合并结果分子、分母位长上限各为 2048。支持 `Connection.setlimit` 的运行时另限制列数、表达式深度等。版本差异可能影响拒绝原因或诊断文字。输入文件大小、执行时间和进程内存未做完整隔离。只在可信本地环境运行已检查来源的输入，面向不可信提交的服务还需要进程级隔离和独立资源配额。
