-- window: 10s
-- kind: invariant
-- severity: high
-- schema: 1
SELECT request_id AS key, route, function, code_loc, release, count(*) AS n, list(request_id)[1:5] AS sample_ids
FROM events
WHERE total IS NOT NULL AND total <> subtotal - discount_amount
GROUP BY ALL
