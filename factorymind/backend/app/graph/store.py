"""Property-graph storage.

`MemoryGraphStore`  - dependency-free, persisted as JSON. Default; runs anywhere.
`Neo4jGraphStore`   - Neo4j is the system of record (explore it in Neo4j Browser / Bloom, run Cypher).
                      Writes go to Neo4j and to an in-process mirror; reads for GraphRAG reasoning are
                      served from the mirror, so the hot path never waits on the network.

Node ids are globally unique strings (e.g. "fm:pump_bearing_wear", "part:AF-BRG-150").
"""
from __future__ import annotations

import json
import logging
import re
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

_SAFE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass
class Node:
    id: str
    label: str
    props: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.props.get("name", self.id.split(":", 1)[-1])


@dataclass
class Edge:
    src: str
    rel: str
    dst: str
    props: dict = field(default_factory=dict)


class MemoryGraphStore:
    backend = "memory"

    def __init__(self, path: Path | None = None):
        self.path = path
        self.nodes: dict[str, Node] = {}
        self._out: dict[str, dict[tuple[str, str], Edge]] = defaultdict(dict)
        self._in: dict[str, dict[tuple[str, str], Edge]] = defaultdict(dict)
        self._lock = threading.RLock()
        if path and path.exists():
            self._load_json(json.loads(path.read_text()))

    # ------------------------------------------------------------------ writes
    def upsert_node(self, id: str, label: str, **props) -> Node:
        with self._lock:
            n = self.nodes.get(id)
            if n:
                n.props.update(props)
                n.label = label
            else:
                n = self.nodes[id] = Node(id, label, dict(props))
            return n

    def upsert_edge(self, src: str, rel: str, dst: str, **props) -> Edge:
        with self._lock:
            if src not in self.nodes or dst not in self.nodes:
                raise KeyError(f"edge {src}-[{rel}]->{dst}: missing endpoint")
            e = self._out[src].get((rel, dst))
            if e:
                e.props.update(props)
            else:
                e = Edge(src, rel, dst, dict(props))
                self._out[src][(rel, dst)] = e
                self._in[dst][(rel, src)] = e
            return e

    def delete_label(self, label: str) -> None:
        with self._lock:
            for nid in [n.id for n in self.nodes.values() if n.label == label]:
                for (rel, dst) in list(self._out.get(nid, {})):
                    self._in[dst].pop((rel, nid), None)
                for (rel, src) in list(self._in.get(nid, {})):
                    self._out[src].pop((rel, nid), None)
                self._out.pop(nid, None)
                self._in.pop(nid, None)
                self.nodes.pop(nid, None)

    def clear(self) -> None:
        with self._lock:
            self.nodes.clear()
            self._out.clear()
            self._in.clear()

    def flush(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.to_json()))

    # ------------------------------------------------------------------ reads
    def get(self, id: str) -> Node | None:
        return self.nodes.get(id)

    def out(self, id: str, rel: str | None = None) -> list[tuple[Edge, Node]]:
        return [(e, self.nodes[e.dst]) for (r, _), e in self._out.get(id, {}).items() if rel is None or r == rel]

    def in_(self, id: str, rel: str | None = None) -> list[tuple[Edge, Node]]:
        return [(e, self.nodes[e.src]) for (r, _), e in self._in.get(id, {}).items() if rel is None or r == rel]

    def by_label(self, label: str) -> list[Node]:
        return [n for n in self.nodes.values() if n.label == label]

    def edges(self) -> list[Edge]:
        return [e for d in self._out.values() for e in d.values()]

    def stats(self) -> dict:
        labels: dict[str, int] = defaultdict(int)
        for n in self.nodes.values():
            labels[n.label] += 1
        rels: dict[str, int] = defaultdict(int)
        for e in self.edges():
            rels[e.rel] += 1
        return {"backend": self.backend, "nodes": len(self.nodes), "edges": sum(rels.values()), "labels": dict(labels), "relationships": dict(rels)}

    # ------------------------------------------------------------------ serialisation
    def to_json(self) -> dict:
        return {
            "nodes": [{"id": n.id, "label": n.label, "props": n.props} for n in self.nodes.values()],
            "edges": [{"src": e.src, "rel": e.rel, "dst": e.dst, "props": e.props} for e in self.edges()],
        }

    def _load_json(self, data: dict) -> None:
        for n in data.get("nodes", []):
            self.upsert_node(n["id"], n["label"], **n.get("props", {}))
        for e in data.get("edges", []):
            if e["src"] in self.nodes and e["dst"] in self.nodes:
                self.upsert_edge(e["src"], e["rel"], e["dst"], **e.get("props", {}))

    def cypher(self, query: str, params: dict | None = None) -> list[dict]:
        raise NotImplementedError("Cypher queries need GRAPH_BACKEND=neo4j")


