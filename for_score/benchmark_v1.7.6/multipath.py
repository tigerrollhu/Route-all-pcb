"""v1.7.6. Exhaustive, adverse geometry per rule, separate from native connectivity.

This module is used both by the KiCad process and by the plain-Python verifier.
Only complete sets are scored. No prefix of a traversal is a measurement.
"""
from collections import defaultdict
from itertools import product
import math

from common17 import numeric, require

POLICY = 'worst-simple-path-v1'
METRICS = ('Pair-Skew', 'UCL-Max', 'DQ-Mar', 'CA-Mar', 'Ref-Max')
MAX_ROUTES = 2048
MAX_VISITS = 1_000_000
MAX_ROUTE_EDGES = 250_000
MAX_COMBINATIONS = 4096


class Limit(ValueError):
    """Deterministic resource limit. The object remains in the denominator."""


def witness(graph, start, end):
    """Undirected multigraph with local edge identities and original copper UIDs."""
    edges = [None] * len(graph.edges)
    for u, links in graph.adj.items():
        for v, i in links:
            if edges[i] is None:
                e = graph.edges[i]
                edges[i] = [u, v, e.uid, e.layer, e.length if e.geom is not None else None, e.width]
    return dict(start=start, end=end, edges=edges)


def routes(proof):
    """Iterative DFS. Distinct parallel edges count, revisiting a vertex does not."""
    start, end = tuple(proof['start']), tuple(proof['end'])
    require(start != end, 'identical terminals')
    adj = defaultdict(list)
    for i, (u, v, uid, layer, length, width) in enumerate(proof['edges']):
        u, v = tuple(u), tuple(v)
        require(u != v and isinstance(uid, str) and isinstance(layer, str), 'invalid graph edge')
        require(numeric(width) and width >= 0 and (length is None or numeric(length) and length >= 0),
                'invalid graph geometry')
        adj[u].append((v, i))
        adj[v].append((u, i))
    seen, nodes, edges = {start}, [start], []
    stack = [iter(adj[start])]
    found = []
    visits = total_edges = 0
    while stack:
        nxt = next(stack[-1], None)
        if nxt is None:
            stack.pop()
            seen.remove(nodes.pop())
            if edges:
                edges.pop()
            continue
        visits += 1
        if visits > MAX_VISITS:
            raise Limit('multipath traversal limit')
        v, i = nxt
        if v in seen:
            continue
        if v == end:
            total_edges += len(edges) + 1
            if len(found) >= MAX_ROUTES or total_edges > MAX_ROUTE_EDGES:
                raise Limit('multipath route limit')
            found.append((nodes + [v], edges + [i]))
        else:
            nodes.append(v)
            edges.append(i)
            seen.add(v)
            stack.append(iter(adj[v]))
    return found


def path_summary(proof, nodes, edges, rec, scales):
    """Apply the existing per-layer and via conventions to one candidate."""
    layer_lengths = defaultdict(float)
    segments, transitions = [], []
    stack = scales['layers']
    for i in edges:
        _, _, _, layer, length, width = proof['edges'][i]
        require(layer in stack, 'unknown route layer')
        if length is not None:
            layer_lengths[layer] += length
            segments.append([layer, length, width])
    for j, v in enumerate(nodes):
        if v[0] == 'via':
            a, z = nodes[j-1][0], nodes[j+1][0]
            if a != z:
                transitions.append([a, z, v[1]])
    planar = math.fsum(layer_lengths.values())
    hops = sum(abs(stack.index(a)-stack.index(z)) for a, z, _ in transitions)
    return dict(net=rec['net'], pins=rec['pins'], error=None, layers_mm=dict(layer_lengths),
                planar_mm=planar, transitions=transitions, dq_segments=segments,
                eq_mm=planar + scales['p0'] * hops / (len(stack)-1))


def selections(counts):
    if math.prod(counts) > MAX_COMBINATIONS:
        raise Limit('multipath combination limit')
    return product(*(range(n) for n in counts))


def aggregate(rule, counts, cases):
    """Larger is worse for all five adverse quantities, including absolute skew."""
    require(rule['m'] in METRICS and len(rule['paths']) == len(counts) and
            1 < math.prod(counts) == len(cases) <= MAX_COMBINATIONS, 'incomplete multipath set')
    values = [case['value'] for case in cases]
    require(all(numeric(x) and x >= 0 for x in values), 'invalid multipath measurement')
    worst = max(range(len(values)), key=values.__getitem__)
    best = min(range(len(values)), key=values.__getitem__)
    choices = list(selections(counts))
    passing = sum(x <= rule['B'] for x in values)
    info = dict(policy=POLICY, paths=rule['paths'], counts=counts, combinations=len(cases),
                minimum=values[best], maximum=values[worst], best=list(choices[best]),
                worst=list(choices[worst]), passing=passing, crosses_limit=0 < passing < len(cases))
    return values[worst], dict(cases[worst]['details'], multipath=info, candidates=cases)
