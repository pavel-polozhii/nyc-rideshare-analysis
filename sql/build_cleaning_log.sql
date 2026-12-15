-- Sheet table cleaning_log: monthly logs of the window and trend months, concatenated.
SELECT * FROM read_csv($files, header = true, auto_type_candidates = ['BIGINT', 'DOUBLE', 'VARCHAR'])
ORDER BY month, company, kind, reason;
