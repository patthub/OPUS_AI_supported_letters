// Import do Neo4j. Katalog neo4j/ jest podmontowany jako import/ (patrz docker-compose.yml):
//   docker compose exec neo4j cypher-shell -u neo4j -p opusgraph -f /var/lib/neo4j/import/load.cypher
CREATE CONSTRAINT node_uri IF NOT EXISTS FOR (n:Node) REQUIRE n.uri IS UNIQUE;

// Wlasciwosci ida i jako onCreate, i jako onMatch. Inaczej ponowny import po zmianie danych
// tylko dopasowuje istniejace wezly i NIC nie aktualizuje — cicho, bez bledu.
LOAD CSV WITH HEADERS FROM 'file:///nodes.csv' AS row
WITH row, apoc.map.clean(row, ['uri', 'labels'], ['']) AS props
CALL apoc.merge.node(split(row.labels, '|'), {uri: row.uri}, props, props) YIELD node
RETURN count(node) AS nodes;

LOAD CSV WITH HEADERS FROM 'file:///rels.csv' AS row
MATCH (a:Node {uri: row.start}), (b:Node {uri: row.end})
WITH a, b, row, apoc.map.clean(row, ['start', 'type', 'end'], ['']) AS props
CALL apoc.merge.relationship(a, row.type, {}, props, b, props) YIELD rel
RETURN count(rel) AS rels;
