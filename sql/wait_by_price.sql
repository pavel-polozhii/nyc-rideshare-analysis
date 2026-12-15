-- Monthly wait_by_price: waits split by the price band of the trip (docs/prepare.md, "Price band").
-- Needs trips, params, price_pair, $band_order (the bands in sort order). A trip is banded by its fare over the median
-- fare of its own company's same-trip cell; every other trip is 'unbanded', so the bands add up to by_area.
WITH cells AS (
    SELECT t.company, zone_id, do_zone, hour, day_type, dist_bin,
           count(*) AS cell_n, quantile_cont(fare, 0.5) AS cell_median
    FROM trips AS t
    WHERE t.same_eligible AND t.company IN (SELECT company FROM price_pair)
    GROUP BY t.company, zone_id, do_zone, hour, day_type, dist_bin
), banded AS (
    SELECT t.company, t.area, t.month, t.hour, t.day_type, t.wait_reason, t.wait_s,
           CASE
               WHEN NOT t.same_eligible OR c.cell_n IS NULL OR c.cell_n < p.band_cell_min_trips OR c.cell_median = 0 THEN 'unbanded'
               WHEN t.fare / c.cell_median < p.low_below THEN 'low'
               WHEN t.fare / c.cell_median >= p.high_from THEN 'high'
               ELSE 'normal'
           END AS price_band
    FROM trips AS t
    CROSS JOIN params AS p
    LEFT JOIN cells AS c
           ON c.company = t.company AND c.zone_id = t.zone_id AND c.do_zone = t.do_zone
          AND c.hour = t.hour AND c.day_type = t.day_type AND c.dist_bin = t.dist_bin
)
SELECT company, area, month, hour, day_type, price_band,
       count(*) FILTER (WHERE wait_reason IS NULL)::BIGINT AS wait_n,
       count(*) FILTER (WHERE wait_reason IS NULL AND wait_s > (SELECT long_wait_s FROM params))::BIGINT AS wait_over_10m
FROM banded
GROUP BY company, area, month, hour, day_type, price_band
ORDER BY company, area, month, hour, day_type, list_position($band_order, price_band);
