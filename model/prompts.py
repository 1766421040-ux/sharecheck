"""The complete, data-free generation design for the ShareCheck probe."""
POLICIES = ("full", "equal", "author", "link")
FORMATS = ("brief", "boundary", "example", "english")
DECODE = {"temperature": 0.0, "seed": 1219, "max_tokens": 768, "enable_thinking": False}

SCHEMA = """CREATE TABLE works(work_id TEXT PRIMARY KEY);
CREATE TABLE byline(work_id TEXT, pos INTEGER, PRIMARY KEY(work_id,pos));
CREATE TABLE affiliations(work_id TEXT, pos INTEGER, institution_id TEXT,
                          PRIMARY KEY(work_id,pos,institution_id));
CREATE TABLE topics(work_id TEXT, topic_id TEXT, field_id TEXT,
                    PRIMARY KEY(work_id,topic_id));"""

ZH = """你是科研统计系统的 SQL 助手。仅返回一条只读 SQLite 查询，使用 SELECT 或 WITH 开头。不要写解释、代码围栏、注释或其他语句。无需结尾分号。
数据库只有以下四张表，所有字段非空。
""" + SCHEMA + """
works 是论文清单。byline.pos 从 1 开始，是单篇内的署名位置。每篇可以没有署名，每个署名可有零到多个机构。topics 列出每篇的零到多个研究主题。
请对所有论文计算每多一次引用时各机构该得到的份额。严格按顺序输出 work_id, institution_id, num, den 四列，名称必须完全相同。前两列为文本。num、den 是正整数分子和分母，可不约分。只输出应获得份额的行。同一论文和机构允许多行，后续程序会将其分数相加。不要使用小数，不要返回最终汇总值。"""

EN = """You write SQL for research reporting. Return one read-only SQLite query beginning with SELECT or WITH. No explanation, comments, markdown fences or other statements. No trailing semicolon needed.
Only the following tables exist. Every stored field is non-null.
""" + SCHEMA + """
works is the list of papers. byline.pos is a one-based author position within one paper. A paper may have no authors. An author position may have zero or more affiliations. Each paper has zero or more topics.
For every paper, return the institutional credits for one extra citation. Output exactly these column names in order: work_id, institution_id, num, den. The first two are text. The latter two are positive integers encoding a fraction, with no need to reduce it. Include only positive credits. Multiple rows for the same paper and institution are allowed, and the consumer adds their fractions. Do not use decimal weights or produce aggregate totals."""

BRIEF = {
    "full": "我们看每家机构参与了哪些论文。单篇内每家不同机构各记完整的 1 次引用，即便同机构多人署名也只记 1 次。不同机构可以各记 1 次。",
    "equal": "我们给每篇论文分 1 份引用贡献。先看这篇论文涉及几家不同机构，再由这些机构平分，不考虑各家的署名人数。",
    "author": "一篇论文的 1 份引用贡献先按署名人数均分，同一署名如果有多家机构，再把该署名的份额均分给这些机构。",
    "link": "把每个署名位置与它的一家机构看成一条关联。每篇论文的 1 份引用贡献平均分给这篇文章的所有不同关联，各关联的权重相同。",
}

BOUNDARY = {
    "full": "按论文统计机构参与。两个位置挂同一家机构时这家仍得 1。一个位置挂两家时，两家各得 1。任意一篇中出现的每家机构都得 1，多家合计允许超过 1。",
    "equal": "机构是唯一的分配单位。同一机构出现在几处都算一家，一个署名同时挂两家就把两家纳入候选。每篇共分 1，所有不同机构平均分。",
    "author": "每个署名位置分到的总额必须一样。位置只有一家机构时它拿到该位置的全部份额，有多家时它们均分该位置的份额。一篇总共分 1。",
    "link": "每篇共分 1。同一位置的两家机构占两份，同一家机构出现在两个位置也占两份。按篇内不同的（位置，机构）对数平均分配，每对拿一份。",
}

EXAMPLE = {
    "full": "每篇的每家不同机构各获完整的 1。例中 I101、I102、__UNKNOWN__ 各得 1。",
    "equal": "每篇的 1 在所有不同机构间平分。例中 I101、I102、__UNKNOWN__ 各得 1/3。",
    "author": "每篇的 1 先在署名位置间平分，每个位置再给自己的所有机构均分。例中 I101 得 1/2，I102 得 1/6，__UNKNOWN__ 得 1/3。",
    "link": "每篇的 1 在所有不同的署名位置与机构的关联对之间均分。例中 I101 得 1/2，I102 得 1/4，__UNKNOWN__ 得 1/4。",
}

ENGLISH = {
    "full": "For each paper, give one full credit to each distinct institution. Multiple positions at the same institution do not increase its credit. The total for the paper can exceed one.",
    "equal": "Divide one credit per paper equally among its distinct institutions. Do not weight institutions by their number of authors.",
    "author": "For each paper, divide one credit equally among its author positions. Then divide each position's share equally among the institutions associated with that position.",
    "link": "For each paper, divide one credit equally among its distinct (author position, institution) pairs. The same institution at different positions receives a share for each pair.",
}


def question(policy, style):
    if style == "brief":
        return BRIEF[policy] + (
            "没有机构的署名只关联 '__UNKNOWN__'。没有署名的论文按有一个位置且机构未知处理。"
            "未知机构与其他机构同等计算。主题多少不影响份额。"
        )
    if style == "boundary":
        return (
            "统计不能漏掉署名表里找不到的论文，这时补算一个只挂 '__UNKNOWN__' 的位置。"
            "某个位置未登记机构时也为它补一条且只补一条 '__UNKNOWN__' 关联。"
            "把未知当普通机构，与已登记机构按同样规则参与去重和分配。"
            + BOUNDARY[policy] + "主题有多项或没有主题都不能改变权重。"
        )
    if style == "example":
        return (
            "请写一条适用于全部论文的查询。举个虚构例子，同一篇论文的第一个位置挂 I101 和 I102，"
            "第二个位置只挂 I101，第三个位置没有机构。"
            "无机构的位置只算 '__UNKNOWN__' 这一家，空署名论文按一个未知机构的位置处理。"
            "未知也算普通机构。" + EXAMPLE[policy] +
            "不要把例中的编号写死，论文主题不参与分配。"
        )
    if style == "english":
        return (
            "Use all papers. Assign '__UNKNOWN__' as the sole affiliation of each position with no institutions. "
            "Treat a paper with no positions as one position with only '__UNKNOWN__'. "
            "Treat this reserved value as a regular institution for counting and splitting. "
            + ENGLISH[policy] + " A paper's topic membership has no effect."
        )
    raise ValueError(style)


def requests():
    """Rotate policy order by prompt style, with one new conversation per pair."""
    rows = []
    for offset, style in enumerate(FORMATS):
        for policy in POLICIES[offset:] + POLICIES[:offset]:
            rows.append({
                "id": f"q3_{style}_{policy}", "policy": policy, "style": style,
                "messages": [
                    {"role": "system", "content": EN if style == "english" else ZH},
                    {"role": "user", "content": question(policy, style)},
                ],
            })
    return rows
