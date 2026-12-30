# ShareCheck 输入与演示接口 v1

本文约定引擎、模型实验与独立演示之间交换的内容。Python 3.10+，从项目根目录执行 `python3 -m sharecheck`。

## SQL 候选

一行 UTF-8 JSON 代表一个候选，例如

```json
{"id":"model01","policy":"author","sql":"SELECT work_id, '__UNKNOWN__' AS institution_id, 1 AS num, 1 AS den FROM works"}
```

此示例符合接口，但在已知机构上分错。id 只用字母、数字及 `_.-`，长度 1 至 96，文件内唯一。policy 四选一。sql 为单条只读 SQLite 查询，允许 WITH、分组、窗口函数、UNION ALL 等。空白 SQL 计作不可执行的候选，仍然保留该行。额外元数据不作判分依据。不要在 SQL 中写分隔多条语句的分号、依赖扩展、不确定函数或读取 SQLite 内部表。

```sql
CREATE TABLE works(work_id TEXT PRIMARY KEY);
CREATE TABLE byline(work_id TEXT, pos INTEGER, PRIMARY KEY(work_id,pos));
CREATE TABLE affiliations(work_id TEXT, pos INTEGER, institution_id TEXT,
                          PRIMARY KEY(work_id,pos,institution_id));
CREATE TABLE topics(work_id TEXT, topic_id TEXT, field_id TEXT,
                    PRIMARY KEY(work_id,topic_id));
```

四张表的各列都非空。作品 ID 形如 W4401387485，机构 I99601430，主题 T10270，领域为十进制文本如 17。按作品内的 1 起始连续署名位置 pos 区分作者，每条署名可出现 0 至多个不同机构。每篇可有 0 至多个不同主题，也可能没有任何署名。程序不使用作者姓名。候选 SQL 看不到引用数值。

**所有作品都参加。** 每篇内，无机构的署名视作只关联 `__UNKNOWN__`，无署名的作品视作一条虚拟未知署名。未知在去重和分母中和其他机构同等对待。一个作品可有多个主题，不能因此额外给机构增加份额。

| policy | 给每篇分配一单位引用的规则 |
| --- | --- |
| full | 该篇出现的每个不同机构各得 1，包括未知。允许跨组重复。 |
| equal | 按该篇不同机构数均分 1，包括未知。 |
| author | 先按该篇署名位置数均分 1，每份再在该位置关联的不同机构之间均分。 |
| link | 按该篇所有不同的“署名位置、机构”组合数均分 1。 |

输出列名及顺序严格为 `work_id, institution_id, num, den`。前两列为文本，机构 ID 须在该快照的全局字典中或为 `__UNKNOWN__`，作品 ID 须存在。后两列为 SQLite 正整数，每行代表 num/den，不要求约分；相同作品和机构的多行用精确分数相加。允许候选遗漏事实，遗漏视为零权重并按不符合合同处理。直接返回聚合值、使用浮点权重、返回 0 或负份额不受支持。不能由 SQL 从外部读取其他数据。

## 快照、离线运行与审计输出

`sharecheck/assets/dev.json`、`holdout-cs.json`、`holdout-econ.json`、`holdout-eng.json` 保存同一格式。每份是对象，键为 schema、id、source 和 works。每个 works 元素的字段固定如下。重复作者的不同位置不合并，空列表不能自动删除。

```json
{"work_id":"W4401387485","citations":17,"byline":[["I99601430"],["I99601430"],[],["I191972202"],["I99601430"]],"topics":[["T10270","17"]]}
```

上面只举一条主题，实际用完整快照。外部候选批量评测命令为 `python3 -m sharecheck bench --split all --candidates path/to/model.jsonl --out result.json`。可改成单个分片。返回 JSON，包含 schema、seed、budget、snapshots、rows。每行含 id、policy、split、status、error、checks、probe、witness。状态为 `pass`、`fail`、`unsupported`。合法但分错属 fail，语法错及接口不合属 unsupported。除 unsupported 外，checks 为五个布尔值 current、total、per_work、support 和 exact。true 表示该检查未看到差异。probe 包含 found、rounds、steps，其中 steps 为定位二分额外次数。witness 为 null 或一篇作品的前后比较。详情见下。

## 独立 UI 使用的 JSON

运行 `python3 -m sharecheck export --out showcase.json`。模型对照可追加 `--candidates path.jsonl`。顶层如下，所有数值份额均为分数字符串（如 "0"、"1/2" 或 "2"）。展示必须区分公开元数据、手写候选 SQL 与模型原始产物。只允许往页面插入文本，不执行展示用 SQL。

- `schema` 永远为 `"sharecheck.showcase.v1"`。
- `policies` 为四个对象的列表，每项含 `id, name, description`。
- `snapshots` 为数组，每项含 `id, year, field_id, n_works, n_byline, n_missing, n_multi, n_zero, source_url, sha256`。missing 指有署名缺机构的论文，multi 指有署名多机构的论文。
- `stories` 是真实论文例子数组。每项包含 `work_id, citations, byline, topics, title, note, weights`。byline 为二维机构 ID 列表，空署名位置用 [] 表示。topics 为 [topic_id,field_id] 列表。weights 为 {policy:{institution_id:"1/2",...},...}，四种都在。给定引用数 c，每个机构获 c×份额。所有故事都有可追溯 ID，适合“多一次引用”交互。
- `examples` 是固定演示候选数组，每项含 `id,name,policy,sql,split,status,checks,probe,witness,note`。checks 与 probe 同上。witness 非空时含 `work_id,citations,groups`。groups 只列与该次改动的差异有关的机构，数组元素为 `institution_id,actual_before,expected_before,actual_after,expected_after,actual_delta,expected_delta`。数值为分数字符串。before 与 after 均为整张快照的机构总计，delta 是一篇多一次引用带来的差。若输出缺组，会额外有布尔值 actual_present、expected_present。
- `summary` 为分层评测数组，每项含 `split,source,n,pass,fail,unsupported,miss_current,miss_total,miss_per_work,miss_support,miss_probe`，source 为 `hand` 或 `external`。miss 是在已确认 fail 中该检查仍放过的个数。手写真题变体与模型结果严禁拼成一个总体。
- `budget` 为初筛次数上限。随机初筛没有看见差异，只能说本次未检出，精确检查独立给出真值。

模型代理只需交付候选 JSONL、提示和原始生成可追溯记录。UI 代理可先使用上述数据形状开发，成品应读取正式导出，禁止用临时数字填充结论。
