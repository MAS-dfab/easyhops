from __future__ import annotations

import ast
import math
import warnings as _warnings
from dataclasses import dataclass
from dataclasses import field
from typing import Any
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

from .. import strategies
from ..hop_core import HopsSystemVars
from ..strategies import MachiningWarning
from ..strategies._work_planes import _refusal
from ..work_planes import WorkPlane

#: A beam's long sides, by compas_timber ``ref_side_index``. 4 and 5 are its end faces.
LONG_SIDES = (0, 1, 2, 3)

#: Settings of the easyhops strategies that have any, as `STRATEGIES` ``params`` declare them.
_ENGAGEMENT = {
    "name": "engagement_ratio",
    "label": "engagement",
    "help": "share of the tool's chip area (diameter × max. depth) cut per pass: less makes more passes",
    "unit": "",
    "default": 0.5,
    "low": 0.05,
    "high": 1.0,
    "step": 0.05,
    "type": "number",
}
_SPLINTERING = {
    "name": "avoid_splintering",
    "label": "avoid splintering",
    "help": "a scoring pass from the exit edge before the deepest pass, so the fibres don't tear out",
    "unit": "",
    "default": False,
    "type": "boolean",
}

#: The strategies each processing can be made with, by ``PROCESSING_NAME``: method names of
#: the matching easyhops strategy class, the default first. ``macro`` marks a strategy whose
#: toolpath HOPS computes itself, from a CALL. ``split`` marks one that can be split across the
#: flip (`split_step`): it takes the ``depth`` to cut to below the top. ``tool_type`` is the kind of
#: tool it machines with (a `~easyhops.tool_library.ToolCallType` name) and ``default_tool`` the HOPS
#: number of the tool the default plan changes to for it: the one the strategy's own code falls back to.
#: ``params`` are the settings a person may change (see `set_params`): each a dict with ``name``,
#: ``label``, ``help``, ``unit``, ``default`` (None: the strategy decides, e.g. from the tool), ``type``
#: (``number``, ``integer``, ``choice`` or ``boolean``), and ``low``, ``high`` and ``step`` for a
#: number or ``choices`` for a choice.
#: ``reach`` marks one that takes how deep its tool reaches (``reach``, mm: the usable length in the
#: machine's tool file), given when the plan is run with the tool library (`run_step`).
#: ``tool_diameter`` marks one whose tool must be as wide as what it cuts, as a drill: it takes the
#: tool's diameter (``tool_diameter``, mm), given in the same way.
#: Other packages add their strategies with `register_strategy`.
STRATEGIES: Dict[str, List[Dict[str, Any]]] = {
    "JackRafterCut": [
        {"name": "sawing", "label": "Sawing", "macro": False, "split": True, "tool_type": "SAW", "default_tool": 201},
        {"name": "milling", "label": "Milling", "macro": False, "tool_type": "ROUTER", "default_tool": 504},
        {"name": "open_pocket", "label": "Open pocket", "macro": True, "tool_type": "ROUTER", "default_tool": 504},
        {"name": "contour_pocket", "label": "Contour pocket", "macro": True, "tool_type": "ROUTER", "default_tool": 503},
    ],
    "Lap": [
        {"name": "pocketing", "label": "Pocketing", "macro": False, "tool_type": "ROUTER", "default_tool": 503},
        {"name": "milling", "label": "Milling", "macro": False, "tool_type": "ROUTER", "default_tool": 503},
    ],
    "DoubleCut": [
        {
            "name": "milling",
            "label": "Milling",
            "macro": False,
            "tool_type": "ROUTER",
            "default_tool": 503,
            "params": [_ENGAGEMENT, _SPLINTERING],
        },
        {"name": "pocketing", "label": "Pocketing", "macro": False, "tool_type": "ROUTER", "default_tool": 503},
    ],
    "BirdsMouth": [
        {
            "name": "milling",
            "label": "Milling",
            "macro": False,
            "tool_type": "ROUTER",
            "default_tool": 503,
            "params": [_ENGAGEMENT, _SPLINTERING],
        }
    ],
    "StepJoint": [{"name": "milling", "label": "Milling", "macro": False, "tool_type": "ROUTER", "default_tool": 503}],
    "LongitudinalCut": [
        {
            "name": "contouring",
            "label": "Contouring",
            "macro": False,
            "tool_type": "ROUTER",
            "default_tool": 503,
            "params": [dict(_ENGAGEMENT, help="share of the tool's max. depth cut per pass: less makes more passes")],
        }
    ],
    "Drilling": [
        {"name": "drilling", "label": "Drilling", "macro": True, "reach": True, "tool_diameter": True, "tool_type": "ROUTER", "default_tool": 607},
        {"name": "pocketing", "label": "Pocketing", "macro": False, "tool_type": "ROUTER", "default_tool": 404},
    ],
    "Pocket": [{"name": "pocketing", "label": "Pocketing", "macro": False, "tool_type": "ROUTER", "default_tool": 503}],
}


def strategy_option(processing_name: str, strategy: Optional[str]) -> Optional[Dict[str, Any]]:
    """The `STRATEGIES` entry of ``strategy`` for a ``processing_name``, or None when there is none."""
    return next((o for o in STRATEGIES.get(processing_name, []) if o["name"] == strategy), None)


