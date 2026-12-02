"""Walking-route distances through the whole house (for Hide the Spoon).

One grid over every room (cat.Grid cells, 0.15 tiles, on the player's own
footprint house.R, so a cell is somewhere the player can stand), joined room
to room through the paired doorways (house.PORTALS), up and down the stairs
and through the landing arch. `RouteMap.field(room, x, y)` runs Dijkstra out
from one spot (the spoon) once; `RouteMap.dist(field, room, x, y)` is then
the walking distance, in tiles, from anywhere: round the furniture and
through the doors, never through a wall.
"""
import heapq
import math

import cat
import house

STAIR_COST = 1.5            # the stairs: in the game you step onto the flight and arrive at the
                            # other end, so a few steps' worth, not the five-tile flight
ARCH_COST = 0.5
DOOR_COST = 0.35            # stepping through a doorway (the player jumps R + 0.1 into the next room)
_SHARED = None


class RouteMap:
    def __init__(self, r=house.R):
        self.r = r
        self.grids = {room: cat.Grid(room, r) for room in house.ROOMS}
        self.index = {}             # (room, i, j) -> node id
        self.nodes = []             # node id -> (room, x, y)
        for room, g in self.grids.items():
            for i in range(g.nx):
                for j in range(g.ny):
                    if g.ok[i][j]:
                        self.index[(room, i, j)] = len(self.nodes)
                        self.nodes.append((room, *g.xy((i, j))))
        self.adj = [[] for _ in self.nodes]
        self._build_edges()

    # ---------------------------------------------------------------- graph
    def _link(self, a, b, w):
        self.adj[a].append((b, w))
        self.adj[b].append((a, w))

    def _build_edges(self):
        d = cat.dogmod.GRID
        diag = d * math.sqrt(2)
        for (room, i, j), a in self.index.items():
            g = self.grids[room]
            for di, dj, w in ((1, 0, d), (0, 1, d), (1, 1, diag), (1, -1, diag)):
                b = self.index.get((room, i + di, j + dj))
                if b is None:
                    continue
                if di and dj and not (g.ok[i + di][j] and g.ok[i][j + dj]):
                    continue                     # no cutting furniture corners
                self._link(a, b, w)
        # doorways: a cell through the wall line hands over to the next room
        for (room, i, j), a in self.index.items():
            x, y = self.nodes[a][1:]
            cr = house.crossing(room, x, y)
            if cr:
                b = self.node_near(*cr)
                if b is not None:
                    self._link(a, b, DOOR_COST)
        # stairs and the landing arch
        for link in list(house.STAIR_LINKS) + list(house.ARCH_LINKS):
            room = link["room"]
            g = self.grids[room]
            cost = STAIR_COST if link in house.STAIR_LINKS else ARCH_COST
            for (rm, i, j), a in self.index.items():
                if rm != room:
                    continue
                x, y = self.nodes[a][1:]
                if link["x0"] <= x <= link["x1"] and link["y0"] - 0.1 <= y <= link["y1"] + 0.1:
                    dest = house.stair_crossing(room, min(max(x, link["x0"]), link["x1"]),
                                                min(max(y, link["y0"]), link["y1"]))
                    if dest:
                        b = self.node_near(*dest)
                        if b is not None:
                            self._link(a, b, cost)

    def node_near(self, room, x, y):
        g = self.grids[room]
        c = g.cell(x, y)
        n = self.index.get((room, *c))
        if n is not None:
            return n
        c = g.nearest_free(x, y)
        return None if c is None else self.index.get((room, *c))

    # ---------------------------------------------------------------- queries
    def field(self, room, x, y):
        """Walking distance (tiles) from (room, x, y) to every cell: a list by node."""
        inf = float("inf")
        dist = [inf] * len(self.nodes)
        s = self.node_near(room, x, y)
        if s is None:
            return dist
        sx, sy = self.nodes[s][1:]
        dist[s] = math.hypot(sx - x, sy - y)
        pq = [(dist[s], s)]
        adj = self.adj
        while pq:
            du, u = heapq.heappop(pq)
            if du > dist[u]:
                continue
            for v, w in adj[u]:
                nd = du + w
                if nd < dist[v]:
                    dist[v] = nd
                    heapq.heappush(pq, (nd, v))
        return dist

    def dist(self, field, room, x, y):
        n = self.node_near(room, x, y)
        if n is None:
            return float("inf")
        nx, ny = self.nodes[n][1:]
        return field[n] + math.hypot(nx - x, ny - y)

    def reachable(self, field, room):
        """Cells of `room` with a finite route (as (x, y))."""
        return [self.nodes[n][1:] for k, n in self.index.items() if k[0] == room and field[n] < float("inf")]


def shared():
    """One RouteMap for the session (the grid takes a second or so to build)."""
    global _SHARED
    if _SHARED is None:
        _SHARED = RouteMap()
    return _SHARED
