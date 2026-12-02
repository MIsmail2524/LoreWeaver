"""Tests for the graph store backends: both must answer exactly like the context builder."""
from __future__ import annotations

from pathlib import Path

import networkx as nx
import pytest

from LoreWeaver.context import neighbourhood
from LoreWeaver.graphstore import GraphStore, NetworkXStore, SqliteStore, ball, bounded_neighbourhood
from LoreWeaver.schemas import EdgeType
from LoreWeaver.synthetic_world import build_spec, write_world
from LoreWeaver.world import load_world, location_of

ROOT: Path = Path(__file__).resolve().parents[1]


def worlds(tmp_path: Path) -> list[nx.MultiDiGraph]:
    synthetic_path: Path = tmp_path / "synthetic.yaml"
    write_world(build_spec(60, seed=3), synthetic_path)
    return [load_world(ROOT / "world" / "a4_world.yaml")[0], load_world(synthetic_path)[0]]


def stores(graph: nx.MultiDiGraph) -> list[GraphStore]:
    return [NetworkXStore(graph), SqliteStore.from_graph(graph)]


def test_both_backends_give_the_same_neighbourhood_as_the_context_builder(tmp_path: Path) -> None:
    for graph in worlds(tmp_path):
        npcs: list[str] = [name for name, data in graph.nodes(data=True) if data.get("type") == "npc"][:15]
        for store in stores(graph):
            for npc in npcs:
                expected = {tuple(edge) for edge in neighbourhood(graph, npc)}
                found = set(bounded_neighbourhood(store, npc, location_of(graph, npc)))
                assert found == expected, (type(store).__name__, npc)


@pytest.mark.parametrize("radius", [0, 1, 2, 3])
def test_other_radii_agree_between_backends(tmp_path: Path, radius: int) -> None:
    graph: nx.MultiDiGraph = worlds(tmp_path)[1]
    memory_store, sql_store = stores(graph)
    for npc in ["npc0000", "npc0007", "npc0031"]:
        place: str | None = location_of(graph, npc)
        assert set(bounded_neighbourhood(memory_store, npc, place, radius)) == \
            set(bounded_neighbourhood(sql_store, npc, place, radius))
        assert {tuple(edge) for edge in neighbourhood(graph, npc, radius)} == \
            set(bounded_neighbourhood(sql_store, npc, place, radius))


def test_counts_and_single_lookups_agree(tmp_path: Path) -> None:
    graph: nx.MultiDiGraph = worlds(tmp_path)[0]
    for store in stores(graph):
        assert store.node_count() == graph.number_of_nodes() and store.edge_count() == graph.number_of_edges()
        assert store.node_attributes("elin")["type"] == "npc"
        assert store.in_sources("s5", EdgeType.KNOWS.value) == ["elin"]
        assert sorted(store.out_edges("elin", {EdgeType.AT.value})) == [("at", "boathouse")]


def test_a_missing_node_is_an_error_in_the_sql_store() -> None:
    graph, _ = load_world(ROOT / "world" / "a4_world.yaml")
    with pytest.raises(KeyError):
        SqliteStore.from_graph(graph).node_attributes("nobody")


def test_ball_of_radius_zero_is_the_centres() -> None:
    graph, _ = load_world(ROOT / "world" / "a4_world.yaml")
    assert ball(NetworkXStore(graph), ["elin"], 0, {"at"}) == {"elin"}


def test_the_sql_store_can_live_in_a_file(tmp_path: Path) -> None:
    graph, _ = load_world(ROOT / "world" / "a4_world.yaml")
    path: Path = tmp_path / "world.db"
    SqliteStore.from_graph(graph, path).connection.close()
    assert SqliteStore(path).node_count() == graph.number_of_nodes()
