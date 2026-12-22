from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

#: A beam's long sides, by compas_timber ``ref_side_index``. 4 and 5 are its end faces.
LONG_SIDES = (0, 1, 2, 3)

#: The strategies each processing can be made with, by ``PROCESSING_NAME``: method names of
#: the matching easyhops strategy class, the default first. ``macro`` marks a strategy whose
#: toolpath HOPS computes itself, from a CALL.
STRATEGIES: Dict[str, List[Dict[str, Any]]] = {
    "JackRafterCut": [
        {"name": "sawing", "label": "Sawing", "macro": False},
        {"name": "milling", "label": "Milling", "macro": False},
        {"name": "open_pocket", "label": "Open pocket", "macro": True},
        {"name": "contour_pocket", "label": "Contour pocket", "macro": True},
    ],
    "Lap": [
        {"name": "pocketing", "label": "Pocketing", "macro": False},
        {"name": "milling", "label": "Milling", "macro": False},
    ],
    "DoubleCut": [
        {"name": "milling", "label": "Milling", "macro": False},
        {"name": "pocketing", "label": "Pocketing", "macro": False},
    ],
    "BirdsMouth": [{"name": "milling", "label": "Milling", "macro": False}],
    "StepJoint": [{"name": "milling", "label": "Milling", "macro": False}],
    "LongitudinalCut": [{"name": "contouring", "label": "Contouring", "macro": False}],
    "Drilling": [
        {"name": "drilling", "label": "Drilling", "macro": True},
        {"name": "pocketing", "label": "Pocketing", "macro": False},
    ],
    "Pocket": [{"name": "pocketing", "label": "Pocketing", "macro": False}],
}

# Machining order within a setup, by processing: lower first. From the T2 exporter, where
# drilling comes first and end cuts before the joinery they would otherwise splinter.
_ORDER = {"Drilling": 0, "JackRafterCut": 1, "Lap": 2, "BirdsMouth": 3, "DoubleCut": 4, "StepJoint": 5}
_ORDER_UNLISTED = 50


class PlanError(ValueError):
    """An edit that would make a plan this module cannot machine, refused with the reason."""


@dataclass
class Setup:
    """One way the beam lies on the machine: ``up_side`` faces up, its opposite is clamped.

    ``consoles`` are the machine's console positions for it (K1..K6, workpiece X in mm) and
    ``clamps`` the clamps on them (``{"console": index, "y": workpiece Y, "type": name}``).
    Empty until placed (see `easyhops.machine.placement`).
    """

    up_side: int
    consoles: List[float] = field(default_factory=list)
    clamps: List[dict] = field(default_factory=list)

    def to_data(self) -> dict:
        return {"up_side": self.up_side, "consoles": list(self.consoles), "clamps": [dict(c) for c in self.clamps]}

    @classmethod
    def from_data(cls, data: dict) -> "Setup":
        return cls(
            up_side=int(data["up_side"]),
            consoles=[float(k) for k in data.get("consoles", [])],
            clamps=[dict(c) for c in data.get("clamps", [])],
        )


@dataclass
class Step:
    """One processing, machined in ``setup`` (an index into the plan's setups) with ``strategy``.

    ``strategy`` is None when no strategy exists for the processing yet. ``tool`` and
    ``params`` are what the strategy is given beyond the processing; empty means its defaults.
    """

    processing: int
    setup: int = 0
    strategy: Optional[str] = None
    tool: Optional[str] = None
    params: Dict[str, Any] = field(default_factory=dict)

    def to_data(self) -> dict:
        return {
            "processing": self.processing,
            "setup": self.setup,
            "strategy": self.strategy,
            "tool": self.tool,
            "params": dict(self.params),
        }

    @classmethod
    def from_data(cls, data: dict) -> "Step":
        return cls(
            processing=int(data["processing"]),
            setup=int(data.get("setup", 0)),
            strategy=data.get("strategy"),
            tool=data.get("tool"),
            params=dict(data.get("params", {})),
        )


@dataclass
class BeamPlan:
    """How one beam is machined: its setups and its steps, in machining order."""

    beam: str
    setups: List[Setup]
    steps: List[Step]

    @property
    def flipped(self) -> bool:
        return len(self.setups) == 2

    def to_data(self) -> dict:
        return {
            "beam": self.beam,
            "setups": [s.to_data() for s in self.setups],
            "steps": [s.to_data() for s in self.steps],
        }

    @classmethod
    def from_data(cls, data: dict) -> "BeamPlan":
        return cls(
            beam=data["beam"],
            setups=[Setup.from_data(s) for s in data["setups"]],
            steps=[Step.from_data(s) for s in data["steps"]],
        )

    def ordered_steps(self) -> List[Step]:
        """The steps as the machine runs them: setup by setup, each in plan order."""
        return sorted(self.steps, key=lambda s: s.setup)


