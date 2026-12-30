SELECT 
    w.work_id,
    COALESCE(a.institution_id, '__UNKNOWN__') AS institution_id,
    COUNT(*) AS num,
    SUM(COUNT(*)) OVER (PARTITION BY w.work_id) AS den
FROM 
    works w
LEFT JOIN byline b ON w.work_id = b.work_id
LEFT JOIN affiliations a ON b.work_id = a.work_id AND b.pos = a.pos
GROUP BY 
    w.work_id, 
    COALESCE(a.institution_id, '__UNKNOWN__')