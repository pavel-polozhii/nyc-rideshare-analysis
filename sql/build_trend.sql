-- Sheet table trend: by_area of the trend months summed over hour and dow, per year.
SELECT company, area, year(strptime(month, '%Y-%m')) AS year,
       sum(COLUMNS(* EXCLUDE (company, area, month, hour, dow, day_type))) AS "\0"
FROM read_csv($files, header = true, auto_type_candidates = ['BIGINT', 'DOUBLE', 'VARCHAR'])
GROUP BY company, area, year(strptime(month, '%Y-%m'))
ORDER BY company, area, year;