def _machine_tool(library, tool: int):
    """The tool HOPS calls ``tool`` in ``library`` (a `~easyhops.tool_library.ToolLibrary`) and its
    cutting edge, ``(ToolData, CuttingEdge)``, or None when the machine has no such tool."""
    return next(((t, e) for t in library.tool_data for e in t.cutting_edges if e.id == tool), None)


#: The strategies other packages added (`register_strategy`): the function that makes each, by
#: ``(PROCESSING_NAME, name)``.
_REGISTERED: Dict[Tuple[str, str], Callable] = {}

_ENTRY_KEYS = ("name", "label", "tool_type", "default_tool")


def register_strategy(processing_name: str, entry: Dict[str, Any], run: Callable, first: bool = False) -> None:
    """Offer the strategy ``entry`` (a `STRATEGIES` entry) for ``processing_name``, made by ``run``.

    This is how a package easyhops does not depend on, such as the CAM package, adds its
    strategies: the HOPS editor registers them when it starts. Where nobody registered them, a
    plan naming one is refused by `check`.

    ``run(beam, processing, machine_ref_side_index, tool, params)`` returns the step's machinings,
    as an easyhops strategy does; ``tool`` is the step's `active_tool` (a HOPS number) and
    ``params`` its settings. It raises ValueError when it refuses and may warn `MachiningWarning` s.
    The entry's ``params``, if any, declare the settings a person may change (see `STRATEGIES`).
    ``first`` makes it the processing's default strategy.
    """
    missing = [k for k in _ENTRY_KEYS if k not in entry]
    if missing:
        raise PlanError("A strategy entry needs {}; {!r} has no {}.".format(", ".join(_ENTRY_KEYS), entry.get("name"), ", ".join(missing)))
    if strategy_option(processing_name, entry["name"]) is not None:
        raise PlanError("{} already has a strategy '{}'.".format(processing_name, entry["name"]))
    options = STRATEGIES.setdefault(processing_name, [])
    entry = dict(entry, macro=entry.get("macro", False))
    options.insert(0 if first else len(options), entry)
    _REGISTERED[(processing_name, entry["name"])] = run


def remove_strategy(processing_name: str, name: str) -> None:
    """Stop offering strategy ``name`` for ``processing_name``, e.g. where a registered one replaces
    it. Only the offer goes: an easyhops strategy's code stays."""
    if strategy_option(processing_name, name) is None:
        raise PlanError("{} has no strategy '{}' to remove.".format(processing_name, name))
    STRATEGIES[processing_name] = [o for o in STRATEGIES[processing_name] if o["name"] != name]
    _REGISTERED.pop((processing_name, name), None)


# Machining order within a setup, by processing: lower first. From the T2 exporter, where
# drilling comes first and end cuts before the joinery they would otherwise splinter.
_ORDER = {"Drilling": 0, "JackRafterCut": 1, "Lap": 2, "BirdsMouth": 3, "DoubleCut": 4, "StepJoint": 5}
_ORDER_UNLISTED = 50

#: How far each half of a split cut reaches past the middle of the section (mm), so the two meet;
#: less where the tool doesn't reach that far, as long as it reaches the middle.
SPLIT_OVERLAP = 2.0


class PlanError(ValueError):
    """An edit that would make a plan this module cannot machine, refused with the reason."""


@dataclass
class Setup:
    """One way the beam lies on the machine: long side ``machine_ref_side_index`` faces up, its
    opposite is clamped. The strategies take the same index.

    ``consoles`` are the machine's console positions for it (K1..K6, workpiece X in mm) and
    ``clamps`` the clamps on them (``{"console": index, "y": workpiece Y, "type": name, "rotation": degrees}``).
    Empty until placed (see `easyhops.machine.placement`).
    """

    machine_ref_side_index: int
    consoles: List[float] = field(default_factory=list)
    clamps: List[dict] = field(default_factory=list)

    def to_data(self) -> dict:
        return {
            "machine_ref_side_index": self.machine_ref_side_index,
            "consoles": list(self.consoles),
            "clamps": [dict(c) for c in self.clamps],
        }

    @classmethod
    def from_data(cls, data: dict) -> "Setup":
        return cls(
            machine_ref_side_index=int(data["machine_ref_side_index"]),
            consoles=[float(k) for k in data.get("consoles", [])],
            clamps=[dict(c) for c in data.get("clamps", [])],
        )


@dataclass
class Step:
    """One processing, machined in ``setup`` (an index into the plan's setups) with ``strategy``.

    ``strategy`` is None when no strategy exists for the processing yet. ``params`` are the
    settings the strategy is given beyond the processing (see `set_params`); empty means its
    defaults. The tool is not the step's: it comes from the plan's tool changes (`active_tool`).

    ``half`` is 1 or 2 for a cut split across the flip (see `split_step`): each half is made from
    its own setup's top, to half the depth and `SPLIT_OVERLAP` more. ``accepted_warnings`` are the
    codes of the strategy's `MachiningWarning` s the user accepted, e.g. ``"partial_cut"``.
    """

    processing: int
    setup: int = 0
    strategy: Optional[str] = None
    params: Dict[str, Any] = field(default_factory=dict)
    half: Optional[int] = None
    accepted_warnings: List[str] = field(default_factory=list)

    def to_data(self) -> dict:
        return {
            "processing": self.processing,
            "setup": self.setup,
            "strategy": self.strategy,
            "params": dict(self.params),
            "half": self.half,
            "accepted_warnings": list(self.accepted_warnings),
        }

    @classmethod
    def from_data(cls, data: dict) -> "Step":
        return cls(
            processing=int(data["processing"]),
            setup=int(data.get("setup", 0)),
            strategy=data.get("strategy"),
            params=dict(data.get("params", {})),
            half=data.get("half"),
            accepted_warnings=list(data.get("accepted_warnings", [])),
        )


