# 和已有工具到底差在哪里

选这个问题的理由是，数据库可以知道一篇论文连了几个机构，却无法从键关系推断每家该拿一整份、均分一份，还是按署名比例分。度量的作者需要先选口径。此后才能问候选 SQL 有没有忠实执行它。

## 实际需求与已有工程

[PostgreSQL 邮件列表的一对多联接案例](https://www.postgresql.org/message-id/86b9ec78-925c-1935-bc9d-6bad4ceb1f40%40illuminatedcomputing.com) 讨论了销售和补货两条分支互相放大，以及先分别聚合的修正。[Lightdash #15700](https://github.com/lightdash/lightdash/issues/15700) 有多段关系的报表实例。[Apache Ossie #290](https://github.com/apache/ossie/issues/290) 讨论不同语义系统如何处理多值关系。它们表明此类口径值得回归检查，不说明这些产品的当前版本仍有相同缺陷。

[Looker 的对称聚合](https://docs.cloud.google.com/looker/docs/best-practices/understanding-symmetric-aggregates?hl=en) 解释了如何利用唯一主键避免连接放大。[SQLProctor](https://github.com/debabsah/sqlproctor) 已提供面向生成 SQL 的结构语义检查。[Mahran 的预印本](https://arxiv.org/html/2611.29009v1) 讨论粒度与重复计量，给出审计方法和受控实验。主键去重对一篇同一机构多次出现很有效，却无法在两个不同机构之间选择 `full` 或 `equal`。两者使用相同的去重结果，份额不同。

[CWTS 莱顿排名开放版](https://open.leidenranking.com/information/indicators) 与[公开实现](https://github.com/CWTSLeiden/CWTS-Leiden-Ranking-Open-Edition) 已区分全计数和分数计数。ShareCheck 使用四条明确写出的演示合同，包含自己的空署名、多机构和未知机构规则。它没有重建或评价真实大学排名。

## 最相近的验证与反例工作

[Zhu 等的业务口径再验证研究](https://arxiv.org/html/2610.41090v1) 以退款归因、税费、汇率日期等定义变化为对象，给固定 SQL 配可执行的合法账本反例。他们的确认实验中，144 个不符合新定义的查询与定义组合中有 63 个在当前快照上看起来一致。该论文已给出“当前答案一致仍需反例”的直接实证。这组数字来自论文，不能移用为本项目的结果。

[RATest](https://arxiv.org/abs/1904.04467) 在查询已经分歧时寻找较小的数据库子实例。[ParSEval](https://doi.org/10.14778/3827998.3828137)、[SpotIt+](https://arxiv.org/abs/2603.04334) 和 [SQLWitness](https://arxiv.org/abs/2610.22442) 的摘要介绍了通过构造或搜索数据库来区别查询的办法。这些问题可以改变关系和行。这里保留原有论文、署名、机构和主题关系，改变一篇论文的引用数，因而只能回答固定结构上的单位分配问题。这个限制反过来允许把所有非负整数指标向量上的一致性化成有限的列比较。

[聚合溯源理论](https://arxiv.org/abs/1101.1110) 和 [ProvSQL](https://provsql.org/docs/user/aggregation.html) 已把聚合值与输入行贡献联系起来。[FaDE 第 3 节](https://www.vldb.org/pvldb/vol18/p943-mohammed.pdf) 使用溯源进行删除和缩放干预。若只把零引用乘上任意倍数，它仍是零。加一可以在不增加署名等关系的条件下让零引用论文显露份额。这里对比的是干预定义，没有与这些引擎做吞吐量竞赛。

[Text-to-SQL 的信息增益式澄清](https://arxiv.org/abs/2507.06467) 和 [AmbiSQL](https://arxiv.org/abs/2508.15276) 已研究多义意图。ShareCheck 缩小问题到四条已知政策，以真实论文的一次假设增量为提问单位，用最多 64 个状态精确求最少提问数。对无法区分的政策对保留歧义。

## 如何看附录中的数学部分

[稀疏雅可比矩阵的着色法](https://epubs.siam.org/doi/10.1137/0720013) 用列结构减少函数求值。[SAFFRON](https://arxiv.org/pdf/1508.04485) 第 5 页后介绍用二进制索引及补码组成分组测试签名。[Wang、Xu 和 Tang](https://arxiv.org/abs/1003.4778) 研究欠定观测下非负解的唯一性，包括二值测量矩阵。图着色、位编码和非负唯一性都是已有思路。

这里的具体约束是合同已知，而候选可能把份额泄漏到合同之外。若仅把预期机构互不重叠的论文放到同一批，批内调换仍会漏检。[分块法](PROBES.md) 再测块内位掩码，利用非负性排除错位。更强的[锚点法](ANCHOR.md) 用已有引用向量作为一条观测，为同一套二值查询构造逐机构可检验的充分条件，在四份快照上达到文中所列观测模型的下界。下界来自该模型的线性代数推导。没有穷尽相同构造的已有研究，不主张首创或对任意 SQL 最优。

这些工作的共同价值可由三件事判断。口径不清时能否用有限的真实例子说明分歧，口径明确后能否给出可复演的单篇误分，以及看不到候选明细时，是否明确哪些查询结果足以确证、哪些只能报告暂未发现差异。悬而未决的是把受限分配接口接入真实报表工作流后的采用成本和真实错误分布。
