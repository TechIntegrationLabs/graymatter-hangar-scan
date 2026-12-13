"""msgpack wire codec for contracts dataclasses. numpy arrays -> {dtype, shape, bytes}."""
from __future__ import annotations

import dataclasses
from typing import Any

import msgpack
import numpy as np

from contracts.messages import ALL_TYPES, assert_no_forbidden_fields

_ND = "__nd__"
_DC = "__type__"


def _enc(o: Any) -> Any:
    if isinstance(o, np.ndarray):
        a = np.ascontiguousarray(o)
        return {_ND: True, "dtype": a.dtype.str, "shape": list(a.shape), "data": a.tobytes()}
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        d = {f.name: _enc(getattr(o, f.name)) for f in dataclasses.fields(o)}
        d[_DC] = type(o).__name__
        return d
    if isinstance(o, (list, tuple)):
        return [_enc(v) for v in o]
    if isinstance(o, dict):
        return {k: _enc(v) for k, v in o.items()}
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    return o


def _dec(o: Any) -> Any:
    if isinstance(o, dict):
        if o.get(_ND):
            return np.frombuffer(o["data"], dtype=np.dtype(o["dtype"])).reshape(o["shape"]).copy()
        if _DC in o:
            cls = ALL_TYPES[o[_DC]]
            names = {f.name for f in dataclasses.fields(cls)}
            kw = {k: _dec(v) for k, v in o.items() if k in names}
            return cls(**kw)
        return {k: _dec(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_dec(v) for v in o]
    return o


def encode(msg: Any) -> bytes:
    payload = _enc(msg)
    assert_no_forbidden_fields(payload)
    return msgpack.packb(payload, use_bin_type=True)


def decode(raw: bytes) -> Any:
    payload = msgpack.unpackb(raw, raw=False)
    assert_no_forbidden_fields(payload)
    return _dec(payload)