@dataclass
class ToolChange:
    """A change to the machine tool HOPS calls ``tool`` (e.g. 503), before ``plan.steps[at]``;
    ``at`` equal to the number of steps puts it after the last. Every step after it uses that tool,
    up to the next change, across the flip too."""

    tool: int
    at: int

    def to_data(self) -> dict:
        return {"tool": self.tool, "at": self.at}

    @classmethod
    def from_data(cls, data: dict) -> "ToolChange":
        return cls(tool=int(data["tool"]), at=int(data["at"]))


@dataclass
class BeamPlan:
    """How one beam is machined: its setups, its steps in machining order, and the tool changes
    between them (in order of ``at``; of two at one place, the later wins)."""

    beam: str
    setups: List[Setup]
    steps: List[Step]
    tool_changes: List[ToolChange] = field(default_factory=list)

    @property
    def flipped(self) -> bool:
        return len(self.setups) == 2

    def to_data(self) -> dict:
        return {
            "beam": self.beam,
            "setups": [s.to_data() for s in self.setups],
            "steps": [s.to_data() for s in self.steps],
            "tool_changes": [c.to_data() for c in self.tool_changes],
        }

    @classmethod
    def from_data(cls, data: dict) -> "BeamPlan":
        """The plan from its data. A plan written before tool changes existed has none: see
        `default_tool_changes`."""
        return cls(
            beam=data["beam"],
            setups=[Setup.from_data(s) for s in data["setups"]],
            steps=[Step.from_data(s) for s in data["steps"]],
            tool_changes=[ToolChange.from_data(c) for c in data.get("tool_changes", [])],
        )

    def ordered_steps(self) -> List[Step]:
        """The steps as the machine runs them: setup by setup, each in plan order."""
        return sorted(self.steps, key=lambda s: s.setup)


@dataclass
class PlanWarning:
    """Something about a plan to look at. ``level`` is "warning" or "error"; ``step`` the index
    into ``plan.steps`` it is about, or None for the whole plan. ``code`` is set for a strategy's
    `MachiningWarning`, which the user can accept (`accept_warning`); ``accepted`` says they did."""

    level: str
    message: str
    step: Optional[int] = None
    code: Optional[str] = None
    accepted: bool = False

    def to_data(self) -> dict:
        return {"level": self.level, "message": self.message, "step": self.step, "code": self.code, "accepted": self.accepted}


def beam_name(beam, index: int) -> str:
    """What a beam is called in plans and file names: its name, else its number in the file."""
    name = getattr(beam, "name", None)
    return name if name and name != "Beam" else "Beam {}".format(index + 1)


def matches(beam, plan: BeamPlan) -> bool:
    """Whether ``plan`` has one step for each of ``beam``'s processings, as a saved plan must to be reused."""
    return sorted({s.processing for s in plan.steps}) == list(range(len(beam.features)))


def clamped_side(machine_ref_side_index: int) -> int:
    """The long side lying on the clamps when ``machine_ref_side_index`` faces up."""
    return (machine_ref_side_index + 2) % 4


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


def default_plan(beam, name: Optional[str] = None, machine_ref_side_index: Optional[int] = None) -> BeamPlan:
    """A first plan for ``beam``, to be corrected by hand: one setup, steps ordered by `_ORDER`.

    With ``machine_ref_side_index`` (default: `machine_side`) facing up. It never adds a flip:
    the flip is the user's choice, and `check` explains which processings would need one.
    """
    up = machine_side(beam) if machine_ref_side_index is None else machine_ref_side_index
    steps = [Step(processing=index, strategy=_default_strategy(p)) for index, p in enumerate(beam.features)]
    steps.sort(key=lambda s: _ORDER.get(beam.features[s.processing].PROCESSING_NAME, _ORDER_UNLISTED))
    plan = BeamPlan(beam=name if name is not None else getattr(beam, "name", ""), setups=[Setup(up)], steps=steps)
    return default_tool_changes(beam, plan)


def default_tool_changes(beam, plan: BeamPlan) -> BeamPlan:
    """``plan`` with its tool changes made again from its strategies' default tools: a change
    wherever the next step's default tool differs from the one before. A step without a strategy
    changes nothing. Also how a plan written before tool changes existed gets them."""
    new = _copy(plan)
    new.tool_changes = []
    current = None
    for i, step in enumerate(new.steps):
        option = strategy_option(beam.features[step.processing].PROCESSING_NAME, step.strategy) if 0 <= step.processing < len(beam.features) else None
        tool = (option or {}).get("default_tool")
        if tool is not None and tool != current:
            new.tool_changes.append(ToolChange(tool, i))
            current = tool
    return new


def active_tool(plan: BeamPlan, step: int) -> Optional[int]:
    """The HOPS number of the tool step ``step`` is machined with: the last tool change before it,
    or None when there is none."""
    tool = None
    for change in plan.tool_changes:
        if change.at <= step:
            tool = change.tool
    return tool


