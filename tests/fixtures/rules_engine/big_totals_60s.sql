-- window: 60s
-- kind: shift
-- severity: low
-- schema: 1
-- consecutive: 2
SELECT 'big' AS key, any_value(route) AS route, any_value(function) AS function, any_value(code_loc) AS code_loc,
       any_value(release) AS release, count(*) AS n, list(request_id ORDER BY request_id)[1:5] AS sample_ids
FROM events
WHERE total > 150
HAVING count(*) > 0
