"""Cold finite-state panel MILP with the same hard rules as the scalar slot model."""

from importlib.metadata import version
from math import isfinite
from typing import Annotated
from warnings import catch_warnings, filterwarnings

from pydantic import Field

from ...models.common import Model
from .algorithms import Outcome, PanelAdapter, candidate_for
from .formulation import choices, panel_input
from .pdm import indexed, separation


class MILPParameters(Model):
    relative_gap: Annotated[float, Field(ge=0, lt=1)] = 0.0


class MILPPanel(PanelAdapter):
    def prepare(self, cpm, parameters, context):
        return panel_input(cpm), MILPParameters.model_validate(parameters)

    def execute(self, prepared, context):
        data, settings = prepared
        if not context.remaining_wall_ns():
            return Outcome("time_limit", (), {})
        import numpy as np
        from scipy.optimize import Bounds, LinearConstraint, milp
        from scipy.sparse import coo_array

        domains = choices(data)
        parts = indexed(data.pdm.components)
        if any(not domain for domain in domains.values()):
            return Outcome("completed", (), {"native_status": "empty_slot_domain", "proof_within_deadline": True})

        variables = {}
        n = 0
        for component, slots in domains.items():
            variables[component] = [(n + index, slot) for index, slot in enumerate(slots)]
            n += len(slots)
        selectors = n
        rows, columns, coefficients, lower, upper = [], [], [], [], []

        def constraint(entries, lb, ub):
            row = len(lower)
            for column, coefficient in entries:
                rows.append(row)
                columns.append(column)
                coefficients.append(coefficient)
            lower.append(lb)
            upper.append(ub)

        for component_states in variables.values():
            constraint(((index, 1) for index, _ in component_states), 1, 1)
        gap = data.rules.component_clearance.mm
        components = tuple(variables)
        conflicts = 0
        for i, first in enumerate(components):
            for second in components[:i]:
                for a, slot in variables[first]:
                    if not context.remaining_wall_ns():
                        return Outcome("time_limit", (), {"native_status": "model_build_time_limit"})
                    left = parts[first].box_at(slot)
                    for b, next_slot in variables[second]:
                        if separation(left, parts[second].box_at(next_slot)) < gap:
                            constraint(((a, 1), (b, 1)), -np.inf, 1)
                            conflicts += 1
        terminals = {part.id: indexed(part.terminals) for part in parts.values()}
        for net in data.pdm.nets:
            first, second = net.endpoints
            for axis in ("x", "y"):
                a = terminals[first.component_id][first.terminal_id]
                b = terminals[second.component_id][second.terminal_id]
                difference = getattr(a, axis) - getattr(b, axis)
                entries = [(index, getattr(slot, axis)) for index, slot in variables[first.component_id]]
                entries += [(index, -getattr(slot, axis)) for index, slot in variables[second.component_id]]
                for sign in (-1, 1):
                    constraint([*((index, sign * coefficient) for index, coefficient in entries), (n, -1)],
                               -np.inf, -sign * difference)
                n += 1
        matrix = coo_array((coefficients, (rows, columns)), shape=(len(lower), n)).tocsc()
        objective = np.r_[np.zeros(selectors), np.ones(n-selectors)]
        bounds = Bounds(np.zeros(n), np.r_[np.ones(selectors), np.full(n-selectors, np.inf)])
        options = {"mip_rel_gap": settings.relative_gap, "threads": 1}
        remaining = context.remaining_wall_ns() - 35_000_000
        if remaining <= 0:
            return Outcome("time_limit", (), {"native_status": "model_build_time_limit"})
        options["time_limit"] = remaining / 1e9
        with catch_warnings():
            # SciPy forwards the pinned HiGHS thread option to the backend.
            filterwarnings("ignore", message=r"Unrecognized options detected: .*threads.*", category=RuntimeWarning)
            result = milp(objective, integrality=np.r_[np.ones(selectors), np.zeros(n-selectors)], bounds=bounds,
                          constraints=LinearConstraint(matrix, lower, upper), options=options)

        def finite(name):
            value = getattr(result, name, None)
            return float(value) if value is not None and isfinite(value) else None

        diagnostics = {
            "native_status": int(result.status), "message": str(result.message), "mip_gap": finite("mip_gap"),
            "mip_nodes": finite("mip_node_count"), "best_bound": finite("mip_dual_bound"),
            "pair_conflicts": conflicts, "scipy": version("scipy"), "native_wall_limit_ns": remaining, "threads": 1,
        }
        candidates = ()
        if result.x is not None and all(abs(value - round(value)) <= 1e-5 for value in result.x[:selectors]):
            selected = {component: [slot for index, slot in states if result.x[index] > .5]
                        for component, states in variables.items()}
            if all(len(slots) == 1 for slots in selected.values()):
                point = candidate_for({component: slots[0] for component, slots in selected.items()}, data, context)
                if context.timely(point.position.elapsed_ns):
                    candidates = (point,)
        reason = "time_limit" if result.status == 1 or not context.remaining_wall_ns() else "completed"
        if result.status not in (0, 1, 2) or (result.status == 0 and not candidates and reason == "completed"):
            return Outcome("error", candidates, diagnostics, "MILP response did not contain a valid integral placement")
        return Outcome(reason, candidates, diagnostics)
