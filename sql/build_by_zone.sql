-- Sheet table by_zone: monthly by_zone files summed over the window months.
SELECT company, zone_id, hour, day_type, sum(COLUMNS(* EXCLUDE (company, zone_id, hour, day_type))) AS "\0"
FROM read_csv($files, header = true, auto_type_candidates = ['BIGINT', 'DOUBLE', 'VARCHAR'])
GROUP BY company, zone_id, hour, day_type
ORDER BY company, zone_id, hour, day_type;
