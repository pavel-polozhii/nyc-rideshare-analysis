-- Monthly aggregate: company x pickup zone x hour x day_type (non-empty groups only).
SELECT company, zone_id, hour, day_type,
       sum(COLUMNS(* EXCLUDE (company, area, zone_id, month, hour, dow, day_type))) AS "\0"
FROM trip_metrics
GROUP BY company, zone_id, hour, day_type
ORDER BY company, zone_id, hour, day_type;
