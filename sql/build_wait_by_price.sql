-- Sheet table wait_by_price: monthly files of the window months and the year-ago month, concatenated,
-- with `period` after `month`. $files = list of CSV paths, $year_ago = the year-ago month or NULL,
-- $band_order = price bands in their sort order.
SELECT company, area, month, CASE WHEN month = $year_ago THEN 'year_ago' ELSE 'window' END AS period,
       * EXCLUDE (company, area, month)
FROM read_csv($files, header = true, auto_type_candidates = ['BIGINT', 'DOUBLE', 'VARCHAR'])
ORDER BY company, area, month, hour, day_type, list_position($band_order, price_band);
