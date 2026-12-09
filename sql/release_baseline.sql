-- Baseline for shift rules: per (release, window_s, route, function, segment, metric), the median and MAD of the
-- PREVIOUS release's window aggregates. Releases are ordered by first-seen window (stored history + this window).
CREATE OR REPLACE TEMP VIEW release_baseline AS
WITH rel AS (
    SELECT release, min(window_start) AS first_seen
    FROM (SELECT release, window_start FROM windows_agg UNION ALL SELECT release, window_start FROM current_agg)
    GROUP BY release
),
prev AS (
    SELECT release, lag(release) OVER (ORDER BY first_seen, release) AS prev_release FROM rel
),
hist AS (
    SELECT p.release, a.window_s, a.route, a.function, a.segment, a.metric, a.value
    FROM prev p JOIN windows_agg a ON a.release = p.prev_release
),
med AS (
    SELECT release, window_s, route, function, segment, metric, median(value) AS base_median, count(*) AS base_windows
    FROM hist GROUP BY ALL
)
SELECT m.release, m.window_s, m.route, m.function, m.segment, m.metric, m.base_median,
       median(abs(h.value - m.base_median)) AS base_mad, m.base_windows
FROM med m JOIN hist h USING (release, window_s, route, function, segment, metric)
GROUP BY ALL
