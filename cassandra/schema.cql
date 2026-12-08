CREATE KEYSPACE IF NOT EXISTS prague
WITH replication = {
  'class': 'NetworkTopologyStrategy',
  'dc1': 1
}
AND durable_writes = true;

CREATE TABLE IF NOT EXISTS prague.segments_by_id (
  globalid text,
  objectid int,
  usek_naz text,
  dalnice int,
  tridasil int,
  tridamk int,
  typkomunik int,
  id_poskyt int,
  mkn text,
  smerovost int,
  shape_length double,
  PRIMARY KEY (globalid)
);

CREATE TABLE IF NOT EXISTS prague.segments_by_mkn (
  mkn text,
  globalid text,
  objectid int,
  usek_naz text,
  dalnice int,
  tridasil int,
  tridamk int,
  typkomunik int,
  id_poskyt int,
  smerovost int,
  shape_length double,
  PRIMARY KEY ((mkn), globalid)
);

CREATE TABLE IF NOT EXISTS prague.segments_by_type (
  typkomunik int,
  shape_length double,
  globalid text,
  objectid int,
  usek_naz text,
  dalnice int,
  tridasil int,
  tridamk int,
  id_poskyt int,
  mkn text,
  smerovost int,
  PRIMARY KEY ((typkomunik), shape_length, globalid)
) WITH CLUSTERING ORDER BY (shape_length DESC, globalid ASC);
