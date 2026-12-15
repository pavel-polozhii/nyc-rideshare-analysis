-- Sheet table by_area: monthly by_area files of the window months and the year-ago month, concatenated,
-- with `period` after `month`. $files = list of CSV paths, $year_ago = the year-ago month or NULL.
SELECT company, area, month, CASE WHEN month = $year_ago THEN 'year_ago' ELSE 'window' END AS period,
       hour, dow, day_type, * EXCLUDE (company, area, month, hour, dow, day_type)
FROM read_csv($files, header = true, auto_type_candidates = ['BIGINT', 'DOUBLE', 'VARCHAR'])
ORDER BY company, area, month, hour, dow, day_type;
