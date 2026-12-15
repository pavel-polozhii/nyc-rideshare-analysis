-- Sheet table price_match: monthly files of the window months and the year-ago month, concatenated,
-- with `period` after `month`. $files = list of CSV paths, $year_ago = the year-ago month or NULL.
SELECT month, CASE WHEN month = $year_ago THEN 'year_ago' ELSE 'window' END AS period,
       * EXCLUDE (month)
FROM read_csv($files, header = true, auto_type_candidates = ['BIGINT', 'DOUBLE', 'VARCHAR'])
ORDER BY month, area, dist_band, hour_band, day_type;
