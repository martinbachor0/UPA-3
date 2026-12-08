// Zastávka podľa zdrojového identifikátora.
MATCH (s:Stop {stop_id: 'U1Z1P'})
RETURN s.stop_id, s.stop_name, s.stop_lat, s.stop_lon;

// Linky, ktoré podľa reálnych odchodov v stop_times obsluhujú zastávku.
MATCH (r:Route)-[:SERVES]->(s:Stop {stop_id: 'U953Z102P'})
RETURN r.route_id, r.route_short_name, r.route_long_name
ORDER BY r.route_short_name;

// Nasledujúca zastávka na konkrétnej linke a v konkrétnom smere.
MATCH (s:Stop {stop_id: 'U953Z102P'})
      -[r:NEXT_STOP {route_id: 'L991', direction_id: 0}]->
      (next:Stop)
RETURN next.stop_id, next.stop_name, r.trip_occurrences;

// Spoločné zastávky liniek L21 a L4.
MATCH (r1:Route {route_id: 'L21'})-[:SERVES]->(s:Stop)
MATCH (r2:Route {route_id: 'L4'})-[:SERVES]->(s)
RETURN s.stop_id, s.stop_name
ORDER BY s.stop_name;

// Všeobecné prestupové pravidlá nemajú väzbu na konkrétne spoje.
MATCH (from:Stop)-[t:TRANSFER]->(to:Stop)
RETURN from.stop_id, from.stop_name, to.stop_id, to.stop_name,
       t.transfer_type, t.min_transfer_time, t.max_waiting_time
ORDER BY from.stop_id
LIMIT 20;

// Ide len o najkratšiu topologickú cestu podľa počtu NEXT_STOP hrán,
// nie o garantované dopravné spojenie ani časovo najrýchlejšiu trasu.
MATCH (start:Stop {stop_id: 'U953Z102P'}),
      (finish:Stop {stop_id: 'U713Z102P'})
MATCH path = shortestPath((start)-[:NEXT_STOP*1..10]->(finish))
RETURN [stop IN nodes(path) | stop.stop_id] AS stop_ids,
       length(path) AS pocet_hrán;

// EXPLAIN má v pláne použiť index nad Stop.stop_name.
EXPLAIN
MATCH (s:Stop {stop_name: 'Boletická'})
RETURN s.stop_id, s.stop_name;

// EXPLAIN zobrazí vyhľadanie Route cez unikátny index a prechod SERVES.
EXPLAIN
MATCH (r:Route {route_id: 'L21'})-[:SERVES]->(s:Stop)
RETURN s.stop_id, s.stop_name
LIMIT 10;
