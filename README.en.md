# ShareCheck · Who gets credit for a citation?

[中文](README.md) · **English** · [Offline reproduction](docs/REPRODUCE.md) · [SQL interface](docs/CONTRACT.md)

**[Probe a citation (Chinese demo)](https://1766421040-ux.github.io/1766421040-ux/replay/sharecheck-sql.html)** · [Model rewrites](https://1766421040-ux.github.io/1766421040-ux/replay/sharecheck.html) · [All projects](https://1766421040-ux.github.io/1766421040-ux/?lang=en#projects)

ShareCheck audits how handwritten or model-generated SQLite queries allocate citations to institutions. Choose a counting rule and it shows **which paper would change a report incorrectly if it received one more citation, and by how much**. The check applies to additive reports with fixed papers, authorships and affiliations.

In the economics snapshot, [W7253587036](https://openalex.org/W7253587036) has no recorded authorships and zero citations. A [handwritten query](examples/no_empty.sql) drops it in an inner join. Other papers still contribute to the unknown institution, so **every current institutional total matches**. Give just this paper one more citation and the unknown group's total should rise from 1443/14 to 1457/14. The query stays at 1443/14.

Run these commands from the repository root with Python 3.10+ and SQLite. The audit works offline with the standard library and no model weights.

```sh
python3 run.py explain --split holdout-econ --policy author --sql-file examples/no_empty.sql
python3 run.py explain --split holdout-econ --policy author --sql-file examples/author.sql
```

The first command reports `W7253587036` and exits with **1** as expected. The Chinese output for `__UNKNOWN__` means “candidate +0, expected +1.” The [reference query](examples/author.sql) uses a left join and preserves the missing position. The second command passes all 200 papers and exits with **0**. Add `--json` for machine-readable output.

**Offline demos** · Save [Citation allocation and SQL](https://raw.githubusercontent.com/1766421040-ux/sharecheck/main/reports/showcase.html) or [Paired model revisions](https://raw.githubusercontent.com/1766421040-ux/sharecheck/main/comparison/replay.html) as an HTML file and open it in a browser. The first lets you change rules and simulate one citation. The second compares draft and revised answers. Both replay archived data. The interactive pages and detailed guides are in Chinese.

![Qwen3-14B revision viewer. Both self-review and feedback arms passed 0 of 15 revisions on the development snapshot.](docs/preview.png)

The viewer opens on the development snapshot. Choose `q3_example_link` and switch to economics to see how the model drops the same zero-citation paper.

## One paper separates four counting rules

Deduplicating records by primary key still leaves a choice about how much each institution gets. Run `python3 run.py clarify` to find [W4401683907](https://openalex.org/W4401683907) in the development snapshot. The first and third authorship positions list only A. The second lists A and B. This single paper distinguishes all six pairs of rules.

| Rule | Policy | A gains | B gains |
| --- | --- | ---: | ---: |
| Give every participating institution full credit | `full` | 1 | 1 |
| Divide equally among distinct institutions | `equal` | 1/2 | 1/2 |
| Divide among authorship positions, then among institutions at each position | `author` | 5/6 | 1/6 |
| Give each authorship–institution link equal weight | `link` | 3/4 | 1/4 |

Under `author`, A gets 1/3 + 1/6 + 1/3. Under `link`, three of four links lead to A. Both allocations sum to one, so checking the total cannot tell which denominator the query used. ShareCheck finds the fewest papers needed to distinguish the rules the data can separate. It reports unresolved pairs and leaves the choice to the user.

The candidate cannot read citation counts. It returns `work_id, institution_id, num, den` with positive integer numerators and denominators. ShareCheck adds the fractions exactly for each paper and institution, then compares them with an independent Python calculation from the nested authorship data. Missing affiliations map to `__UNKNOWN__`. A paper without authorship records gets one synthetic position in that group.

Let $A$ be the allocation matrix, with institutions as rows and papers as columns. For citation counts $c$, the report is $Ac$. Adding one citation to paper $i$ changes the report by $A(c+e_i)-Ac=Ae_i$, exactly column $i$. **Matching every column guarantees matching totals for every nonnegative integer citation vector on these fixed relations.** Changes to the relations require a new check. Filtering by citations, ranking and rounding fall outside the guarantee. [Derivation and API](docs/CONTRACT.md) · [Related work](docs/RELATED.md)

## How much do simpler checks catch?

The [handwritten benchmark](experiments/protocol-v1.md) pairs four reference queries with four target policies and adds eight deliberately faulty variants. The 24 combinations across three held-out snapshots give 72 evaluations. In 59, the per-paper institutional shares differ from the target.

| Check | Detected out of 59 | Missed |
| --- | ---: | ---: |
| Grand total alone | 34 | 25 |
| Current totals by institution | 58 | 1 |
| Current totals plus grand total, total per paper and institution set per paper | 59 | 0 |
| Exact shares per paper and institution | 59 | 0 |

The combined and exact checks detected the same 59 errors. The exact check also quantifies each discrepancy and characterizes what happens as citation counts change. Deliberate policy mismatches make this benchmark unsuitable for estimating real-world error rates. [Results and stress tests](docs/RESULTS.md)

## Does an executable revision allocate credit correctly?

A local Qwen3-14B run (MLX, 4-bit) produced **16 initial answers and 30 revisions**. The first round used four prompt variants for each of four policies. On each snapshot, 1 answer passed, 1 allocated credit incorrectly and 14 failed SQLite or output checks. The one comparable failure split by link instead of by authorship and misallocated 111 of 800 papers. Current institutional totals already exposed this error on each full snapshot. [First-round results](model/results.md) · [Raw answers](model/evidence/raw.jsonl)

**A separate one-paper test shows where the combined check can fail.** [W4283583122](examples/qwen-one.json) in the engineering snapshot has zero citations. One position lists two institutions and the other lists a third. The expected shares are 1/4, 1/4 and 1/2. The [same draft](examples/qwen-author.sql) gives each institution 1/3. The institution set, current values and total credit all match. This command returns `combined=true` and `exact=false` and exits with 1. This test is counted separately.

```sh
python3 run.py audit --data examples/qwen-one.json --policy author --sql-file examples/qwen-author.sql
```

The paired study was designed after the first-round scores were known. Each of the 15 drafts that failed on the development snapshot received one revision per arm. Both arms received the same draft and self-review prompt. B also received one piece of feedback from the development snapshot. The original passing answer was carried forward unchanged and excluded from the revision counts.

| Revision prompt | New passes on development | Comparable but wrong | Unsupported |
| --- | ---: | ---: | ---: |
| A · Self-review only | **0/15** | 1 | 14 |
| B · Self-review with feedback | **0/15** | 3 | 12 |

In B, three previously unsupported answers became comparable but wrong, and one moved in the opposite direction. Fourteen feedback messages described interface errors. Only one gave a concrete allocation counterexample. B also consumed 544 more input tokens overall. These data cannot isolate the average effect of a counterexample. Scoring 16 records from each of the initial, A and B sets on four snapshots gives 192 judgments from 46 actual generations. [Paired design](repair/README.md) · [Per-request results](repair/results.md) · [Raw revisions](repair/evidence/raw.jsonl)

### Another way to lose the same paper

B's [`q3_example_link`](repair/evidence/candidates-b.jsonl) uses a left join under the `link` policy. It then filters on `institution_id != '__UNKNOWN__' OR pos IS NOT NULL`. An authorship missing an affiliation still has a position. A paper with no authorship record fails both conditions. This drops the same paper as the handwritten query above. The following macOS or Linux command replays the archived SQL and should exit with 1.

```sh
python3 -c '
import json
with open("repair/evidence/candidates-b.jsonl", encoding="utf-8") as rows:
    print(next(r["sql"] for r in map(json.loads, rows) if r["id"] == "q3_example_link"))
' | python3 run.py explain --split holdout-econ --policy link --sql-file /dev/stdin
```

Replace `holdout-econ` with `holdout-cs` and the same query passes. Every paper in that computer science snapshot has an authorship record. Keep separate regression cases for absent authorships, missing affiliations and zero citations. [Comparison viewer guide](comparison/README.md)

## When only institutional totals are available

If you can simulate adding one citation to each paper in a subset, a [randomized check](docs/PROBES.md) can find a subset with a discrepant response. Repeated halving then isolates a paper. A clean sample is inconclusive because errors can cancel.

A [post hoc study](docs/ANCHOR.md) assumes a fixed nonnegative linear allocation with exact responses. For matching candidates on the development, computer science, economics and engineering snapshots, the anchor method certified equality in **60, 65, 68 and 52** subset queries beyond the baseline, respectively. The general block method took 71, 78, 79 and 67. The anchor counts meet an equality-testing lower bound in an aggregate-only model allowing arbitrary nonnegative rational allocations, no extra support or conservation assumptions and a zero-or-one increment per paper per query. The bound does not cover the cost of locating an error or elapsed time.

```sh
python3 run.py certificate --method anchor --policy author --sql-file examples/author.sql
```

## Data, reproduction and integration

[OpenAlex sources and sampling](sharecheck/assets/SOURCES.md) document four snapshots collected on 30 December 2026, with 200 papers each and 800 in total. CC0 1.0 applies to the metadata. The counting rules are specific to this project. The bundled data retain IDs, authorship relations, topics and citation counts, omitting names, titles and full texts. Live records can change.

```sh
python3 run.py replay --full
python3.13 -I -B repair/pair.py verify
python3.13 -I -B repair/analyze.py --check repair/results.md
python3.13 -I -B comparison/build.py --check
```

The first command recomputes the main experiment and supplements. The next three check extraction from raw revisions, the paired report and the comparison viewer. Replace `python3.13` with any installed Python 3.10+ interpreter. Generating fresh answers requires separate model weights and a compatible runtime.

[Full reproduction and batch scoring](docs/REPRODUCE.md) · [Rescoring the revised SQL](repair/README.md) · [Model environment](model/protocol.md) · [Continuous integration](.github/workflows/replay.yml)

To audit your own data, pass the allocation query with `--sql-file` and a compatible snapshot with `--data`. Isolate untrusted queries in a separate process even with SQLite read-only restrictions and resource limits.
