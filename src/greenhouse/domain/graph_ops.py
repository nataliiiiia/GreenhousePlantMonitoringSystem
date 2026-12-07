from __future__ import annotations

import math
import re
from collections.abc import Callable

import networkx as nx

from .models import EdgeDistance, GraphNode, GreenhouseGraph


def default_graph() -> GreenhouseGraph:
    return GreenhouseGraph(
        nodes={
            'Base': GraphNode(node_id='Base', x=0.0, y=1.5, node_type='base'),
            'Turn_End': GraphNode(node_id='Turn_End', x=0.0, y=-1.5, node_type='waypoint'),
        },
        edges=[],
    )


def edge_exists(edges: list[tuple[str, str]], u: str, v: str) -> bool:
    return any((a == u and b == v) or (a == v and b == u) for a, b in edges)


def add_edge_unique(graph: GreenhouseGraph, u: str, v: str) -> bool:
    if u == v or u not in graph.nodes or v not in graph.nodes:
        return False
    if edge_exists(graph.edges, u, v):
        return False
    graph.edges.append((u, v))
    return True


def remove_edge_by_index(graph: GreenhouseGraph, edge_idx: int) -> bool:
    if 0 <= edge_idx < len(graph.edges):
        graph.edges.pop(edge_idx)
        return True
    return False


def remove_edges_for_node(graph: GreenhouseGraph, node_id: str) -> None:
    graph.edges = [(u, v) for u, v in graph.edges if u != node_id and v != node_id]


def add_node(
    graph: GreenhouseGraph,
    node: GraphNode,
    connect_to: str | None = None,
) -> None:
    node_id = node.node_id.strip()
    if not node_id:
        raise ValueError('Назва точки не може бути порожньою.')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', node_id):
        raise ValueError(
            f'Некоректна назва точки {node_id}: лише латинські літери, цифри, _ і -, до 64 символів.'
        )
    if node_id in graph.nodes:
        raise ValueError(f'Точка {node_id} уже існує.')

    node.node_id = node_id
    graph.nodes[node_id] = node
    if connect_to and connect_to in graph.nodes:
        add_edge_unique(graph, connect_to, node_id)


def delete_node(graph: GreenhouseGraph, node_id: str) -> None:
    if node_id not in graph.nodes:
        raise KeyError(f'Точку {node_id} не знайдено.')
    if node_id == 'Base' or graph.nodes[node_id].node_type == 'base':
        raise ValueError('Стоянку робоплатформи видалити не можна.')

    del graph.nodes[node_id]
    remove_edges_for_node(graph, node_id)


def compute_point_from_polar(
    base_x: float,
    base_y: float,
    distance_m: float,
    angle_deg: float,
) -> tuple[float, float]:
    rad = math.radians(angle_deg)
    return (
        round(base_x + distance_m * math.cos(rad), 3),
        round(base_y + distance_m * math.sin(rad), 3),
    )


def reposition_node_at_distance(
    graph: GreenhouseGraph,
    ref_node_id: str,
    target_node_id: str,
    new_distance_m: float,
    shift_plant_coords: bool = True,
) -> None:
    if ref_node_id not in graph.nodes or target_node_id not in graph.nodes:
        raise KeyError('Одну з точок не знайдено на карті.')

    ref = graph.nodes[ref_node_id]
    target = graph.nodes[target_node_id]

    dx = target.x - ref.x
    dy = target.y - ref.y
    angle = math.atan2(dy, dx) if math.hypot(dx, dy) > 1e-6 else -math.pi / 2

    new_x = round(ref.x + new_distance_m * math.cos(angle), 3)
    new_y = round(ref.y + new_distance_m * math.sin(angle), 3)
    shift_x = new_x - target.x
    shift_y = new_y - target.y

    target.x = new_x
    target.y = new_y
    if shift_plant_coords and target.node_type == 'plant':
        target.plant_x = round(target.effective_plant_x + shift_x, 3)
        target.plant_y = round(target.effective_plant_y + shift_y, 3)

    add_edge_unique(graph, ref_node_id, target_node_id)


def compute_edge_distances(graph: GreenhouseGraph) -> list[EdgeDistance]:
    result: list[EdgeDistance] = []
    for idx, (u, v) in enumerate(graph.edges):
        if u in graph.nodes and v in graph.nodes:
            nu, nv = graph.nodes[u], graph.nodes[v]
            dist = math.hypot(nu.x - nv.x, nu.y - nv.y)
            result.append(
                EdgeDistance(
                    edge_idx=idx,
                    from_node=u,
                    to_node=v,
                    distance_m=round(dist, 3),
                )
            )
    return result