# The timeline: the steps and the tool changes as one sequence, for the edits that move steps.


def _sequence(plan: BeamPlan) -> list:
    """The plan's steps and tool changes (its own objects) in timeline order."""
    changes = sorted(plan.tool_changes, key=lambda c: c.at)
    items, k = [], 0
    for i, step in enumerate(plan.steps):
        while k < len(changes) and changes[k].at <= i:
            items.append(changes[k])
            k += 1
        items.append(step)
    return items + changes[k:]


def _by_setup(items: list) -> list:
    """``items`` grouped by setup, in order within each: a tool change goes with the step after it."""
    keys, following = [], float("inf")  # changes after the last step stay at the end
    for item in reversed(items):
        if isinstance(item, Step):
            following = item.setup
        keys.append(following)
    keys.reverse()
    return [items[i] for i in sorted(range(len(items)), key=lambda i: (keys[i], i))]


def _place(plan: BeamPlan, items: list) -> None:
    """Set ``plan``'s steps and tool changes from the timeline sequence ``items``."""
    steps, changes = [], []
    for item in items:
        if isinstance(item, Step):
            steps.append(item)
        else:
            changes.append(ToolChange(item.tool, len(steps)))
    plan.steps, plan.tool_changes = steps, changes


def _tool_before(items: list, at: int) -> Optional[int]:
    """The tool active at place ``at`` of ``items``: the last change before it, or None."""
    return next((i.tool for i in reversed(items[:at]) if isinstance(i, ToolChange)), None)


def _position(items: list, at: int) -> int:
    """Where in ``items`` step ``at`` is (after the tool changes before it); the end past the last step."""
    steps = [i for i, item in enumerate(items) if isinstance(item, Step)]
    return steps[at] if at < len(steps) else len(items)


def _strategy(processing, name: Optional[str]):
    """The easyhops strategy ``name`` for ``processing``: ``<PROCESSING_NAME>Strategies.<name>``, or None."""
    strategy_class = getattr(strategies, "{}Strategies".format(processing.PROCESSING_NAME), None)
    return getattr(strategy_class, name, None) if (strategy_class and name) else None


def _work_plane(processing, strategy, machine_ref_side_index: int) -> Optional[WorkPlane]:
    if getattr(strategy, "reference_on_top", None) and _side(processing) in LONG_SIDES:
        return WorkPlane.TOP  # the strategy references a processing on any long side onto the top first
    return WorkPlane.from_ref_sides(_side(processing), machine_ref_side_index)


def step_work_plane(beam, plan: BeamPlan, step: int) -> Optional[WorkPlane]:
    """The plane step ``step`` is machined on in its setup: TOP, FRONT, BACK, START or END.

    None when its processing lies on the clamped side, where no plane reaches. A strategy that
    references processings onto the top (as JRC sawing does) machines every long side on TOP.
    """
    s = plan.steps[step]
    processing = beam.features[s.processing]
    return _work_plane(processing, _strategy(processing, s.strategy), plan.setups[s.setup].machine_ref_side_index)


def _seed(beam, machine_ref_side_index: int) -> float:
    """Seed the part's dimensions, as HOPSJob does, for strategies to read; returns its depth."""
    width, height = beam.get_dimensions_relative_to_side(machine_ref_side_index)
    HopsSystemVars.X_DIM.set(getattr(beam, "blank_length", beam.length))
    HopsSystemVars.Y_DIM.set(width)
    HopsSystemVars.Z_DIM.set(height)
    return height


def run_step(beam, plan: BeamPlan, step: int, library=None) -> Tuple[list, List[MachiningWarning]]:
    """Make step ``step``'s machinings with its strategy, and return them with the `MachiningWarning` s raised.

    The part's dimensions are seeded for its setup's side up. A half of a split cut is made to half
    the depth and `SPLIT_OVERLAP` more, or as deep as the tool reaches: it must reach the middle,
    where the halves meet. A registered strategy (`register_strategy`) is made by its own function.

    The step is made with its `active_tool`. An easyhops strategy given its own default tool makes
    it with its built-in tool, as always; given another, it gets that tool's numbers from
    ``library``, the machine's `~easyhops.tool_library.ToolLibrary`, which is then needed.
    Raises what the strategy raises when it refuses, and `PlanError` for a tool it can't be given.
    With ``library``, a strategy marked ``reach`` or ``tool_diameter`` in `STRATEGIES` is also given its
    tool's usable length or diameter.
    """
    s = plan.steps[step]
    processing = beam.features[s.processing]
    up = plan.setups[s.setup].machine_ref_side_index
    height = _seed(beam, up)
    kwargs = dict(s.params)
    if s.half is not None:
        kwargs.update(depth=height / 2 + SPLIT_OVERLAP, min_depth=height / 2)
    tool = active_tool(plan, step)
    option = strategy_option(processing.PROCESSING_NAME, s.strategy) or {}
    if library is not None and (option.get("reach") or option.get("tool_diameter")):
        found = _machine_tool(library, tool or option["default_tool"])
        if option.get("reach") and found is not None and found[1].usable_length > 0:
            kwargs.setdefault("reach", found[1].usable_length)
        if option.get("tool_diameter") and found is not None and found[1].diameter > 0:
            kwargs.setdefault("tool_diameter", found[1].diameter)
    run = _REGISTERED.get((processing.PROCESSING_NAME, s.strategy))
    if run is None and tool is not None and tool != (strategy_option(processing.PROCESSING_NAME, s.strategy) or {}).get("default_tool"):
        if library is None:
            raise PlanError("Tool {} is not this strategy's own: making it needs the machine's tool library.".format(tool))
        kwargs["tool"] = library.machining_tool(tool)
    with _warnings.catch_warnings(record=True) as caught:
        _warnings.simplefilter("always", MachiningWarning)
        if run is not None:
            machinings = run(beam, processing, up, tool, kwargs)
        else:
            machinings = _strategy(processing, s.strategy)(processing, machine_ref_side_index=up, **kwargs)
    raised = []
    for record in caught:
        if isinstance(record.message, MachiningWarning):
            warning = record.message
            if s.half is not None:
                warning = MachiningWarning(warning.code, "Half {} of the split cut doesn't reach the middle: {}".format(s.half, warning.message))
            raised.append(warning)
        else:  # not ours to keep: shown as it would have been
            _warnings.warn_explicit(record.message, record.category, record.filename, record.lineno)
    return machinings, raised


