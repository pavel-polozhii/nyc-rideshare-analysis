-- The 13 metrics as per-trip contributions: summing a column over any group gives that group's metric.
-- Column order is the metric order of the contract. Needs trips and params.
CREATE OR REPLACE TEMP TABLE trip_metrics AS
SELECT
    company, area, zone_id, month, hour, dow, day_type,
    1::BIGINT AS trips,
    (wait_reason IS NULL)::BIGINT AS wait_n,
    CASE WHEN wait_reason IS NULL THEN wait_s ELSE 0 END::DOUBLE AS wait_sum_s,
    (wait_reason IS NULL AND wait_s > p.long_wait_s)::BIGINT AS wait_over_10m,
    (pickup_reason IS NULL)::BIGINT AS pickup_n,
    CASE WHEN pickup_reason IS NULL THEN pickup_s ELSE 0 END::DOUBLE AS pickup_sum_s,
    (pickup_reason IS NULL AND pickup_s > p.long_wait_s)::BIGINT AS pickup_over_10m,
    (money_reason IS NULL)::BIGINT AS money_n,
    CASE WHEN money_reason IS NULL THEN fare ELSE 0 END::DOUBLE AS fare_sum,
    CASE WHEN money_reason IS NULL THEN pay ELSE 0 END::DOUBLE AS driver_pay_sum,
    CASE WHEN money_reason IS NULL THEN tips ELSE 0 END::DOUBLE AS tips_sum,
    (money_reason IS NULL AND tips > 0)::BIGINT AS trips_with_tip,
    CASE WHEN money_reason IS NULL THEN miles ELSE 0 END::DOUBLE AS miles_sum
FROM trips CROSS JOIN params AS p;