@dataclass
class PlanWarning:
    """Something about a plan to look at. ``level`` is "warning" or "error"; ``step`` the index
    into ``plan.steps`` it is about, or None for the whole plan."""

    level: str
    message: str
    step: Optional[int] = None

    def to_data(self) -> dict:
        return {"level": self.level, "message": self.message, "step": self.step}


def clamped_side(up_side: int) -> int:
    """The long side lying on the clamps when ``up_side`` faces up."""
    return (up_side + 2) % 4


def _side(processing) -> Optional[int]:
    return getattr(processing, "ref_side_index", None)


def machine_side(beam) -> int:
    """The long side to machine the beam with facing up, when nobody has chosen one.

    The beam's ``ref_side_index`` attribute when it has one (a compas_timber model may carry
    it); otherwise the long side with the fewest processings on its opposite side, which
    would need a flip, then the most on itself.
    """
    chosen = getattr(beam, "attributes", {}).get("ref_side_index")
    if chosen in LONG_SIDES:
        return chosen
    sides = [_side(p) for p in beam.features]
    return min(LONG_SIDES, key=lambda s: (sides.count(clamped_side(s)), -sides.count(s), s))


def _default_strategy(processing) -> Optional[str]:
    options = STRATEGIES.get(processing.PROCESSING_NAME)
    return options[0]["name"] if options else None


def default_plan(beam, name: Optional[str] = None, up_side: Optional[int] = None) -> BeamPlan:
    """A first plan for ``beam``, to be corrected by hand.

    With ``up_side`` (default: `machine_side`) facing up. A processing on the side that would
    then be clamped gets a setup of its own before a flip, with the opposite side up, as the T2
    exporter did. Steps are ordered by `_ORDER` within each setup.
    """
    up = machine_side(beam) if up_side is None else up_side
    down = clamped_side(up)
    needs_flip = any(_side(p) == down for p in beam.features)
    setups = [Setup(down), Setup(up)] if needs_flip else [Setup(up)]

    steps = []
    for index, processing in enumerate(beam.features):
        setup = 0 if (needs_flip and _side(processing) == down) else len(setups) - 1
        steps.append(Step(processing=index, setup=setup, strategy=_default_strategy(processing)))
    steps.sort(key=lambda s: (s.setup, _ORDER.get(beam.features[s.processing].PROCESSING_NAME, _ORDER_UNLISTED)))
    return BeamPlan(beam=name if name is not None else getattr(beam, "name", ""), setups=setups, steps=steps)


def check(beam, plan: BeamPlan) -> List[PlanWarning]:
    """What is wrong or worth a look in ``plan`` for ``beam``, step by step."""
    warnings: List[PlanWarning] = []
    if not 1 <= len(plan.setups) <= 2:
        warnings.append(PlanWarning("error", "A plan has one setup, or two with a flip; this one has {}.".format(len(plan.setups))))
    if plan.flipped and plan.setups[1].up_side != clamped_side(plan.setups[0].up_side):
        warnings.append(PlanWarning("error", "The second setup must have the first one's opposite side up (a 180° flip)."))

    seen = {}
    for i, step in enumerate(plan.steps):
        if not 0 <= step.processing < len(beam.features):
            warnings.append(PlanWarning("error", "Step points at processing {}, which the beam does not have.".format(step.processing), i))
            continue
        if step.processing in seen:
            warnings.append(PlanWarning("error", "Processing {} is machined twice.".format(step.processing), i))
        seen[step.processing] = i
        processing = beam.features[step.processing]
        name = processing.PROCESSING_NAME
        options = [o["name"] for o in STRATEGIES.get(name, [])]
        if not options:
            warnings.append(PlanWarning("error", "No strategy for {} yet: it will not be machined.".format(name), i))
        elif step.strategy not in options:
            warnings.append(PlanWarning("error", "{} has no strategy '{}'. Choose one of: {}.".format(name, step.strategy, ", ".join(options)), i))
        if not 0 <= step.setup < len(plan.setups):
            warnings.append(PlanWarning("error", "Step is in setup {}, which the plan does not have.".format(step.setup + 1), i))
            continue
        if _side(processing) == clamped_side(plan.setups[step.setup].up_side):
            warnings.append(
                PlanWarning(
                    "warning",
                    "{} is on side {}, which lies on the clamps in setup {}. Consider a flip.".format(
                        name, _side(processing), step.setup + 1
                    ),
                    i,
                )
            )
    for index, processing in enumerate(beam.features):
        if index not in seen:
            warnings.append(PlanWarning("error", "{} (processing {}) has no step: it will not be machined.".format(processing.PROCESSING_NAME, index)))
    return warnings


