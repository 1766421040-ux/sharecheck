# 800 篇论文的数据从哪里来

[OpenAlex Works](https://help.openalex.org/data/works/attributes/) 是开放的研究成果元数据。[API 文档](https://help.openalex.org/api/) 说明元数据采用 [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)。此许可仅指这些元数据。四份 JSON 保存公开 ID、署名顺序、各署名对应的机构 ID、主题、领域和当时的引用数，省略姓名、地址、题名与全文。项目对分摊方式的定义不代表 OpenAlex 或任何排名机构的规则。

2026 年 12 月 30 日 UTC，通过 Works API 分四次抽样。每次限制 `type:article`、发表年份和 `topics.field.id`，设 `sample=200`、`per_page=200` 和表中的抽样种子。指定领域只要出现在一项主题中即可，不要求是首要领域。每个 JSON 的 `source.url` 都是该批次的完整请求地址，`source.raw_sha256` 校验当时收到的原始响应。由于源数据会更新，相同种子不保证将来返回同一批作品或相同的引用数。离线实验始终以随附的四份精简快照为准。

| 文件 | 用途 | 年份 | 领域 | 种子 | 篇 | 署名数 | 无署名 | 署名缺机构 | 署名多机构 | 已知机构 ≥ 2 | 零引用 |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [dev.json](dev.json) | 开发 | 2024 | 17 计算机科学 | 127 | 200 | 719 | 2 | 58 | 29 | 65 | 64 |
| [holdout-cs.json](holdout-cs.json) | 保留 | 2025 | 17 计算机科学 | 8131 | 200 | 667 | 0 | 65 | 25 | 66 | 85 |
| [holdout-econ.json](holdout-econ.json) | 保留 | 2023 | 20 经济学、计量经济学与金融 | 8132 | 200 | 488 | 1 | 67 | 27 | 61 | 64 |
| [holdout-eng.json](holdout-eng.json) | 保留 | 2022 | 22 工程学 | 8133 | 200 | 867 | 2 | 50 | 51 | 88 | 34 |

表中最后五列统计论文数。署名缺机构、多机构分别指论文至少有一条署名满足该条件，二者可以重叠。无署名不计入署名缺机构。署名是数据源给出的 [authorships](https://help.openalex.org/data/authorships/) 数组位置。一个位置里的机构按 ID 去重，不合并不同位置，也不根据作者名补机构。无署名是数据记录状态，不能据此判断实际作品没有作者。

检查 `is_authors_truncated`、去重后机构总数与 `institutions_distinct_count` 的一致性，按作品 ID 排除片内和跨片重复。四片共 800 篇，无记录触发排除。每片 `source.omitted` 保存排除清单。样本量小，领域与年份一起变化，不能依据这四批数据估计全库错误率、领域差异或时间趋势。

## 重新处理元数据

在项目根目录使用 Python 3.10 或更新版本。下面两条命令分别重新请求一批开发数据，以及离线标准化一份已有的原始响应。第二条的日期应填写取得该响应的 UTC 日期。`--save-raw` 可省略，原始响应含本项目不需要的人名等字段。

```sh
python3.13 tools/fetch_openalex.py --split dev --out runs/dev-new.json --save-raw runs/dev-raw.json
python3.13 tools/fetch_openalex.py --split dev --raw runs/dev-raw.json --retrieved 2026-12-30 --out runs/dev-copy.json
```

处理后续切片时，用 `--earlier` 依次传入此前所有精简快照的路径。该脚本只用于重采和标准化。离线复核无需联网，项目不附原始 API 响应。
