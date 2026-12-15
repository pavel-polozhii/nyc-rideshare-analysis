-- Zone lookup -> area. Needs temp tables airports(zone_id), unknown_ids(zone_id), borough_area(borough, area),
-- area_names(airports, unknown) loaded from config/settings.yaml. A row with area NULL maps to nothing.
CREATE OR REPLACE TEMP TABLE zone_area AS
SELECT
    l.LocationID AS zone_id,
    l.Zone       AS zone,
    l.Borough    AS borough,
    CASE
        WHEN l.LocationID IN (SELECT zone_id FROM airports)    THEN n.airports
        WHEN l.LocationID IN (SELECT zone_id FROM unknown_ids) THEN n.unknown
        ELSE b.area
    END AS area
FROM read_csv($lookup) AS l
CROSS JOIN area_names AS n
LEFT JOIN borough_area AS b ON b.borough = l.Borough;
