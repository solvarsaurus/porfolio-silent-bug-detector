-- Per-window aggregates per (release, route, function, segment, metric), long format.
-- segment = customer_segment|promo_code|campaign|cart_size_bucket ('-' for a missing fact): like-with-like.
-- A metric row exists only when the window holds at least one input row for it.
WITH g AS (
    SELECT
        release,
        route,
        function,
        concat_ws('|', coalesce(customer_segment, '-'), coalesce(promo_code, '-'),
                  coalesce(campaign, '-'), coalesce(cart_size_bucket, '-')) AS segment,
        count(*) AS n_all,
        avg(total)::DOUBLE AS mean_total,
        count(total) AS n_total,
        avg(discount_rate)::DOUBLE AS mean_discount_rate,
        count(discount_rate) AS n_rate,
        (sum(refund_amount) FILTER (WHERE paid_amount IS NOT NULL)
            / nullif(sum(paid_amount) FILTER (WHERE refund_amount IS NOT NULL), 0))::DOUBLE AS refund_rate,
        count(*) FILTER (WHERE refund_amount IS NOT NULL AND paid_amount IS NOT NULL) AS n_refund,
        avg(CASE WHEN auth_result <> 'ok' THEN 1.0 ELSE 0.0 END) FILTER (WHERE auth_result IS NOT NULL) AS login_fail_rate,
        count(auth_result) AS n_auth,
        avg(CASE WHEN error IS NOT NULL THEN 1.0 ELSE 0.0 END) FILTER (WHERE status_code IS NOT NULL) AS error_rate,
        count(status_code) AS n_req,
        quantile_cont(duration_ms, 0.95) AS p95_latency_ms,
        count(duration_ms) AS n_dur
    FROM events
    GROUP BY ALL
)
SELECT release, route, function, segment, metric, value, n FROM (
    SELECT *, 'count' AS metric, n_all::DOUBLE AS value, n_all AS n FROM g
    UNION ALL SELECT *, 'mean_total', mean_total, n_total FROM g WHERE n_total > 0
    UNION ALL SELECT *, 'mean_discount_rate', mean_discount_rate, n_rate FROM g WHERE n_rate > 0
    UNION ALL SELECT *, 'refund_rate', refund_rate, n_refund FROM g WHERE n_refund > 0
    UNION ALL SELECT *, 'login_fail_rate', login_fail_rate, n_auth FROM g WHERE n_auth > 0
    UNION ALL SELECT *, 'error_rate', error_rate, n_req FROM g WHERE n_req > 0
    UNION ALL SELECT *, 'p95_latency_ms', p95_latency_ms, n_dur FROM g WHERE n_dur > 0
)
ORDER BY release, route, function, segment, metric