def _halves(plan: BeamPlan, steps: List[int]) -> Optional[str]:
    """What is wrong with ``steps``, all of one processing, or None when they are one step or two halves."""
    halves = [plan.steps[i].half for i in steps]
    if len(steps) == 1:
        return None if halves[0] is None else "Half {} of a split cut has no other half.".format(halves[0])
    if sorted(h or 0 for h in halves) != [1, 2]:
        return "Processing {} is machined twice.".format(plan.steps[steps[0]].processing)
    if plan.steps[steps[0]].setup == plan.steps[steps[1]].setup:
        return "Both halves of a split cut are in setup {}: each half belongs in a setup of its own.".format(plan.steps[steps[0]].setup + 1)
    return None


def _wrong_tool(processing, option: Dict[str, Any], tool: Optional[int], library) -> Optional[str]:
    """Why the machine tool ``tool`` can't make ``processing`` with strategy ``option`` (a `STRATEGIES`
    entry), or None when it can or the step names no tool (its strategy's default is of its kind)."""
    if tool is None:
        return None
    kind = option["tool_type"].lower()
    found = _machine_tool(library, tool)
    if found is None:
        return "{} on ref side {}: the machine has no tool {}. Change to one of its {} tools before this step.".format(
            processing.PROCESSING_NAME, _side(processing), tool, kind
        )
    data = found[0]
    if data.tool_type is not None and data.tool_type.name == option["tool_type"]:
        return None
    actual = "a {}".format(data.tool_type.name.lower()) if data.tool_type is not None else "not a cutting tool"
    return "{} on ref side {}: {} needs a {} tool, but tool {} ({}) is {}. Change to a {} tool before this step.".format(
        processing.PROCESSING_NAME, _side(processing), option["label"].lower(), kind, tool, data.name, actual, kind
    )


def _drill_rise(beam, processing, machine_ref_side_index: int) -> Optional[float]:
    """How steeply a drilling runs upward into the wood with ``machine_ref_side_index`` up (degrees),
    or None when it runs level or down, or ``processing`` is not a drilling.

    A hole that runs upward is drilled from below: the spindle would sit under the drill's tip.
    """
    if processing.PROCESSING_NAME != "Drilling":
        return None
    into_wood = processing.cylinder_from_params_and_element(beam).axis.direction
    up = beam.ref_sides[machine_ref_side_index].normal
    rise = math.degrees(math.asin(max(-1.0, min(1.0, into_wood.dot(up) / (into_wood.length * up.length)))))
    return rise if rise > _LEVEL_TOLERANCE else None


#: How far above level a tool may point before the plan check calls it upward (degrees).
_LEVEL_TOLERANCE = 0.01


