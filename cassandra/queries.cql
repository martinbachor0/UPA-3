SELECT *
FROM prague.segments_by_id
WHERE globalid = '{9DF26152-3CA0-4FA2-B124-EC1C18A5CA27}';

SELECT *
FROM prague.segments_by_mkn
WHERE mkn = 'NN7781';

SELECT globalid, objectid, usek_naz, shape_length
FROM prague.segments_by_type
WHERE typkomunik = 3
LIMIT 5;

SELECT globalid, objectid, usek_naz, shape_length
FROM prague.segments_by_type
WHERE typkomunik = 3
  AND shape_length >= 100
  AND shape_length < 500
LIMIT 10;
