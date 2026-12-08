// Jedinečné identifikátory pochádzajú zo zdrojových GTFS súborov.
CREATE CONSTRAINT stop_stop_id_unique IF NOT EXISTS
FOR (s:Stop) REQUIRE s.stop_id IS UNIQUE;

CREATE CONSTRAINT route_route_id_unique IF NOT EXISTS
FOR (r:Route) REQUIRE r.route_id IS UNIQUE;

CREATE INDEX stop_name_index IF NOT EXISTS
FOR (s:Stop) ON (s.stop_name);

// edge_key vytvára importér z logického kľúča vzťahu. MERGE ho používa
// na idempotentné zápisy bez závislosti od interných Neo4j ID.
