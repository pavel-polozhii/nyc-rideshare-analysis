-- Sheet table zones: every lookup row with its area and the centroid of its shape.
-- The centroid is taken in the source system, then transformed (always_xy: x = lon, y = lat).
-- Needs zone_area; $shapes is the shapefile path, $source_crs / $target_crs come from settings.
WITH shapes AS (
    SELECT LocationID AS zone_id,
           ST_Transform(ST_Centroid(geom), $source_crs, $target_crs, always_xy := true) AS centre
    FROM ST_Read($shapes)
)
SELECT z.zone_id, z.zone, z.borough, z.area, ST_X(s.centre) AS lon, ST_Y(s.centre) AS lat
FROM zone_area AS z
LEFT JOIN shapes AS s ON s.zone_id = z.zone_id
ORDER BY z.zone_id;
