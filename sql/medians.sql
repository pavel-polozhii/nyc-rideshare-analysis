-- Exact medians of wait and time to pickup for one file month, by company and slice (docs/analysis.md).
-- Needs temp tables `trips` (sql/trips.sql) and `time_bands`(label, day_type, lo, hi) from config/settings.yaml.
-- A trip counts for a measure only when its reason is NULL; a company with no counted trips gives no row.
WITH counted AS (
    SELECT 'wait' AS measure, company, month, area, day_type, hour, wait_s AS s FROM trips WHERE wait_reason IS NULL
    UNION ALL
    SELECT 'pickup', company, month, area, day_type, hour, pickup_s FROM trips WHERE pickup_reason IS NULL
), sliced AS (
    SELECT measure, company, month, 'all' AS slice_kind, 'All' AS slice, s FROM counted
    UNION ALL
    SELECT measure, company, month, 'area', area, s FROM counted WHERE area IS NOT NULL
    UNION ALL
    SELECT c.measure, c.company, c.month, 'time_band', b.label, c.s
    FROM counted AS c JOIN time_bands AS b ON b.day_type = c.day_type AND c.hour BETWEEN b.lo AND b.hi
)
SELECT measure, company, month, slice_kind, slice,
       count(*)::BIGINT AS n,
       round(quantile_cont(s, 0.5))::BIGINT AS median_s
FROM sliced
GROUP BY ALL;
