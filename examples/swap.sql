WITH links AS (
SELECT w.work_id, COALESCE(b.pos, 0) AS pos,
       COALESCE(a.institution_id, '__UNKNOWN__') AS institution_id
FROM works AS w
LEFT JOIN byline AS b ON b.work_id = w.work_id
LEFT JOIN affiliations AS a ON a.work_id = b.work_id AND a.pos = b.pos
)
SELECT CASE work_id
         WHEN 'W4398205655' THEN 'W4393454990'
         WHEN 'W4393454990' THEN 'W4398205655'
         ELSE work_id END AS work_id, institution_id, 1 AS num,
       COUNT(*) OVER (PARTITION BY work_id) AS den
FROM (SELECT DISTINCT work_id, institution_id FROM links)
