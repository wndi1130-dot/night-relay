# rust-exception: existing FastAPI·SQLite 앱에서 동일 트랜잭션과 테스트 환경을 유지한다.
"""Surface the pure, memory-free Rust contract. Non-Windows hosts can replay the same fixtures."""
from ctypes import CDLL, c_int
import os
from ..catalog import APP


def load_library():
    if os.name != "nt":
        return None
    try:
        core = CDLL(str(APP / "native" / "night_policy.dll"))
        for func, n in ((core.nr_alternate, 6), (core.nr_margin, 4)):
            func.argtypes = [c_int] * n
            func.restype = c_int
        if core.nr_margin(1345, 50, 6, 1422) == -4 and core.nr_alternate(1, 10, 3, 1, 11, 3) == 0:
            return core
    except (OSError, AttributeError):
        pass
    return None


CORE = load_library()


def margin(start, dwell, station, last):
    if last is None:
        return None
    if CORE:
        return CORE.nr_margin(start, dwell, station, last)
    if not (0 <= start <= 1620 and 1 <= dwell <= 360 and 0 <= station <= 180 and 0 <= last <= 1800):
        return -10000
    return last - start - 15 - dwell - station - 10


def compatible(a, price, walk, b, other_price, other_walk):
    if CORE:
        return CORE.nr_alternate(a,price,walk,b,other_price,other_walk) == 1
    return 1 <= a <= 4 and a == b and 1 <= other_price <= price <= 1_000_000 and (
        1 <= walk <= 15 and 1 <= other_walk <= min(15,walk+3))