def build_nx_graph(graph: GreenhouseGraph) -> nx.Graph:
    g = nx.Graph()
    for nid, node in graph.nodes.items():
        g.add_node(nid, x=node.x, y=node.y)
    for u, v in graph.edges:
        if u in graph.nodes and v in graph.nodes:
            nu, nv = graph.nodes[u], graph.nodes[v]
            g.add_edge(u, v, weight=math.hypot(nu.x - nv.x, nu.y - nv.y))
    return g


def find_nearest_node(graph: GreenhouseGraph, x: float, y: float) -> str:
    if not graph.nodes:
        raise ValueError('Граф не містить жодного вузла.')
    return min(
        graph.nodes.keys(),
        key=lambda nid: math.hypot(graph.nodes[nid].x - x, graph.nodes[nid].y - y),
    )


def astar_route(
    graph: GreenhouseGraph,
    start: str,
    goal: str,
    avoid: set[str] | frozenset[str] = frozenset(),
) -> list[str]:
    g = build_nx_graph(graph)
    g.remove_nodes_from([n for n in avoid if n not in (start, goal)])

    def heuristic(a: str, b: str) -> float:
        na, nb = graph.nodes[a], graph.nodes[b]
        return math.hypot(na.x - nb.x, na.y - nb.y)

    return nx.astar_path(g, start, goal, heuristic=heuristic, weight='weight')


def find_aisles(graph: GreenhouseGraph) -> dict[str, list[str]]:

    plants = set(graph.plant_ids)
    g = build_nx_graph(graph).subgraph(plants)
    aisles: dict[str, list[str]] = {}
    for component in nx.connected_components(g):
        sub = g.subgraph(component)
        ends = sorted(n for n in component if sub.degree(n) <= 1)
        start = ends[0] if ends else min(component)
        order = list(nx.dfs_preorder_nodes(sub, start))
        aisles[min(component)] = order
    return dict(sorted(aisles.items()))


def aisle_of(graph: GreenhouseGraph) -> dict[str, str]:
    return {plant: aisle_id for aisle_id, members in find_aisles(graph).items() for plant in members}


def partition_plants(
    graph: GreenhouseGraph,
    plants: list[str],
    robot_bases: dict[str, str],
) -> dict[str, list[str]]:
    
    robots = sorted(robot_bases)
    result: dict[str, list[str]] = {rid: [] for rid in robots}
    wanted = list(dict.fromkeys(p for p in plants if p in graph.nodes))
    if not robots or not wanted:
        return result
    if len(robots) == 1:
        result[robots[0]] = wanted
        return result

    wanted_set = set(wanted)
    aisle_ids = aisle_of(graph)
    groups = [
        [p for p in members if p in wanted_set] for members in find_aisles(graph).values()
    ]
    groups = [g for g in groups if g]
    groups += [[p] for p in wanted if p not in aisle_ids]

    g = build_nx_graph(graph)
    lengths: dict[str, dict[str, float]] = {}
    for rid in robots:
        base = robot_bases[rid]
        lengths[rid] = (
            nx.single_source_dijkstra_path_length(g, base, weight='weight') if base in g else {}
        )

    def distance(rid: str, group: list[str]) -> float:
        base = graph.nodes.get(robot_bases[rid])
        by_graph = min(lengths[rid].get(p, math.inf) for p in group)
        if base is None or math.isinf(by_graph):
            return math.inf
        cx = sum(graph.nodes[p].x for p in group) / len(group)
        cy = sum(graph.nodes[p].y for p in group) / len(group)
        return round(by_graph, 6) + 0.01 * math.hypot(cx - base.x, cy - base.y)

    def choice(rid: str) -> tuple[float, float, list[str]]:
        ranked = sorted(left, key=lambda grp: (distance(rid, grp), -len(grp), grp[0]))
        best = distance(rid, ranked[0])
        second = distance(rid, ranked[1]) if len(ranked) > 1 else best
        regret = second - best if not math.isinf(second) else math.inf
        return regret, best, ranked[0]

    load = {rid: 0 for rid in robots}
    left = sorted(groups, key=lambda grp: (-len(grp), grp[0]))
    while left:
        least = min(load.values())
        options = {rid: choice(rid) for rid in robots if load[rid] == least}
        rid = min(options, key=lambda r: (-options[r][0], options[r][1], r))
        group = options[rid][2]
        left.remove(group)
        result[rid].extend(group)
        load[rid] += len(group)
    return result