class Neo4jGraphStore(MemoryGraphStore):
    """Neo4j-backed store. Nodes get their label (e.g. :FailureMode) plus a common :FM label for indexing."""

    backend = "neo4j"
    WRITE_WORDS = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD\s+CSV|CALL\s+dbms|CALL\s+apoc)\b", re.I)

    def __init__(self, uri: str, user: str, password: str, database: str = "neo4j"):
        super().__init__(None)
        from neo4j import GraphDatabase  # optional dependency: pip install neo4j

        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.database = database
        self.driver.verify_connectivity()
        with self.driver.session(database=self.database) as s:
            s.run("CREATE CONSTRAINT fm_id IF NOT EXISTS FOR (n:FM) REQUIRE n.id IS UNIQUE")
        self._mirror_from_neo4j()

    def _mirror_from_neo4j(self) -> None:
        with self.driver.session(database=self.database) as s:
            for rec in s.run("MATCH (n:FM) RETURN n.id AS id, [l IN labels(n) WHERE l <> 'FM'][0] AS label, properties(n) AS props"):
                props = {k: v for k, v in rec["props"].items() if k != "id"}
                super().upsert_node(rec["id"], rec["label"], **props)
            for rec in s.run("MATCH (a:FM)-[r]->(b:FM) RETURN a.id AS src, type(r) AS rel, b.id AS dst, properties(r) AS props"):
                if rec["src"] in self.nodes and rec["dst"] in self.nodes:
                    super().upsert_edge(rec["src"], rec["rel"], rec["dst"], **rec["props"])

    @staticmethod
    def _clean(props: dict) -> dict:
        """Neo4j properties must be primitives or homogeneous lists."""
        out = {}
        for k, v in props.items():
            if isinstance(v, (str, int, float, bool)) or v is None:
                out[k] = v
            elif isinstance(v, (list, tuple)) and all(isinstance(x, (str, int, float)) for x in v):
                out[k] = list(v)
            else:
                out[k] = json.dumps(v)
        return out

    def upsert_node(self, id: str, label: str, **props) -> Node:
        if not _SAFE.match(label):
            raise ValueError(f"unsafe label {label}")
        n = super().upsert_node(id, label, **props)
        with self.driver.session(database=self.database) as s:
            s.run(f"MERGE (n:FM {{id: $id}}) SET n:{label}, n += $props", id=id, props=self._clean(props))
        return n

    def upsert_edge(self, src: str, rel: str, dst: str, **props) -> Edge:
        if not _SAFE.match(rel):
            raise ValueError(f"unsafe relationship type {rel}")
        e = super().upsert_edge(src, rel, dst, **props)
        with self.driver.session(database=self.database) as s:
            s.run(
                f"MATCH (a:FM {{id: $src}}), (b:FM {{id: $dst}}) MERGE (a)-[r:{rel}]->(b) SET r += $props",
                src=src, dst=dst, props=self._clean(props),
            )
        return e

    def delete_label(self, label: str) -> None:
        if not _SAFE.match(label):
            raise ValueError(f"unsafe label {label}")
        super().delete_label(label)
        with self.driver.session(database=self.database) as s:
            s.run(f"MATCH (n:FM:{label}) DETACH DELETE n")

    def clear(self) -> None:
        super().clear()
        with self.driver.session(database=self.database) as s:
            s.run("MATCH (n:FM) DETACH DELETE n")

    def cypher(self, query: str, params: dict | None = None) -> list[dict]:
        """Read-only Cypher for exploration from the API/UI."""
        if self.WRITE_WORDS.search(query):
            raise PermissionError("Only read-only Cypher is allowed through the API")
        with self.driver.session(database=self.database) as s:
            return [r.data() for r in s.run(query, **(params or {}))][:500]
