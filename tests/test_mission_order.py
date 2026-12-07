import json
import math

from greenhouse.config import PROJECT_ROOT
from greenhouse.domain.graph_ops import order_targets_from
from greenhouse.domain.models import GreenhouseGraph
from greenhouse.domain.graph_ops import RouteCost, scan_heading
from greenhouse.domain.models import GraphNode

GRAPH = GreenhouseGraph.from_dict(
    json.loads((PROJECT_ROOT / 'data' / 'greenhouse_graph.json').read_text(encoding='utf-8'))
)
ALL_PLANTS = ['plant_1_0', 'plant_1_1', 'plant_1_2', 'plant_2_2', 'plant_2_1', 'plant_2_0']


def test_robot_in_the_middle_starts_with_nearest_plant():
    ordered, unreachable = order_targets_from(GRAPH, 'plant_2_1', ALL_PLANTS)
    assert ordered[0] == 'plant_2_1'
    assert unreachable == []
    assert ordered == ['plant_2_1', 'plant_2_0', 'plant_1_0', 'plant_1_1', 'plant_1_2', 'plant_2_2']


def test_unknown_and_unreachable_targets_are_reported():
    graph = GreenhouseGraph.from_dict(GRAPH.to_dict())
    graph.nodes['island'] = graph.nodes['plant_1_0'].__class__('island', 5.0, 5.0, 'plant')
    ordered, unreachable = order_targets_from(graph, 'Base', ['plant_1_0', 'island', 'ghost'])
    assert ordered == ['plant_1_0']
    assert set(unreachable) == {'island', 'ghost'}




SOUTH, NORTH = -math.pi / 2, math.pi / 2


def test_scan_heading_puts_plant_on_the_left():
    assert math.isclose(scan_heading(GRAPH.nodes['plant_1_0']), SOUTH)
    assert math.isclose(scan_heading(GRAPH.nodes['plant_2_0']), NORTH)
    assert scan_heading(GRAPH.nodes['Base']) is None


def test_row_is_driven_in_the_direction_where_plants_are_on_the_left():
    given = ['plant_1_0', 'plant_1_1', 'plant_1_2', 'plant_2_0', 'plant_2_1', 'plant_2_2']
    ordered, _ = order_targets_from(GRAPH, 'Base', given, start_heading=SOUTH)
    assert ordered == ['plant_1_0', 'plant_1_1', 'plant_1_2', 'plant_2_2', 'plant_2_1', 'plant_2_0']
    cost = RouteCost(GRAPH, 'Base', given, SOUTH)
    assert cost.turns(ordered) < cost.turns(given) / 2
    assert cost.distance(ordered) <= cost.distance(given)


def _rows_graph(rows: int, per_row: int) -> tuple[GreenhouseGraph, list[str]]:
    graph = GreenhouseGraph()
    graph.nodes['Base'] = GraphNode('Base', 0.0, 1.0, 'base')
    graph.nodes['End'] = GraphNode('End', 0.0, -per_row - 1.0, 'waypoint')
    plants = []
    for r in range(rows):
        x, side, prev = (r + 1) * 1.5, (1 if r % 2 == 0 else -1), 'Base'
        for k in range(per_row):
            pid = f'p_{r}_{k}'
            graph.nodes[pid] = GraphNode(pid, x, -float(k), 'plant', x + side * 0.8, -float(k))
            graph.edges.append((prev, pid))
            plants.append(pid)
            prev = pid
        graph.edges.append((prev, 'End'))
    return graph, plants


def test_every_row_is_driven_with_plants_on_the_left():
    graph, plants = _rows_graph(rows=4, per_row=4)
    ordered, _ = order_targets_from(graph, 'Base', plants, start_heading=SOUTH)
    assert sorted(ordered) == sorted(plants)
    for a, b in zip(ordered, ordered[1:]):
        if a.rsplit('_', 1)[0] != b.rsplit('_', 1)[0]:
            continue
        na, nb = graph.nodes[a], graph.nodes[b]
        travel = math.atan2(nb.y - na.y, nb.x - na.x)
        diff = math.atan2(math.sin(travel - scan_heading(na)), math.cos(travel - scan_heading(na)))
        assert abs(diff) < 1e-6, f'{a} -> {b}: кущі не з лівого боку'