def check(beam, plan: BeamPlan, library=None) -> List[PlanWarning]:
    """What is wrong or worth a look in ``plan`` for ``beam``, step by step.

    Each step that passes the plan's own checks is also made with its strategy (`run_step`, with ``library``): a
    strategy's refusal is an error, and so is a `MachiningWarning` until the user accepts it
    (`accept_warning`), after which it stays as a warning. With ``library`` (the machine's
    `~easyhops.tool_library.ToolLibrary`), a step's tool must be one of the machine's, of the kind
    its strategy machines with, strategies marked ``reach`` are held to how deep it reaches, and
    those marked ``tool_diameter`` to how wide it cuts.
    """
    warnings: List[PlanWarning] = []
    if not 1 <= len(plan.setups) <= 2:
        warnings.append(PlanWarning("error", "A plan has one setup, or two with a flip; this one has {}.".format(len(plan.setups))))
    if plan.flipped and plan.setups[1].machine_ref_side_index != clamped_side(plan.setups[0].machine_ref_side_index):
        warnings.append(PlanWarning("error", "The second setup must have the first one's opposite side up (a 180° flip)."))

    by_processing: Dict[int, List[int]] = {}
    for i, step in enumerate(plan.steps):
        by_processing.setdefault(step.processing, []).append(i)

    for i, step in enumerate(plan.steps):
        if not 0 <= step.processing < len(beam.features):
            warnings.append(PlanWarning("error", "Step points at processing {}, which the beam does not have.".format(step.processing), i))
            continue
        problem = _halves(plan, by_processing[step.processing])
        if problem:
            warnings.append(PlanWarning("error", problem, i))
        processing = beam.features[step.processing]
        name = processing.PROCESSING_NAME
        options = STRATEGIES.get(name, [])
        names = [o["name"] for o in options]
        if not names:
            warnings.append(PlanWarning("error", "No strategy for {} yet: it will not be machined.".format(name), i))
            continue
        if step.strategy not in names:
            message = "{} has no strategy '{}'. Choose one of: {}.".format(name, step.strategy, ", ".join(names))
            if step.strategy is not None and _strategy(processing, step.strategy) is None:
                message += " A strategy from another package, such as the CAM ones, is known only where that package added it, as the HOPS editor does."
            warnings.append(PlanWarning("error", message, i))
            continue
        if step.half is not None and not next(o for o in options if o["name"] == step.strategy).get("split"):
            warnings.append(PlanWarning("error", "{} {} can't be split across the flip.".format(name, step.strategy), i))
            continue
        if not 0 <= step.setup < len(plan.setups):
            warnings.append(PlanWarning("error", "Step is in setup {}, which the plan does not have.".format(step.setup + 1), i))
            continue
        up = plan.setups[step.setup].machine_ref_side_index
        strategy = _strategy(processing, step.strategy)
        plane = _work_plane(processing, strategy, up)
        if plane is None:
            remedy = "Move this step to the other setup." if plan.flipped else "Add a flip and move this step to the new setup."
            message = "{} is on ref side {}, which lies on the clamps with ref side {} up in setup {}: no tool reaches it. {}"
            warnings.append(PlanWarning("error", message.format(name, _side(processing), up, step.setup + 1, remedy), i))
            continue
        planes = getattr(strategy, "work_planes", None)  # strategies not migrated yet declare none
        if planes is not None and plane not in planes:
            warnings.append(PlanWarning("error", _refusal(strategy.__qualname__, processing, up, plane, planes), i))
            continue
        if active_tool(plan, i) is None:
            warnings.append(PlanWarning("error", "{} has no tool: add a tool change before it in the timeline.".format(name), i))
            continue
        if problem:
            continue
        option = next(o for o in options if o["name"] == step.strategy)
        wrong = _wrong_tool(processing, option, active_tool(plan, i), library) if library is not None else None
        if wrong:
            warnings.append(PlanWarning("error", wrong, i))
            continue
        rise = _drill_rise(beam, processing, up)
        if rise is not None:
            remedy = "Move this step to the other setup." if plan.flipped else "Add a flip and move this step to the new setup."
            message = "{} on ref side {} runs {:.0f}° upward into the wood with ref side {} up in setup {}: the drill would point up from below. {}"
            warnings.append(PlanWarning("error", message.format(name, _side(processing), rise, up, step.setup + 1, remedy), i))
            continue
        try:
            _, raised = run_step(beam, plan, i, library)
        except (ValueError, NotImplementedError) as error:
            warnings.append(PlanWarning("error", "{} {} refuses it: {}".format(name, step.strategy, error), i))
            continue
        except Exception:  # noqa: BLE001 - a processing it can't make at all, as a toy one: the export says why
            continue
        for warning in raised:
            accepted = warning.code in step.accepted_warnings
            warnings.append(PlanWarning("warning" if accepted else "error", warning.message, i, code=warning.code, accepted=accepted))
    for index, processing in enumerate(beam.features):
        if index not in by_processing:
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
    other = Setup(clamped_side(first.machine_ref_side_index), consoles=list(first.consoles), clamps=[dict(c) for c in first.clamps])
    if before:
        new.setups.insert(0, other)
        for step in new.steps:
            step.setup += 1
    else:
        new.setups.append(other)
    return new


def unflip(plan: BeamPlan, keep: int = 1) -> BeamPlan:
    """Back to one setup, ``keep``'s: every step moves into it, and a split cut is one step again."""
    if not plan.flipped:
        raise PlanError("The plan has no flip to remove.")
    new = _copy(plan)
    new.setups = [new.setups[keep]]
    _place(new, [i for i in _sequence(new) if not (isinstance(i, Step) and i.half == 2)])
    for step in new.steps:
        step.setup = 0
        step.half = None
    return new


def split_step(plan: BeamPlan, step: int, beam) -> BeamPlan:
    """Split cut ``step`` across the flip: half 1 stays in its setup, half 2 starts the other one.

    Each half is made from its own setup's top, to half the section's depth and `SPLIT_OVERLAP` more
    (at least to the middle), so a cut deeper than the tool reaches goes through. Needs a flipped plan and a strategy that can
    be split (``split`` in `STRATEGIES`). Half 2 is made with half 1's tool: where another is active
    there, a tool change comes before it, and one back after it.
    """
    if not 0 <= step < len(plan.steps):
        raise PlanError("There is no step {}.".format(step))
    current = plan.steps[step]
    name = beam.features[current.processing].PROCESSING_NAME
    if not plan.flipped:
        raise PlanError("Splitting a cut needs a flip: each half is made from one side. Add the flip first.")
    if current.half is not None:
        raise PlanError("This {} is already split.".format(name))
    if not any(o["name"] == current.strategy and o.get("split") for o in STRATEGIES.get(name, [])):
        raise PlanError("{} {} can't be split across the flip.".format(name, current.strategy))
    new = _copy(plan)
    new.steps[step].half = 1
    tool = active_tool(new, step)
    other = Step.from_data(dict(new.steps[step].to_data(), setup=1 - current.setup, half=2, accepted_warnings=[]))
    start_of_other = next((i for i, s in enumerate(new.steps) if s.setup >= other.setup), len(new.steps))
    items = _sequence(new)
    at = _position(items, start_of_other)
    added = [other]
    if _tool_before(items, at) != tool:
        while at > 0 and isinstance(items[at - 1], ToolChange):  # before the changes there: they are the next steps'
            at -= 1
        before = _tool_before(items, at)
        if tool is not None and tool != before:
            added.insert(0, ToolChange(tool, 0))
        if before is not None and before != tool and at < len(items) and isinstance(items[at], Step):
            added.append(ToolChange(before, 0))  # back to the tool the next steps had
    items[at:at] = added
    _place(new, _by_setup(items))
    return new


