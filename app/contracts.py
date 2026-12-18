# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .catalog import ALIASES, ORIGINS, ROUTES, VENUES

Day = Literal["DAY","SAT","END"]
Clock = Annotated[str,Field(pattern=r"^(?:1[89]|2[0-6]):[0-5][0-9]$")]
Id = Annotated[str,Field(pattern=r"^[a-zA-Z0-9_:.\-]{1,90}$")]
Money = Annotated[int,Field(gt=0,le=100_000_000)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Search(Contract):
    origin_store_id: Id = "ORIG_01"
    party_size: int = Field(default=2,ge=1,le=4)
    transit_dest: Id = "GANGNAM"
    day: Day | None = None
    lang: Literal["ko","en","ja","zh"] = "ko"

    @field_validator("origin_store_id")
    @classmethod
    def origin_known(cls,v):
        if v not in ORIGINS:
            raise ValueError("INVALID_ORIGIN")
        return v

    @field_validator("transit_dest")
    @classmethod
    def route_known(cls,v):
        if v not in (*ROUTES,*ALIASES,"NBUS_N62"):
            raise ValueError("INVALID_TRANSIT")
        return v


class Hold(Search):
    dest_store_id: Id
    slot_id: Id | None = None
    request_id: Id | None = None
    version: int | None = Field(default=None,ge=0)
    revision: int | None = Field(default=None,ge=0)
    auto_fallback: bool = False


class Store(Contract):
    store_id: Id

    @field_validator("store_id")
    @classmethod
    def store_known(cls,v):
        if v not in VENUES:
            raise ValueError("INVALID_STORE")
        return v


class Capacity(Store):
    mode: Literal["ASK","OPEN","CLOSED"] | None = None
    delta: int | None = Field(default=None,ge=-6,le=6)
    set_seats: int | None = Field(default=None,ge=0,le=6)
    version: int | None = Field(default=None,ge=0)
    last_order: Clock | None = None
    close: Clock | None = None


class StoreVisit(Store):
    res_id: Id


class Decision(StoreVisit):
    accept: bool


class Door(Store):
    checkin_code: str = Field(min_length=1,max_length=16)


class Payment(Contract):
    idempotency_key: Id
    order_id: Id
    amount_krw: Money


class Settlement(Payment):
    res_id: Id
    store_id: Id | None = None


class Refund(Payment):
    sender_store: Id | None = None
    dest_store: Id | None = None


class Settings(Contract):
    force_congested: bool | None = None
    force_stale_16m: bool | None = None
    public_gate_enabled: bool | None = None
    killswitch_enabled: bool | None = None
    quiet_stop: bool | None = None
    sim_clock_hhmm: Clock | None = None
    quiet_deadline: Clock | None = None
    hold_ttl_sec: Literal[10,900] | None = None
    day: Day | None = None
    source: Literal["DEMO","OBSERVED","ARCHIVE"] | None = None


class Reset(Contract):
    scenario: Literal["standard","race","empty","late"] = "standard"


class Pilot(Contract):
    night: str = Field(pattern=r"^\d{4}-\d\d-\d\d$")
    values: dict[str, int]


class Batch(Contract):
    nights: Literal[5,30] = 5


class Capture(Contract):
    channel: Literal["web","api"] = "web"
