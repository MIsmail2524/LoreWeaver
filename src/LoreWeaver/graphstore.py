"""A small read-side interface to the world graph, with two backends (P7).

The context builder only needs a handful of questions answered: what are a node's attributes,
which nodes does it point to, which point to it, and what are its neighbours over some edge
types. ``GraphStore`` is exactly that. ``NetworkXStore`` wraps the in-memory graph the engine
uses today; ``SqliteStore`` answers the same questions from two SQL tables, which shows the
interface is enough for another backend (a graph database would plug in the same way).

Scope: this covers reads for the bounded neighbourhood. The engine still writes to the
NetworkX graph; moving the writes behind an interface is future work.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Protocol

import networkx as nx

from .context import TRAVERSE
from .schemas import EdgeType, NodeType
from .world import location_of


class GraphStore(Protocol):
    def node_attributes(self, name: str) -> dict[str, Any]: ...

    def out_edges(self, name: str, edge_types: set[str]) -> list[tuple[str, str]]:
        """(edge type, target) pairs leaving the node."""
        ...

    def in_sources(self, name: str, edge_type: str) -> list[str]: ...

    def neighbours(self, name: str, edge_types: set[str]) -> set[str]:
        """Nodes joined to this one by an edge of the given types, in either direction."""
        ...

    def node_count(self) -> int: ...

    def edge_count(self) -> int: ...


class NetworkXStore:
    def __init__(self, graph: nx.MultiDiGraph):
        self.graph: nx.MultiDiGraph = graph

    def node_attributes(self, name: str) -> dict[str, Any]:
        return dict(self.graph.nodes[name])

    def out_edges(self, name: str, edge_types: set[str]) -> list[tuple[str, str]]:
        return [(key, target) for _, target, key in self.graph.out_edges(name, keys=True) if key in edge_types]

    def in_sources(self, name: str, edge_type: str) -> list[str]:
        return [source for source, _, key in self.graph.in_edges(name, keys=True) if key == edge_type]

    def neighbours(self, name: str, edge_types: set[str]) -> set[str]:
        found: set[str] = {target for _, target, key in self.graph.out_edges(name, keys=True) if key in edge_types}
        found |= {source for source, _, key in self.graph.in_edges(name, keys=True) if key in edge_types}
        return found

    def node_count(self) -> int:
        return self.graph.number_of_nodes()

    def edge_count(self) -> int:
        return self.graph.number_of_edges()


class SqliteStore:
    """The graph in two tables, nodes and edges, with an index on each end of an edge."""

    def __init__(self, database_path: str | Path = ":memory:"):
        self.connection: sqlite3.Connection = sqlite3.connect(str(database_path))
        self.connection.executescript(
            "CREATE TABLE IF NOT EXISTS nodes (name TEXT PRIMARY KEY, attributes TEXT NOT NULL);"
            "CREATE TABLE IF NOT EXISTS edges (source TEXT NOT NULL, target TEXT NOT NULL, edge_type TEXT NOT NULL);"
            "CREATE INDEX IF NOT EXISTS edges_by_source ON edges (source, edge_type);"
            "CREATE INDEX IF NOT EXISTS edges_by_target ON edges (target, edge_type);")

    @classmethod
    def from_graph(cls, graph: nx.MultiDiGraph, database_path: str | Path = ":memory:") -> SqliteStore:
        store: SqliteStore = cls(database_path)
        store.connection.executemany("INSERT OR REPLACE INTO nodes VALUES (?, ?)",
                                     [(name, json.dumps(data)) for name, data in graph.nodes(data=True)])
        store.connection.executemany("INSERT INTO edges VALUES (?, ?, ?)",
                                     [(source, target, key) for source, target, key in graph.edges(keys=True)])
        store.connection.commit()
        return store

    def node_attributes(self, name: str) -> dict[str, Any]:
        row = self.connection.execute("SELECT attributes FROM nodes WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise KeyError(name)
        return json.loads(row[0])

    def out_edges(self, name: str, edge_types: set[str]) -> list[tuple[str, str]]:
        marks: str = ",".join("?" * len(edge_types))
        rows = self.connection.execute(
            f"SELECT edge_type, target FROM edges WHERE source = ? AND edge_type IN ({marks})",
            (name, *sorted(edge_types))).fetchall()
        return [(edge_type, target) for edge_type, target in rows]

    def in_sources(self, name: str, edge_type: str) -> list[str]:
        rows = self.connection.execute("SELECT source FROM edges WHERE target = ? AND edge_type = ?",
                                       (name, edge_type)).fetchall()
        return [source for (source,) in rows]

    def neighbours(self, name: str, edge_types: set[str]) -> set[str]:
        marks: str = ",".join("?" * len(edge_types))
        types: tuple[str, ...] = tuple(sorted(edge_types))
        rows = self.connection.execute(
            f"SELECT target FROM edges WHERE source = ? AND edge_type IN ({marks}) "
            f"UNION SELECT source FROM edges WHERE target = ? AND edge_type IN ({marks})",
            (name, *types, name, *types)).fetchall()
        return {name_found for (name_found,) in rows}

    def node_count(self) -> int:
        return self.connection.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]

    def edge_count(self) -> int:
        return self.connection.execute("SELECT COUNT(*) FROM edges").fetchone()[0]


def ball(store: GraphStore, centres: list[str], radius: int, edge_types: set[str]) -> set[str]:
    """Every node within ``radius`` steps of a centre, ignoring edge direction."""
    reached: set[str] = set(centres)
    frontier: set[str] = set(centres)
    for _ in range(radius):
        frontier = {next_name for name in frontier for next_name in store.neighbours(name, edge_types)} - reached
        reached |= frontier
    return reached


def bounded_neighbourhood(store: GraphStore, npc: str, location: str | None,
                          radius: int = 2) -> list[tuple[str, str, str]]:
    """Same result as ``context.neighbourhood``: (subject, edge type, object) triples within
    ``radius`` physical and quest steps of the NPC and its location, plus the NPC's own trust edges."""
    centres: list[str] = [npc] + ([location] if location else [])
    keep: set[str] = {name for name in ball(store, centres, radius, set(TRAVERSE))
                      if store.node_attributes(name).get("type") != NodeType.FACT.value}
    edges: list[tuple[str, str, str]] = []
    for name in sorted(keep):
        for edge_type, target in store.out_edges(name, set(TRAVERSE)):
            if target in keep:
                edges.append((name, edge_type, target))
    edges += [(npc, EdgeType.TRUSTS.value, target) for edge_type, target in store.out_edges(npc, {EdgeType.TRUSTS.value})]
    return edges


def neighbourhood_for(store: GraphStore, graph: nx.MultiDiGraph, npc: str, radius: int = 2) -> list[tuple[str, str, str]]:
    """Convenience for callers that hold the NetworkX graph: look up the location there."""
    return bounded_neighbourhood(store, npc, location_of(graph, npc), radius)