def unsplit_step(plan: BeamPlan, step: int) -> BeamPlan:
    """Make split cut ``step`` (either half) one step again, where its half 1 is. Of the tool
    changes around half 2, which now follow each other, the last stays."""
    if not 0 <= step < len(plan.steps):
        raise PlanError("There is no step {}.".format(step))
    if plan.steps[step].half is None:
        raise PlanError("This step is not split.")
    processing = plan.steps[step].processing
    new = _copy(plan)
    items = _sequence(new)
    at = next(i for i, item in enumerate(items) if isinstance(item, Step) and item.processing == processing and item.half == 2)
    del items[at]
    while 0 < at < len(items) and isinstance(items[at - 1], ToolChange) and isinstance(items[at], ToolChange):
        del items[at - 1]  # never used: the change after it follows at once
        at -= 1
    _place(new, items)
    for s in new.steps:
        if s.processing == processing:
            s.half = None
    return new


def accept_warning(plan: BeamPlan, step: int, code: str, accepted: bool = True) -> BeamPlan:
    """Accept (or take back) the `MachiningWarning` ``code`` of step ``step``, e.g. a partial cut."""
    if not 0 <= step < len(plan.steps):
        raise PlanError("There is no step {}.".format(step))
    new = _copy(plan)
    codes = [c for c in new.steps[step].accepted_warnings if c != code]
    new.steps[step].accepted_warnings = codes + [code] if accepted else codes
    return new


def move_step(plan: BeamPlan, step: int, to: int, setup: Optional[int] = None, before_tool_change: bool = False) -> BeamPlan:
    """Move step ``step`` to position ``to`` of the steps, and into ``setup`` if given.

    The steps stay grouped by setup: a step dropped among another setup's steps joins that setup
    unless ``setup`` says otherwise. The tool changes stay where they are among the other steps;
    the step lands after the tool changes at ``to``, or before them with ``before_tool_change``.
    """
    if not 0 <= step < len(plan.steps):
        raise PlanError("There is no step {}.".format(step))
    if setup is not None and not 0 <= setup < len(plan.setups):
        raise PlanError("There is no setup {}.".format(setup + 1))
    new = _copy(plan)
    moved = new.steps[step]
    rest = [s for s in new.steps if s is not moved]
    items = [i for i in _sequence(new) if i is not moved]
    to = max(0, min(to, len(rest)))
    if setup is None:
        neighbour = rest[to - 1] if to > 0 else (rest[0] if rest else None)
        if neighbour is not None:
            moved.setup = neighbour.setup
    else:
        moved.setup = setup
    at = _position(items, to)
    if before_tool_change:
        while at > 0 and isinstance(items[at - 1], ToolChange):
            at -= 1
    items.insert(at, moved)
    _place(new, _by_setup(items))
    return new


def set_strategy(plan: BeamPlan, step: int, strategy: str, beam=None) -> BeamPlan:
    """Machine step ``step`` with ``strategy``; checked against `STRATEGIES` when ``beam`` is given.
    Its settings go back to the new strategy's defaults."""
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


