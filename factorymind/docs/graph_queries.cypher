// FactoryMind knowledge graph - example Cypher (Neo4j Browser: http://localhost:7474, user neo4j / factorymind)
// Every node carries the :FM label plus its type label.

// 1. Whole structure of one machine
MATCH p = (m:Machine {asset_id: 'PUMP-101'})-[:INSTANCE_OF]->(:AssetType)-[:HAS_COMPONENT]->(:Component)-[:HAS_FAILURE_MODE]->(:FailureMode)
RETURN p;

// 2. Which failure modes explain "high vibration" AND "high bearing temperature" on a centrifugal pump?
MATCH (:AssetType {key: 'centrifugal_pump'})-[:HAS_COMPONENT]->(c:Component)-[:HAS_FAILURE_MODE]->(f:FailureMode)
MATCH (f)-[r:MANIFESTS_AS]->(s:Symptom) WHERE s.key IN ['high_vibration', 'high_bearing_temp']
RETURN f.name AS failure_mode, c.name AS component, sum(r.weight) AS evidence, collect(s.name) AS matched
ORDER BY evidence DESC;

// 3. Fix, parts (with stock & lead time) and SOPs for a failure mode
MATCH (f:FailureMode {key: 'pump_bearing_wear'})-[:RESOLVED_BY]->(p:Procedure)
OPTIONAL MATCH (p)-[:REQUIRES_PART]->(sp:SparePart)
OPTIONAL MATCH (p)-[:FOLLOWS]->(sop:SOP)
RETURN p.name, collect(DISTINCT sp.part_no + ' stock=' + toString(sp.stock) + ' lead=' + toString(sp.lead_time_days) + 'd'), collect(DISTINCT sop.code);

// 4. Repeat offenders: failure modes that occurred more than once on the same machine
MATCH (e:MaintenanceEvent)-[:ON_MACHINE]->(m:Machine), (e)-[:DIAGNOSED_AS]->(f:FailureMode)
WITH m, f, count(e) AS n, collect(e.date) AS dates WHERE n > 1
RETURN m.asset_id, f.name, n, dates ORDER BY n DESC;

// 5. Spare parts that are out of stock but needed by failure modes seen on critical machines
MATCH (m:Machine {criticality: 'high'})-[:INSTANCE_OF]->(:AssetType)-[:HAS_COMPONENT]->(:Component)-[:HAS_FAILURE_MODE]->(f)-[:RESOLVED_BY]->(:Procedure)-[:REQUIRES_PART]->(sp:SparePart)
WHERE sp.stock = 0
RETURN DISTINCT sp.part_no, sp.name, sp.lead_time_days, collect(DISTINCT m.asset_id) AS machines_at_risk;

// 6. What does alarm A-115 point to?
MATCH (:ErrorCode {code: 'A-115'})-[:INDICATES]->(s:Symptom)<-[r:MANIFESTS_AS]-(f:FailureMode)
RETURN f.name, s.name, r.weight ORDER BY r.weight DESC;