def find_unreachable_plants(
    graph: GreenhouseGraph,
    base_node_id: str = 'Base',
) -> list[str]:
    if base_node_id not in graph.nodes:
        return graph.plant_ids
    g = build_nx_graph(graph)
    reachable = nx.node_connected_component(g, base_node_id)
    return [pid for pid in graph.plant_ids if pid not in reachable]

def _wrap(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


def scan_heading(node: GraphNode) -> float | None:
    if node.node_type != 'plant':
        return None
    dx = node.effective_plant_x - node.x
    dy = node.effective_plant_y - node.y
    if math.hypot(dx, dy) < 1e-6:
        return None
    return math.atan2(dy, dx) - math.pi / 2


class RouteCost:

    def __init__(
        self,
        graph: GreenhouseGraph,
        start_node: str,
        targets: list[str],
        start_heading: float | None = None,
        turn_weight: float = 0.5,
    ) -> None:
        g = build_nx_graph(graph)
        self._graph = graph
        self._start = start_node
        self._start_heading = start_heading
        self._turn_weight = turn_weight
        self.lengths: dict[str, dict[str, float]] = {}
        self._paths: dict[str, dict[str, list[str]]] = {}
        for src in dict.fromkeys([start_node, *targets]):
            if src in g:
                self.lengths[src], self._paths[src] = nx.single_source_dijkstra(g, src, weight='weight')
        self._scan = {t: scan_heading(graph.nodes[t]) for t in targets if t in graph.nodes}

    def distance(self, order: list[str]) -> float:
        cost, cur = 0.0, self._start
        for t in [*order, self._start]:
            cost += self.lengths[cur][t]
            cur = t
        return cost

    def turns(self, order: list[str]) -> float:
        total, heading, cur = 0.0, self._start_heading, self._start
        nodes = self._graph.nodes

        def turn_to(new: float) -> None:
            nonlocal total, heading
            if heading is not None:
                total += abs(_wrap(new - heading))
            heading = new

        def drive(path: list[str]) -> None:
            for a, b in zip(path, path[1:]):
                turn_to(math.atan2(nodes[b].y - nodes[a].y, nodes[b].x - nodes[a].x))

        for t in order:
            drive(self._paths[cur][t])
            scan = self._scan.get(t)
            if scan is not None:
                turn_to(scan)
            cur = t
        drive(self._paths[cur][self._start])
        return total

    def __call__(self, order: list[str]) -> float:
        return self.distance(order) + self._turn_weight * self.turns(order)


def _improve(order: list[str], cost: Callable[[list[str]], float], max_passes: int = 20) -> list[str]:
    best, best_cost = list(order), cost(order)
    n = len(best)
    for _ in range(max_passes):
        improved = False
        for i in range(n - 1):
            for j in range(i + 1, n):
                cand = best[:i] + best[i : j + 1][::-1] + best[j + 1 :]
                c = cost(cand)
                if c < best_cost - 1e-9:
                    best, best_cost, improved = cand, c, True
        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                rest = best[:i] + best[i + 1 :]
                cand = rest[:j] + [best[i]] + rest[j:]
                c = cost(cand)
                if c < best_cost - 1e-9:
                    best, best_cost, improved = cand, c, True
        if not improved:
            break
    return best


def order_targets_from(
    graph: GreenhouseGraph,
    start_node: str,
    targets: list[str],
    start_heading: float | None = None,
    turn_weight: float = 0.5,
) -> tuple[list[str], list[str]]:

    unique = list(dict.fromkeys(targets))
    if start_node not in graph.nodes:
        return [], unique
    cost = RouteCost(graph, start_node, unique, start_heading, turn_weight)
    from_start = cost.lengths.get(start_node, {})
    reachable = [t for t in unique if t in from_start]
    unreachable = [t for t in unique if t not in reachable]
    if not reachable:
        return [], unreachable

    greedy: list[str] = []
    cur, left = start_node, list(reachable)
    while left:
        nxt = min(left, key=lambda t: (cost.lengths[cur][t], left.index(t)))
        greedy.append(nxt)
        left.remove(nxt)
        cur = nxt

    candidates: list[list[str]] = [reachable]
    for base in (reachable, reachable[::-1]):
        for i in range(len(base)):
            candidates.append(base[i:] + base[:i])
    candidates.append(greedy)

    pinned = [start_node] if start_node in reachable else []
    rest_cost = lambda order: cost(pinned + order)  # noqa: E731
    candidates = [[t for t in c if t not in pinned] for c in candidates]
    best = min(enumerate(candidates), key=lambda item: (round(rest_cost(item[1]), 6), item[0]))[1]
    return pinned + _improve(best, rest_cost), unreachable