def _number(value, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PlanError("{} is a number, not {!r}.".format(what, value))
    return value


def _checked_value(param: Dict[str, Any], value):
    """``value`` for the setting ``param`` declares, or `PlanError` saying why it can't be."""
    label = param.get("label") or param["name"]
    what = label[:1].upper() + label[1:]
    kind = param.get("type", "number")
    if kind == "boolean":
        if not isinstance(value, bool):
            raise PlanError("{} is on or off, not {!r}.".format(what, value))
        return value
    if kind == "choice":
        choices = list(param.get("choices", []))
        if value not in choices:
            raise PlanError("{} is one of {}, not {!r}.".format(what, ", ".join(str(c) for c in choices), value))
        return value
    value = _number(value, what)
    if kind == "integer":
        if value != int(value):
            raise PlanError("{} is a whole number, not {}.".format(what, value))
        value = int(value)
    low, high = param.get("low"), param.get("high")
    unit = " {}".format(param["unit"]) if param.get("unit") else ""
    if low is not None and value < low:
        raise PlanError("{} is at least {:g}{}; {:g} is less.".format(what, low, unit, value))
    if high is not None and value > high:
        raise PlanError("{} is at most {:g}{}; {:g} is more.".format(what, high, unit, value))
    return value


def set_params(plan: BeamPlan, step: int, params: Dict[str, Any], beam) -> BeamPlan:
    """Change step ``step``'s settings: each name in ``params`` to its value, or back to the
    strategy's default for None. Only the settings its strategy declares (``params`` in
    `STRATEGIES`), and only values in their range, are taken; anything else is refused, saying why."""
    if not 0 <= step < len(plan.steps):
        raise PlanError("There is no step {}.".format(step))
    name = beam.features[plan.steps[step].processing].PROCESSING_NAME
    option = strategy_option(name, plan.steps[step].strategy)
    if option is None:
        raise PlanError("Choose a strategy for {} before its settings.".format(name))
    declared = {p["name"]: p for p in option.get("params", [])}
    new = _copy(plan)
    values = new.steps[step].params
    for key, value in params.items():
        if key not in declared:
            known = ", ".join(declared) or "none"
            raise PlanError("{} of {} has no setting '{}' (it has: {}).".format(option["label"], name, key, known))
        if value is None:
            values.pop(key, None)
        else:
            values[key] = _checked_value(declared[key], value)
    return new


def _checked_tool(tool, library) -> int:
    """``tool`` as a HOPS number, checked against the machine's ``library`` when given."""
    if isinstance(tool, bool) or not isinstance(tool, int):
        raise PlanError("A tool is a HOPS tool number, such as 503; not {!r}.".format(tool))
    if library is not None:
        found = next((t for t in library.tool_data if any(e.id == tool for e in t.cutting_edges)), None)
        if found is None:
            raise PlanError("The machine has no tool {}.".format(tool))
        if found.tool_type is None:
            raise PlanError("{} ({}) is not a cutting tool: HOPS can't change to it.".format(found.name, tool))
    return tool


def _tool_change(plan: BeamPlan, index: int) -> None:
    if not 0 <= index < len(plan.tool_changes):
        raise PlanError("There is no tool change {}.".format(index + 1))


def add_tool_change(plan: BeamPlan, at: int, tool: int, library=None) -> BeamPlan:
    """Change to tool ``tool`` (a HOPS number) before step ``at`` (the number of steps: after the
    last); checked against the machine's tool ``library`` when given."""
    if not 0 <= at <= len(plan.steps):
        raise PlanError("There is no step {} to change the tool before.".format(at + 1))
    tool = _checked_tool(tool, library)
    new = _copy(plan)
    items = _sequence(new)
    items.insert(_position(items, at), ToolChange(tool, at))
    _place(new, items)
    return new


def set_tool_change(plan: BeamPlan, index: int, tool: int, library=None) -> BeamPlan:
    """Make tool change ``index`` change to tool ``tool`` instead."""
    _tool_change(plan, index)
    tool = _checked_tool(tool, library)
    new = _copy(plan)
    new.tool_changes[index].tool = tool
    return new


def move_tool_change(plan: BeamPlan, index: int, at: int) -> BeamPlan:
    """Move tool change ``index`` to before step ``at`` (the number of steps: after the last)."""
    _tool_change(plan, index)
    if not 0 <= at <= len(plan.steps):
        raise PlanError("There is no step {} to change the tool before.".format(at + 1))
    new = _copy(plan)
    moved = new.tool_changes[index]
    items = [i for i in _sequence(new) if i is not moved]
    items.insert(_position(items, at), moved)
    _place(new, items)
    return new


def remove_tool_change(plan: BeamPlan, index: int) -> BeamPlan:
    """Take tool change ``index`` away: the steps after it keep the tool before it."""
    _tool_change(plan, index)
    new = _copy(plan)
    del new.tool_changes[index]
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


# ---------------------------------------------------------------------------
# The plan file: every beam's plan for one BTLx, as a Python file of plain data.
# ---------------------------------------------------------------------------

_PLAN_FILE = '''"""Fabrication plan for {source_name}, written by the HOPS editor.

Plain data: the plan of each beam, by name (see `easyhops.plan`). Running this file writes each
beam's .hop and .jlx again, next to it; a beam whose plan has errors is skipped and reported.

    python {file_name}
"""

SOURCE = {source!r}

PLANS = {plans}

if __name__ == "__main__":
    from easyhops.machine.job import export_plan_file

    export_plan_file(__file__)
'''


def plan_file_text(source: str, plans: List[BeamPlan], file_name: str = "plan.py") -> str:
    """The plan file for the BTLx at ``source`` (relative to the plan file, ``/`` separated)."""
    lines = ["{"]
    for plan in plans:
        data = plan.to_data()
        lines += ["    {!r}: {{".format(plan.beam), "        'beam': {!r},".format(data["beam"])]
        for key in ("setups", "steps", "tool_changes"):
            lines.append("        {!r}: [".format(key))
            lines += ["            {!r},".format(item) for item in data[key]]
            lines.append("        ],")
        lines.append("    },")
    lines.append("}")
    return _PLAN_FILE.format(source_name=source.rsplit("/", 1)[-1], file_name=file_name, source=source, plans="\n".join(lines))


def read_plan_file(text: str) -> Tuple[str, Dict[str, BeamPlan]]:
    """``(SOURCE, {beam name: plan})`` from a plan file's text, read as data: nothing in it runs."""
    values = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in ("SOURCE", "PLANS"):
                values[node.targets[0].id] = ast.literal_eval(node.value)
    if set(values) != {"SOURCE", "PLANS"}:
        raise PlanError("Not a plan file: it needs SOURCE and PLANS.")
    return values["SOURCE"], {name: BeamPlan.from_data(data) for name, data in values["PLANS"].items()}
