-- Monthly aggregate: company x area x month x hour x dow (non-empty groups only).
SELECT company, area, month, hour, dow, day_type,
       sum(COLUMNS(* EXCLUDE (company, area, zone_id, month, hour, dow, day_type))) AS "\0"
FROM trip_metrics
GROUP BY company, area, month, hour, dow, day_type
ORDER BY company, area, month, hour, dow, day_type;
