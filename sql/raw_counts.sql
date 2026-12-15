-- Rows of one raw file per license code (all codes, also those that are dropped).
CREATE OR REPLACE TEMP TABLE raw_counts AS
SELECT hvfhs_license_num AS code, count(*) AS n
FROM read_parquet($raw_file)
GROUP BY hvfhs_license_num;
