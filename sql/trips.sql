-- One row per trip of a known company, with the reason it is left out of each measure (NULL = counted)
-- and the flags; also what the price tables need: dropoff zone, shared flag, distance bin, same_eligible
-- (money_ok and not shared; docs/prepare.md). Temp tables from config/settings.yaml: params, companies, weekend, unknown_ids, zone_area.
CREATE OR REPLACE TEMP TABLE trips AS
WITH t AS (
    SELECT
        c.name AS company,
        c.wait_from,
        za.area,
        r.PULocationID AS zone_id,
        r.DOLocationID AS do_zone,
        r.shared_request_flag AS shared_flag,
        r.request_datetime AS req,
        r.on_scene_datetime AS on_scene,
        r.pickup_datetime AS pickup,
        r.access_a_ride_flag AS aar,
        r.base_passenger_fare AS fare,
        r.driver_pay AS pay,
        r.tips,
        r.trip_miles AS miles
    FROM read_parquet($raw_file) AS r
    JOIN companies AS c ON c.code = r.hvfhs_license_num
    LEFT JOIN zone_area AS za ON za.zone_id = r.PULocationID
), s AS (
    SELECT *,
        epoch(on_scene) - epoch(req) AS wait_s,
        epoch(pickup) - epoch(req) AS pickup_s
    FROM t
), r AS (
    SELECT s.*,
        CASE
            WHEN p.file_month < wait_from              THEN 'wait_not_comparable'
            WHEN on_scene IS NULL                      THEN 'wait_no_on_scene'
            WHEN year(on_scene) = p.epoch_year         THEN 'wait_epoch_on_scene'
            WHEN aar = p.aar_yes                       THEN 'wait_access_a_ride'
            WHEN on_scene < req                        THEN 'wait_before_request'
            WHEN wait_s > p.max_time_s                 THEN 'wait_over_max'
        END AS wait_reason,
        CASE
            WHEN pickup IS NULL                        THEN 'pickup_no_pickup'
            WHEN aar = p.aar_yes                       THEN 'pickup_access_a_ride'
            WHEN pickup < req                          THEN 'pickup_before_request'
            WHEN pickup_s > p.max_time_s               THEN 'pickup_over_max'
        END AS pickup_reason,
        CASE
            WHEN fare IS NULL OR pay IS NULL OR tips IS NULL THEN 'money_null'
            WHEN fare < 0                              THEN 'money_negative_fare'
            WHEN pay < 0                               THEN 'money_negative_pay'
            WHEN miles IS NULL OR miles <= 0           THEN 'money_no_miles'
        END AS money_reason,
        coalesce(shared_flag = p.shared_yes, false) AS shared,
        CASE WHEN miles > 0 THEN floor(miles / p.distance_bin_miles)::BIGINT END AS dist_bin,
        p.file_month AS month
    FROM s CROSS JOIN params AS p
)
SELECT
    company, area, zone_id, do_zone, month,
    hour(req) AS hour,
    isodow(req) AS dow,
    CASE WHEN isodow(req) IN (SELECT dow FROM weekend) THEN 'weekend' ELSE 'weekday' END AS day_type,
    wait_s, pickup_s, fare, pay, tips, miles, shared, dist_bin,
    money_reason IS NULL AND NOT shared AS same_eligible,
    wait_reason, pickup_reason, money_reason,
    coalesce(money_reason IS NULL AND pay > fare, false) AS driver_pay_over_fare,
    coalesce(pickup < req, false) AS pickup_before_request,
    strftime(req, '%Y-%m') <> month AS request_other_month,
    zone_id IN (SELECT zone_id FROM unknown_ids) AS zone_unknown
FROM r;
