-- Cleaning log of one month. Needs raw_counts, trips, companies, params.
WITH excluded_reasons(reason) AS (VALUES
    ('wait_not_comparable'), ('wait_no_on_scene'), ('wait_epoch_on_scene'), ('wait_access_a_ride'),
    ('wait_before_request'), ('wait_over_max'),
    ('pickup_no_pickup'), ('pickup_access_a_ride'), ('pickup_before_request'), ('pickup_over_max'),
    ('money_null'), ('money_negative_fare'), ('money_negative_pay'), ('money_no_miles')
), excluded AS (
    SELECT company, wait_reason AS reason FROM trips
    UNION ALL SELECT company, pickup_reason FROM trips
    UNION ALL SELECT company, money_reason FROM trips
), flagged AS (
    SELECT company, reason, count(*) FILTER (WHERE is_set) AS n
    FROM (UNPIVOT trips ON driver_pay_over_fare, pickup_before_request, request_other_month, zone_unknown
          INTO NAME reason VALUE is_set)
    GROUP BY company, reason
), flag_reasons(reason) AS (VALUES
    ('driver_pay_over_fare'), ('pickup_before_request'), ('request_other_month'), ('zone_unknown')
)
SELECT p.file_month AS month, 'all' AS company, 'in' AS kind, 'all' AS reason, sum(n)::BIGINT AS rows
FROM raw_counts CROSS JOIN params AS p GROUP BY p.file_month
UNION ALL
SELECT p.file_month, code, 'dropped', 'other_company', n::BIGINT
FROM raw_counts CROSS JOIN params AS p WHERE code NOT IN (SELECT code FROM companies)
UNION ALL
SELECT p.file_month, c.name, 'kept', 'all', (SELECT count(*) FROM trips x WHERE x.company = c.name)::BIGINT
FROM companies AS c CROSS JOIN params AS p
UNION ALL
SELECT p.file_month, c.name, 'excluded', e.reason,
       (SELECT count(*) FROM excluded x WHERE x.company = c.name AND x.reason = e.reason)::BIGINT
FROM companies AS c CROSS JOIN excluded_reasons AS e CROSS JOIN params AS p
UNION ALL
SELECT p.file_month, c.name, 'flag', f.reason,
       coalesce((SELECT n FROM flagged x WHERE x.company = c.name AND x.reason = f.reason), 0)::BIGINT
FROM companies AS c CROSS JOIN flag_reasons AS f CROSS JOIN params AS p
ORDER BY 1, 2, 3, 4;
