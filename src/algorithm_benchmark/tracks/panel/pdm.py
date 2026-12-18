"""Versioned, application-independent interchange for the supported PDM subset."""

from collections.abc import Iterable
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from ...models.common import Definition, Identifier, Model, Ref, Text

Length = Annotated[int, Field(gt=0, le=100_000)]
Coordinate = Annotated[int, Field(ge=0, le=100_000)]
Gap = Annotated[int, Field(ge=0, le=100_000)]
Box = tuple[int, int, int, int]


def indexed[T](values: Iterable[T]) -> dict[str, T]:
    return {value.id: value for value in values}


def unique[T](values: tuple[T, ...], label: str) -> dict[str, T]:
    result = indexed(values)
    if len(result) != len(values):
        raise ValueError(f"Duplicate {label} ID")
    return result


def contains(outer: Box, inner: Box) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and outer[2] >= inner[2] and outer[3] >= inner[3]


def separation(left: Box, right: Box) -> int:
    return max(right[0] - left[2], left[0] - right[2], right[1] - left[3], left[1] - right[3])


class Point(Model):
    x: Coordinate
    y: Coordinate


class Rect(Point):
    id: Identifier
    width: Length
    height: Length

    @property
    def box(self) -> Box:
        return self.x, self.y, self.x + self.width, self.y + self.height


class Keepout(Rect):
    blocks_routing: bool


class Rail(Model):
    id: Identifier
    x_start: Coordinate
    x_end: Coordinate
    y: Coordinate


class Slot(Point):
    id: Identifier
    rail_id: Identifier | None = None
    outlet_id: Identifier | None = None


class Terminal(Point):
    id: Identifier


class Component(Model):
    id: Identifier
    width: Length
    height: Length
    orientation_deg: Literal[0]
    mounting: Literal["din", "plate"]
    allowed_rails: tuple[Identifier, ...] = ()
    required_zones: tuple[Identifier, ...] = ()
    preferred_zones: tuple[Identifier, ...] = ()
    functional_group: Identifier | None = None
    terminals: tuple[Terminal, ...]

    def box_at(self, slot: Slot) -> Box:
        return slot.x, slot.y, slot.x + self.width, slot.y + self.height


class Endpoint(Model):
    component_id: Identifier
    terminal_id: Identifier


class Net(Model):
    id: Identifier
    endpoints: tuple[Endpoint, Endpoint]


class ChannelNode(Point):
    id: Identifier


class ChannelLink(Model):
    id: Identifier
    start_id: Identifier
    end_id: Identifier


class RoutingGraph(Model):
    nodes: Annotated[tuple[ChannelNode, ...], Field(min_length=1, max_length=2000)]
    links: Annotated[tuple[ChannelLink, ...], Field(max_length=5000)]


class Provenance(Model):
    kind: Literal["synthetic", "project"]
    source_id: Identifier
    revision: Identifier
    redistribution: Literal["approved", "restricted"]
    evidence: Text
    tier: Literal["small", "medium", "large"] | None = None
    scenario: Identifier | None = None
    generator_seed: Annotated[int, Field(ge=0, lt=2**63)] | None = None

    @model_validator(mode="after")
    def check_synthetic_source(self) -> Self:
        generator_data = (self.tier, self.scenario, self.generator_seed)
        if self.kind == "synthetic" and (
            any(value is None for value in generator_data) or self.redistribution != "approved"
        ):
            raise ValueError("Synthetic inputs require a tier, scenario, generator seed and approved redistribution")
        return self


class RuleSource(Model):
    kind: Literal["synthetic_placeholder", "reviewed_project"]
    reference: Text
    revision: Text
    reviewed_by: Text | None = None

    @model_validator(mode="after")
    def check_review(self) -> Self:
        if self.kind == "reviewed_project" and self.reviewed_by is None:
            raise ValueError("Project rules require a named reviewer and a source revision")
        return self


class GapRule(Model):
    mm: Gap
    source: RuleSource


class RuleProfile(Definition):
    classification: Literal["synthetic", "reviewed_project"]
    component_clearance: GapRule
    keepout_clearance: GapRule

    @model_validator(mode="after")
    def consistent_sources(self) -> Self:
        expected = "synthetic_placeholder" if self.classification == "synthetic" else "reviewed_project"
        if any(rule.source.kind != expected for rule in (self.component_clearance, self.keepout_clearance)):
            raise ValueError("Each clearance rule must have source evidence matching the profile classification")
        return self


def crosses(keepout: Keepout, first: ChannelNode, second: ChannelNode) -> bool:
    left, bottom, right, top = keepout.box
    if first.x == second.x:
        y0, y1 = sorted((first.y, second.y))
        return left < first.x < right and max(y0, bottom) < min(y1, top)
    x0, x1 = sorted((first.x, second.x))
    return bottom < first.y < top and max(x0, left) < min(x1, right)


