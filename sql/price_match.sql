-- Monthly price_match: Lyft vs Uber fares on the same trips (docs/prepare.md, "Same trip", "Price match").
-- Needs trips, params, price_pair(side 'a'|'b', company), dist_bands(lo, label), hour_bands(lo, label).
-- Generic names: a = first company of prices.pair, b = second; prepare renames them to the company names.
WITH cells AS (
    SELECT area, zone_id, do_zone, hour, day_type, dist_bin,
           count(*) FILTER (WHERE t.company = a.company) AS a_n,
           count(*) FILTER (WHERE t.company = b.company) AS b_n,
           sum(fare) FILTER (WHERE t.company = a.company) AS a_fare,
           sum(fare) FILTER (WHERE t.company = b.company) AS b_fare,
           sum(pay) FILTER (WHERE t.company = a.company) AS a_pay,
           sum(pay) FILTER (WHERE t.company = b.company) AS b_pay
    FROM trips AS t
    JOIN price_pair AS a ON a.side = 'a'
    JOIN price_pair AS b ON b.side = 'b'
    WHERE t.same_eligible AND t.company IN (a.company, b.company)
    GROUP BY area, zone_id, do_zone, hour, day_type, dist_bin
), matched AS (
    SELECT c.*, dist_bin * p.distance_bin_miles AS dist_edge
    FROM cells AS c CROSS JOIN params AS p
    WHERE a_n >= p.min_trips_each AND b_n >= p.min_trips_each
)
SELECT p.file_month AS month, m.area, d.label AS dist_band, h.label AS hour_band, m.day_type,
       sum(a_n)::BIGINT AS a_n,
       sum(a_fare)::DOUBLE AS a_fare_sum,
       sum(a_n * b_fare / b_n)::DOUBLE AS b_fare_at_a_mix_sum,
       sum(a_pay)::DOUBLE AS a_pay_sum,
       sum(a_n * b_pay / b_n)::DOUBLE AS b_pay_at_a_mix_sum
FROM matched AS m
CROSS JOIN params AS p
ASOF JOIN dist_bands AS d ON m.dist_edge >= d.lo
ASOF JOIN hour_bands AS h ON m.hour >= h.lo
GROUP BY p.file_month, m.area, d.label, h.label, m.day_type
ORDER BY month, area, dist_band, hour_band, day_type;