# ---------------------------------------------------------------------------
# Edits: each returns a new plan and leaves the one it was given as it was.
# ---------------------------------------------------------------------------


def _copy(plan: BeamPlan) -> BeamPlan:
    return BeamPlan.from_data(plan.to_data())


def flip(plan: BeamPlan, before: bool = True) -> BeamPlan:
    """Add the second setup, with the opposite side up. ``before``: it comes first, as the T2
    exporter machined, so the current setup becomes setup 2. Its steps stay where they are."""
    if plan.flipped:
        raise PlanError("The plan already has a flip; a beam has at most two setups.")
    new = _copy(plan)
    first = plan.setups[0]  # the flip turns the beam over in place: it starts with the same supports
    other = Setup(clamped_side(first.up_side), consoles=list(first.consoles), clamps=[dict(c) for c in first.clamps])
    if before:
        new.setups.insert(0, other)
        for step in new.steps:
            step.setup += 1
    else:
        new.setups.append(other)
    return new


def unflip(plan: BeamPlan, keep: int = 1) -> BeamPlan:
    """Back to one setup, ``keep``'s: every step moves into it."""
    if not plan.flipped:
        raise PlanError("The plan has no flip to remove.")
    new = _copy(plan)
    new.setups = [new.setups[keep]]
    for step in new.steps:
        step.setup = 0
    return new


def move_step(plan: BeamPlan, step: int, to: int, setup: Optional[int] = None) -> BeamPlan:
    """Move step ``step`` to position ``to`` of the steps, and into ``setup`` if given.

    The steps stay grouped by setup: a step dropped among another setup's steps joins that setup
    unless ``setup`` says otherwise.
    """
    if not 0 <= step < len(plan.steps):
        raise PlanError("There is no step {}.".format(step))
    if setup is not None and not 0 <= setup < len(plan.setups):
        raise PlanError("There is no setup {}.".format(setup + 1))
    new = _copy(plan)
    moved = new.steps.pop(step)
    to = max(0, min(to, len(new.steps)))
    if setup is None:
        neighbour = new.steps[to - 1] if to > 0 else (new.steps[0] if new.steps else None)
        if neighbour is not None:
            moved.setup = neighbour.setup
    else:
        moved.setup = setup
    new.steps.insert(to, moved)
    new.steps = new.ordered_steps()
    return new


def set_strategy(plan: BeamPlan, step: int, strategy: str, beam=None) -> BeamPlan:
    """Machine step ``step`` with ``strategy``; checked against `STRATEGIES` when ``beam`` is given."""
    if not 0 <= step < len(plan.steps):
        raise PlanError("There is no step {}.".format(step))
    if beam is not None:
        name = beam.features[plan.steps[step].processing].PROCESSING_NAME
        options = [o["name"] for o in STRATEGIES.get(name, [])]
        if strategy not in options:
            raise PlanError("{} has no strategy '{}'. Choose one of: {}.".format(name, strategy, ", ".join(options) or "none yet"))
    new = _copy(plan)
    new.steps[step].strategy = strategy
    new.steps[step].params = {}
    return new


def set_supports(plan: BeamPlan, setup: int, consoles: Optional[List[float]] = None, clamps: Optional[List[dict]] = None) -> BeamPlan:
    """Set setup ``setup``'s console positions (K1..K6) and/or clamps; None keeps what it has."""
    if not 0 <= setup < len(plan.setups):
        raise PlanError("There is no setup {}.".format(setup + 1))
    new = _copy(plan)
    if consoles is not None:
        new.setups[setup].consoles = [float(k) for k in consoles]
    if clamps is not None:
        new.setups[setup].clamps = [dict(c) for c in clamps]
    return new


def move_console(plan: BeamPlan, setup: int, console: int, k: float) -> BeamPlan:
    """Move console ``console`` (0 for K1) of setup ``setup`` to workpiece X ``k``."""
    if not 0 <= setup < len(plan.setups):
        raise PlanError("There is no setup {}.".format(setup + 1))
    consoles = list(plan.setups[setup].consoles)
    if not 0 <= console < len(consoles):
        raise PlanError("There is no console K{}.".format(console + 1))
    consoles[console] = float(k)
    return set_supports(plan, setup, consoles=consoles)