class PhysicalDesign(Model):
    schema_version: Literal["panel-pdm/1.0"]
    id: Identifier
    revision: Identifier
    unit: Literal["mm"]
    frame: Literal["bottom_left_xy"]
    width: Length
    height: Length
    provenance: Provenance
    rule_profile_ref: Ref
    components: Annotated[tuple[Component, ...], Field(min_length=2, max_length=100)]
    slots: Annotated[tuple[Slot, ...], Field(min_length=1, max_length=500)]
    rails: tuple[Rail, ...]
    zones: tuple[Rect, ...]
    keepouts: Annotated[tuple[Keepout, ...], Field(max_length=100)]
    nets: Annotated[tuple[Net, ...], Field(min_length=1, max_length=500)]
    routing: RoutingGraph | None = None

    @property
    def box(self) -> Box:
        return 0, 0, self.width, self.height

    @model_validator(mode="after")
    def validate_relationships(self) -> Self:
        rails = unique(self.rails, "rail")
        zones = unique(self.zones, "zone")
        unique(self.keepouts, "keepout")
        slots = unique(self.slots, "slot")
        components = unique(self.components, "component")
        unique(self.nets, "net")
        if any(not contains(self.box, area.box) for area in (*self.zones, *self.keepouts)):
            raise ValueError("Zone or keepout lies outside the enclosure")
        if any(not (rail.x_start < rail.x_end <= self.width and rail.y < self.height) for rail in self.rails):
            raise ValueError("Invalid enclosure rail geometry")
        nodes = self._validate_graph()
        for slot in slots.values():
            if slot.x >= self.width or slot.y >= self.height:
                raise ValueError(f"Slot {slot.id} is outside the enclosure")
            if slot.rail_id is not None:
                rail = rails.get(slot.rail_id)
                if rail is None or rail.y != slot.y or not rail.x_start <= slot.x < rail.x_end:
                    raise ValueError(f"Slot {slot.id} has an invalid rail anchor")
            if self.routing is not None and slot.outlet_id not in nodes:
                raise ValueError(f"Slot {slot.id} requires a declared routing outlet")
            if self.routing is None and slot.outlet_id is not None:
                raise ValueError(f"Slot {slot.id} names an outlet without a routing graph")
        terminals = {}
        for part in components.values():
            terminals[part.id] = unique(part.terminals, f"terminal on {part.id}")
            if any(t.x > part.width or t.y > part.height for t in part.terminals):
                raise ValueError(f"Terminal on {part.id} lies outside its footprint")
            if (part.mounting == "din") != bool(part.allowed_rails):
                raise ValueError(f"Component {part.id} requires an explicit mounting-compatible rail selection")
            for refs, available in ((part.allowed_rails, rails), (part.required_zones, zones), (part.preferred_zones, zones)):
                if len(set(refs)) != len(refs) or set(refs) - available.keys():
                    raise ValueError(f"Component {part.id} has duplicate or unknown rail/zone references")
        for net in self.nets:
            if net.endpoints[0].component_id == net.endpoints[1].component_id:
                raise ValueError(f"Net {net.id} must connect two distinct components")
            for endpoint in net.endpoints:
                if endpoint.terminal_id not in terminals.get(endpoint.component_id, {}):
                    raise ValueError(f"Net {net.id} references an unknown component terminal")
        return self

    def _validate_graph(self) -> dict[str, ChannelNode]:
        if self.routing is None:
            return {}
        nodes = unique(self.routing.nodes, "routing node")
        unique(self.routing.links, "routing link")
        if len({(node.x, node.y) for node in nodes.values()}) != len(nodes):
            raise ValueError("Routing node coordinates must be unique")
        if any(node.x > self.width or node.y > self.height for node in nodes.values()):
            raise ValueError("Routing node is outside the enclosure")
        if any(
            area.blocks_routing and area.x < node.x < area.x + area.width and area.y < node.y < area.y + area.height
            for node in nodes.values() for area in self.keepouts
        ):
            raise ValueError("Routing node lies inside a routing keepout")
        connections = set()
        for link in self.routing.links:
            first, second = nodes.get(link.start_id), nodes.get(link.end_id)
            if first is None or second is None or (first.x == second.x) == (first.y == second.y):
                raise ValueError(f"Link {link.id} requires distinct orthogonal routing nodes")
            pair = frozenset((first.id, second.id))
            if pair in connections:
                raise ValueError(f"Duplicate routing connection {link.id}")
            connections.add(pair)
            if any(keepout.blocks_routing and crosses(keepout, first, second) for keepout in self.keepouts):
                raise ValueError(f"Link {link.id} crosses a routing keepout")
        return nodes


class PanelInput(Model):
    pdm: PhysicalDesign
    rules: RuleProfile

    @model_validator(mode="after")
    def validate_profile(self) -> Self:
        if self.pdm.rule_profile_ref != self.rules.ref:
            raise ValueError("PDM refers to a different rule profile or revision")
        if (self.pdm.provenance.kind == "synthetic") != (self.rules.classification == "synthetic"):
            raise ValueError("Project and synthetic input require their corresponding rule classifications")
        return self


class Assignment(Model):
    component_id: Identifier
    slot_id: Identifier


class PanelDecision(Model):
    placements: tuple[Assignment, ...]


class MountedComponent(Assignment, Point):
    orientation_deg: Literal[0]
    rail_id: Identifier | None
    functional_group: Identifier | None
    zone_ids: tuple[Identifier, ...]
    terminals: tuple[Terminal, ...]


class LayoutSource(Model):
    experiment_id: Identifier
    run_id: Identifier
    solution_id: Identifier
    assessment_id: Identifier


class PanelLayout(Model):
    schema_version: Literal["panel-layout/1.0"] = "panel-layout/1.0"
    pdm_ref: Ref
    pdm_sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    rule_profile_ref: Ref
    rule_profile_sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    unit: Literal["mm"] = "mm"
    frame: Literal["bottom_left_xy"] = "bottom_left_xy"
    placements: tuple[MountedComponent, ...]
    nets: tuple[Net, ...]
    source: LayoutSource | None = Field(default=None, exclude_if=lambda value: value is None)
