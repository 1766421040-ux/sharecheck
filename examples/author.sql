WITH links AS (
SELECT w.work_id, COALESCE(b.pos, 0) AS pos,
       COALESCE(a.institution_id, '__UNKNOWN__') AS institution_id
FROM works AS w
LEFT JOIN byline AS b ON b.work_id = w.work_id
LEFT JOIN affiliations AS a ON a.work_id = b.work_id AND a.pos = b.pos
)
SELECT a.work_id, a.institution_id, 1 AS num,
       b.n * COUNT(*) OVER (PARTITION BY a.work_id, a.pos) AS den
FROM links AS a JOIN (SELECT work_id, COUNT(DISTINCT pos) AS n
                      FROM links GROUP BY work_id) AS b
ON b.work_id = a.work_id
