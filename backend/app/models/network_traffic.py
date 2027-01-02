"""Instance traffic counters: the operator's settings, a node's report and a reader's filters."""

import ipaddress
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

NodeId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_.-]{0,62}$")]
Count = Annotated[int, Field(ge=0, lt=2**63, strict=True)]
Range = Literal["1h", "6h", "24h", "7d"]
Section = Literal["overview", "peers", "services", "distribution", "instances"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TrafficNode(StrictModel):
    host_id: NodeId
    key: SecretStr = Field(repr=False)

    @field_validator("key")
    @classmethod
    def random_key(cls, value: SecretStr) -> SecretStr:
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", value.get_secret_value()):
            raise ValueError("a node key must be 32-256 URL-safe random characters")
        return value


class NetworkTrafficSettings(StrictModel):
    enabled: bool = False
    fine_hours: int = Field(default=24, ge=1, le=72)
    coarse_days: int = Field(default=7, ge=1, le=31)
    paused_nodes: list[NodeId] = Field(default_factory=list, max_length=512)
    nodes: list[TrafficNode] = Field(default_factory=list, max_length=512)

    @model_validator(mode="after")
    def distinct_nodes(self):
        hosts = [node.host_id for node in self.nodes]
        keys = {node.key.get_secret_value() for node in self.nodes}
        if len(set(hosts)) != len(hosts) or len(keys) != len(hosts):
            raise ValueError("every traffic node needs its own host_id and its own key")
        return self


# family, protocol, service port, flags, peer; then bytes in/out, packets in/out, attempts, unanswered, resets.
Row = tuple[
    Literal[0, 4, 6],
    Annotated[int, Field(ge=0, le=255)],
    Annotated[int, Field(ge=0, le=65535)],
    Annotated[int, Field(ge=0, le=15)],
    Annotated[str, Field(max_length=45)] | None,
    Count,
    Count,
    Count,
    Count,
    Count,
    Count,
    Count,
]


class TrafficRecord(StrictModel):
    tap: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{2}$")
    mac: str = Field(pattern=r"^[0-9a-f]{10}$")
    step: Literal[300, 3600]
    start: int = Field(ge=0)
    rows: list[Row] = Field(max_length=300)

    @model_validator(mode="after")
    def canonical(self):
        if self.start % self.step:
            raise ValueError("a window starts at a multiple of its step")
        for row in self.rows:
            if row[4] is not None and str(ipaddress.ip_address(row[4])) != row[4]:
                raise ValueError("a peer is one canonical address")
        return self


class NodeReport(StrictModel):
    # "schema" is the wire name; the attribute may not shadow BaseModel.schema.
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    version: Literal[1] = Field(alias="schema")
    session: str = Field(pattern=r"^[0-9a-f]{12}$")
    at: int
    state: Literal["on", "off", "paused", "tripped"]
    taps: Count
    pps: Count
    sample: int = Field(ge=1, le=256)
    unreadable: Count
    unstored: Count
    lost_windows: Count
    records: list[TrafficRecord] = Field(max_length=512)


class TrafficFilters(StrictModel):
    direction: Literal["in", "out"] | None = None
    family: Literal[4, 6] | None = None
    protocol: Literal["tcp", "udp", "icmp", "other"] | None = None
    scope: Literal["internal", "external"] | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    peer: str | None = Field(default=None, max_length=45)
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")

    @field_validator("peer")
    @classmethod
    def one_address(cls, value: str | None) -> str | None:
        return None if value is None else str(ipaddress.ip_address(value.strip()))


class AdminViewRequest(StrictModel):
    scope: Literal["all", "project", "network", "instance"]
    target_id: str | None = Field(default=None, pattern=r"^[0-9a-fA-F-]{32,36}$")
    reason: str = Field(min_length=5, max_length=300)

    @model_validator(mode="after")
    def exact_target(self):
        if (self.scope == "all") != (self.target_id is None):
            raise ValueError("target_id belongs to every scope except all")
        self.reason = " ".join(self.reason.split())
        if len(self.reason) < 5:
            raise ValueError("a reason is required")
        return self


class NodePauseRequest(StrictModel):
    paused: bool = Field(strict=True)
