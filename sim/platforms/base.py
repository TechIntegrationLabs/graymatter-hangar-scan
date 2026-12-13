"""Shared motion helpers: trapezoid time profiles and swept-collision search."""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from sim.collision import CollisionWorld, Hit, UnitProxy


def wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


def trap_time(d: float, vmax: float, a: float) -> float:
    """Rest-to-rest time to cover distance d with a trapezoidal velocity profile."""
    if d <= 1e-9:
        return 0.0
    d_acc = vmax * vmax / a
    if d >= d_acc:
        return 2 * vmax / a + (d - d_acc) / vmax
    return 2 * math.sqrt(d / a)


def trap_table(d: float, vmax: float, a: float, n: int = 400) -> tuple[np.ndarray, np.ndarray]:
    """(time fraction tau in 0..1, progress fraction u in 0..1) table of the profile."""
    T = trap_time(d, vmax, a)
    t = np.linspace(0.0, T, n)
    if d >= vmax * vmax / a:
        ta = vmax / a
        s = np.where(
            t < ta,
            0.5 * a * t * t,
            np.where(t < T - ta, 0.5 * a * ta * ta + vmax * (t - ta), d - 0.5 * a * (T - t) ** 2),
        )
    else:
        s = np.where(t < T / 2, 0.5 * a * t * t, d - 0.5 * a * (T - t) ** 2)
    return t / T, np.clip(s / d, 0.0, 1.0)


@dataclass
class Swept:
    """Result of a collision sweep over sampled states X (K,D) with times t (K,)."""

    X: np.ndarray
    t: np.ndarray
    hits: list[Hit] | None  # None = free path
    stop_frac: float = 1.0  # fraction of the planned samples completed (for est interpolation)
    k_prev: int = 0  # sample index preceding the stop point
    alpha: float = 0.0  # interpolation factor between k_prev and k_prev+1 at the stop point


def sweep(
    col: CollisionWorld,
    proxy: UnitProxy,
    others: tuple[UnitProxy, ...],
    state_to_T: Callable[[np.ndarray], np.ndarray],
    X: np.ndarray,
    t: np.ndarray,
    bisect_iters: int = 6,
) -> Swept:
    """Find the first colliding sample; bisect back to the last collision-free pose."""

    def hits_at(x: np.ndarray) -> list[Hit]:
        proxy.set_pose(state_to_T(x))
        return col.hits(proxy, others)

    for k in range(len(X)):
        h = hits_at(X[k])
        if not h:
            continue
        if k == 0:
            return Swept(X[:1], t[:1], h, 0.0, 0, 0.0)
        lo, hi = 0.0, 1.0
        a, b = X[k - 1], X[k]
        h_hi = h
        for _ in range(bisect_iters):
            mid = 0.5 * (lo + hi)
            hm = hits_at(a + mid * (b - a))
            if hm:
                hi, h_hi = mid, hm
            else:
                lo = mid
        x_stop = a + lo * (b - a)
        t_stop = t[k - 1] + lo * (t[k] - t[k - 1])
        Xs = np.vstack([X[:k], x_stop])
        ts = np.append(t[:k], t_stop)
        return Swept(Xs, ts, h_hi, lo, k - 1, lo)
    return Swept(X, t, None, 1.0, len(X) - 1, 0.0)
