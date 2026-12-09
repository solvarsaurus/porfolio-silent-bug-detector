-- window: 10s
-- kind: invariant
-- severity: low
-- schema: 1
SELECT request_id AS key, route, function, release, count(*) AS n, list(request_id) AS sample_ids
FROM events GROUP BY ALL
