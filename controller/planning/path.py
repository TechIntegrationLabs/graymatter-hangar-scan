"""2-D grid path planning for ground carriers on sensed occupancy.

Obstacles = hangar structure (sliced from the public map) + every measured object point
below the carrier's height. Space never observed is NOT assumed free: candidate stations
and paths must stay within `observed` cells (cells crossed by at least one of our rays or
seen as floor), which the mission maintains.
"""
from __future__ import annotations

import heapq

import numpy as np
from scipy.ndimage import binary_dilation, distance_transform_edt

from common.hangar_map import FLOOR_X, FLOOR_Y

Z_LOW = 1.25  # m: a rover with the low scanner mount (top at 0.83 m) passes under anything higher


class Grid2D:
    def __init__(self, res: float = 0.1):
        self.res = res
        self.x0, self.y0 = FLOOR_X[0], FLOOR_Y[0]
        self.nx = int(round((FLOOR_X[1] - FLOOR_X[0]) / res))
        self.ny = int(round((FLOOR_Y[1] - FLOOR_Y[0]) / res))
        self.static = np.zeros((self.nx, self.ny), bool)
        self.dynamic = np.zeros((self.nx, self.ny), bool)
        # obstacles a low rover (scanner top about 0.85 m) has to respect: returns below Z_LOW only
        self.dynamic_low = np.zeros((self.nx, self.ny), bool)
        self.observed = np.zeros((self.nx, self.ny), bool)

    def ij(self, xy: np.ndarray) -> np.ndarray:
        xy = np.atleast_2d(xy)
        i = np.floor((xy[:, 0] - self.x0) / self.res).astype(int)
        j = np.floor((xy[:, 1] - self.y0) / self.res).astype(int)
        return np.stack([np.clip(i, 0, self.nx - 1), np.clip(j, 0, self.ny - 1)], 1)

    def xy(self, ij: np.ndarray) -> np.ndarray:
        return np.stack([self.x0 + (ij[:, 0] + 0.5) * self.res, self.y0 + (ij[:, 1] + 0.5) * self.res], 1)

    def mark_static_from_hangar(self, hangar_map, z_levels=(0.15, 0.5, 1.0, 1.5, 1.9)) -> None:
        g = self.xy(np.stack(np.meshgrid(np.arange(self.nx), np.arange(self.ny), indexing="ij"), -1).reshape(-1, 2))
        occ = np.zeros(len(g), bool)
        for z in z_levels:
            d = hangar_map.distance(np.hstack([g, np.full((len(g), 1), z)]))
            occ |= d < self.res * 0.75
        self.static = occ.reshape(self.nx, self.ny)
        # walls: outside the floor rectangle is occupied
        self.static[[0, -1], :] = True
        self.static[:, [0, -1]] = True

    def mark_points(self, pts: np.ndarray, z_max: float = 2.0) -> None:
        p = pts[(pts[:, 2] < z_max) & (pts[:, 2] > 0.03)]
        if len(p):
            k = self.ij(p[:, :2])
            self.dynamic[k[:, 0], k[:, 1]] = True
            k = k[p[:, 2] < Z_LOW]
            self.dynamic_low[k[:, 0], k[:, 1]] = True

    def block(self, i0: int, i1: int, j0: int, j1: int) -> None:
        """Mark a patch impassable for every rover (after a bump or a refused move)."""
        self.dynamic[i0:i1, j0:j1] = True
        self.dynamic_low[i0:i1, j0:j1] = True

    def mark_observed(self, xy: np.ndarray) -> None:
        k = self.ij(xy)
        self.observed[k[:, 0], k[:, 1]] = True

    def mark_observed_rays(self, origin_xy: np.ndarray, world: np.ndarray, z_band=(0.0, 2.1), az_bin=0.002) -> None:
        """Mark floor cells swept by measured rays that stayed inside the rover's height band.

        A return at height z in the band, seen from a scanner inside the band, means the ray
        travelled the whole way inside the band, so the cells under it were looked across.
        Low obstacles under such a ray still show up through their own returns (mark_points)."""
        p = world[(world[:, 2] >= z_band[0]) & (world[:, 2] <= z_band[1])]
        if len(p) == 0:
            return
        d = p[:, :2] - np.asarray(origin_xy)[None]
        rng = np.hypot(d[:, 0], d[:, 1])
        az = np.arctan2(d[:, 1], d[:, 0])
        nb = int(round(2 * np.pi / az_bin))
        k = np.clip(((az + np.pi) / (2 * np.pi) * nb).astype(int), 0, nb - 1)
        rmax = np.zeros(nb)
        np.maximum.at(rmax, k, rng)
        steps = np.arange(0.0, rmax.max() + self.res, self.res * 0.5)
        a = (np.arange(nb) + 0.5) / nb * 2 * np.pi - np.pi
        rr, aa = np.meshgrid(steps, a)
        ok = rr <= (rmax[:, None] - self.res)
        xy = np.asarray(origin_xy)[None] + np.stack([rr[ok] * np.cos(aa[ok]), rr[ok] * np.sin(aa[ok])], 1)
        self.mark_observed(xy)

    def clearance(self, low: bool = False) -> np.ndarray:
        """Distance (m) from each cell to the nearest obstacle (for a tall or a low rover)."""
        occ = self.static | (self.dynamic_low if low else self.dynamic)
        return distance_transform_edt(~occ) * self.res

    def free_mask(self, inflate: float, require_observed: bool = True, low: bool = False) -> np.ndarray:
        free = self.clearance(low) > inflate
        if require_observed:
            free &= binary_dilation(self.observed, iterations=2)
        return free

    def astar(self, start_xy, goal_xy, free: np.ndarray, clearance: np.ndarray | None = None):
        """8-connected A* on `free`; returns world waypoints (simplified) or None."""
        s = tuple(self.ij(np.asarray(start_xy, float))[0])
        g = tuple(self.ij(np.asarray(goal_xy, float))[0])
        free = free.copy()
        free[s] = True  # the robot is already there
        if not free[g]:
            return None
        pen = np.zeros_like(free, float) if clearance is None else 1.0 / (0.2 + np.minimum(clearance, 3.0))
        moves = [(1, 0, 1), (-1, 0, 1), (0, 1, 1), (0, -1, 1), (1, 1, 1.4142), (1, -1, 1.4142),
                 (-1, 1, 1.4142), (-1, -1, 1.4142)]
        openh = [(0.0, s)]
        cost = {s: 0.0}
        parent = {s: None}
        while openh:
            _, cur = heapq.heappop(openh)
            if cur == g:
                break
            for di, dj, w in moves:
                n = (cur[0] + di, cur[1] + dj)
                if not (0 <= n[0] < self.nx and 0 <= n[1] < self.ny) or not free[n]:
                    continue
                nc = cost[cur] + w * (1.0 + 0.3 * pen[n])
                if nc < cost.get(n, np.inf):
                    cost[n] = nc
                    parent[n] = cur
                    h = np.hypot(g[0] - n[0], g[1] - n[1])
                    heapq.heappush(openh, (nc + h, n))
        if g not in parent:
            return None
        path = []
        cur = g
        while cur is not None:
            path.append(cur)
            cur = parent[cur]
        path = np.array(path[::-1])
        return self._simplify(self.xy(path), free)

    def _simplify(self, pts: np.ndarray, free: np.ndarray) -> np.ndarray:
        """Line-of-sight shortcutting on the free grid."""
        out = [pts[0]]
        i = 0
        while i < len(pts) - 1:
            j = len(pts) - 1
            while j > i + 1 and not self._line_free(pts[i], pts[j], free):
                j -= 1
            out.append(pts[j])
            i = j
        return np.array(out)

    def _line_free(self, a, b, free) -> bool:
        n = int(np.ceil(np.linalg.norm(b - a) / (self.res * 0.5))) + 1
        k = self.ij(a[None] + np.linspace(0, 1, n)[:, None] * (b - a)[None])
        return bool(free[k[:, 0], k[:, 1]].all())


def path_length(wp: np.ndarray) -> float:
    return float(np.sum(np.linalg.norm(np.diff(wp, axis=0), axis=1))) if len(wp) > 1 else 0.0
