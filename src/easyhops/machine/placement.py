"""Where consoles and clamps go under a beam, and the checks on a placement.

Positions are workpiece coordinates, as HOPS uses them: X along the beam from its reference end, Y from its
front edge. A console's K value (``K1``..``K6`` in the job) is its workpiece X. The workpiece's reference
corner lies on the machine's zero point ``AV`` (field A, front stop).
"""

from __future__ import annotations

import math
from typing import List
from typing import Optional
from typing import Tuple

from .layout import DEFAULT_CLAMP
from .layout import Machine

#: Closest two consoles may stand, centre to centre (mm): console body and clamp carriers side by side.
MIN_CONSOLE_SPACING = 160.0
#: Distance of the first and last support from the beam's ends (mm).
END_INSET = 150.0
#: Longest unsupported span between two consoles (mm).
MAX_SUPPORT_SPAN = 1000.0
#: How far an unused console stays clear of the beam's end (mm).
PARK_CLEARANCE = 200.0

REFERENCE_ZERO_POINT = "AV"

#: The vacuum cups in stock, of the many types the machine definition knows: the wide one first.
STOCK_CLAMPS = (DEFAULT_CLAMP, "125x75x125_rot")
#: The turns (degrees about the vertical, through the clamp's position) each clamp type may be set
#: at. Only the ``_rot`` cup turns, and for now only by quarter turns.
CLAMP_ROTATIONS = {"125x75x125_rot": (0, 90)}


class ClampError(ValueError):
    """No clamp can hold the beam as asked; the message says why."""
#: How deep below its top a cup's drawing counts as the face the wood sits on (mm): the rest is its base.
CUP_FACE_DEPTH = 5.0


def workpiece_origin(machine: Machine) -> Tuple[float, float]:
    """Machine X, Y of the workpiece's reference corner."""
    zero = machine.zero_points[REFERENCE_ZERO_POINT]
    return zero.x, zero.y


def console_k(machine: Machine, machine_x: float) -> float:
    return machine_x - workpiece_origin(machine)[0]


def console_machine_x(machine: Machine, k: float) -> float:
    return k + workpiece_origin(machine)[0]


def _spread(start: float, end: float, count: int) -> List[float]:
    if count == 1:
        return [(start + end) / 2]
    step = (end - start) / (count - 1)
    return [start + i * step for i in range(count)]


def clamp_rotations(clamp_type: str) -> Tuple[int, ...]:
    """The turns ``clamp_type`` may be set at (`CLAMP_ROTATIONS`); a clamp that does not turn stands as drawn."""
    return CLAMP_ROTATIONS.get(clamp_type, (0,))


def cup_across(machine: Machine, clamp_type: str, rotation: int = 0) -> float:
    """How wide the cup's face is across the beam (mm), with the clamp turned by ``rotation``."""
    _, _, y_min, y_max = cup_box(machine, clamp_type, rotation)
    return y_max - y_min


def clamp_fits(machine: Machine, clamp_type: str, rotation: int, width: float) -> bool:
    """Whether the cup's face, turned by ``rotation``, lies within a face ``width`` (mm) wide: a cup
    wider than the face it holds does not seal."""
    return cup_across(machine, clamp_type, rotation) <= width + 1e-6


def fitting_clamp(machine: Machine, width: float) -> Tuple[str, int]:
    """The stock clamp, and its turn, with the widest cup face that fits on a face ``width`` (mm) wide.

    Raises
    ------
    ClampError
        When no stock cup fits, turned or not.
    """
    stock = [name for name in STOCK_CLAMPS if name in machine.clamp_types] or sorted(machine.clamp_types)
    options = [(name, rotation) for name in stock for rotation in clamp_rotations(name)]
    if not options:
        raise ClampError(f"The machine {machine.name} has no clamps.")
    fitting = [o for o in options if clamp_fits(machine, *o, width)]
    if not fitting:
        name, rotation = min(options, key=lambda o: cup_across(machine, *o))
        turned = f" turned {rotation}°" if rotation else ""
        raise ClampError(
            f"No clamp fits the {width:.0f} mm wide face: the narrowest cup, {name}{turned}, "
            f"is {cup_across(machine, name, rotation):.0f} mm across."
        )
    # the widest face holds best; of two as wide, the one standing as drawn
    return max(fitting, key=lambda o: (cup_across(machine, *o), -o[1]))


def centred_clamp_y(machine: Machine, clamp_type: str, width: float, rotation: int = 0) -> float:
    """The clamp position (workpiece Y) that centres its cup, turned by ``rotation``, on a beam ``width`` (mm) wide."""
    known = clamp_type in machine.clamp_types
    _, _, y_min, y_max = cup_box(machine, clamp_type, rotation) if known else (0.0, 0.0, 0.0, 0.0)
    return round(width / 2 - (y_min + y_max) / 2, 3)


def placed_clamp(machine: Machine, console: int, width: float, clamp_type: Optional[str] = None, rotation: Optional[int] = None) -> dict:
    """A clamp on ``console`` centred on a beam ``width`` (mm) wide: ``clamp_type`` at ``rotation``,
    or what fits (`fitting_clamp`); a type given without a turn takes its widest turn that fits.

    Raises
    ------
    ClampError
        When the clamp does not fit the face, or the type does not turn that way.
    """
    if clamp_type is None:
        clamp_type, rotation = fitting_clamp(machine, width)
    if clamp_type not in machine.clamp_types:
        raise ClampError(f"The machine has no clamp type {clamp_type}.")
    turns = clamp_rotations(clamp_type)
    if rotation is None:
        fitting = [r for r in turns if clamp_fits(machine, clamp_type, r, width)]
        rotation = max(fitting, key=lambda r: cup_across(machine, clamp_type, r)) if fitting else turns[0]
    if rotation not in turns:
        raise ClampError(f"A {clamp_type} clamp does not turn {rotation}°; it stands at {', '.join(f'{r}°' for r in turns)}.")
    if not clamp_fits(machine, clamp_type, rotation, width):
        turned = f" turned {rotation}°" if rotation else ""
        raise ClampError(
            f"A {clamp_type} cup{turned} is {cup_across(machine, clamp_type, rotation):.0f} mm across, "
            f"wider than the {width:.0f} mm face it would hold: it would not seal."
        )
    y = centred_clamp_y(machine, clamp_type, width, rotation)
    return {"console": console, "y": y, "type": clamp_type, "rotation": rotation}


def under_beam(k: float, length: float) -> bool:
    """Whether a console at ``k`` (mm) stands under a beam ``length`` (mm) long."""
    return 0 <= k <= length


def clamps_after_move(machine: Machine, clamps: List[dict], console: int, k: float, length: float, width: float) -> List[dict]:
    """The clamps once console ``console`` stands at ``k``: under the beam it holds one, the one it
    has or else the one that fits (`fitting_clamp`; none when none fits, which `check_supports`
    reports); off the beam it holds none, as Campus does not use it."""
    others = [c for c in clamps if c["console"] != console]
    own = [c for c in clamps if c["console"] == console]
    if not under_beam(k, length):
        return others
    if not own:
        try:
            own = [placed_clamp(machine, console, width)]
        except ClampError:
            own = []
    return sorted(others + own, key=lambda c: c["console"])


def default_supports(machine: Machine, length: float, width: float, clamp_type: Optional[str] = None) -> Tuple[List[float], List[dict]]:
    """A first placement of consoles and clamps under a beam ``length`` x ``width`` (mm).

    Per field, the consoles whose travel reaches under the beam are spread evenly between
    ``END_INSET`` from its ends, no further apart than ``MAX_SUPPORT_SPAN`` (as few as that allows,
    at least two when they fit). The field's other consoles are parked past the beam's end, or at their
    definition positions when the beam does not reach their field. Each console under the beam gets one
    clamp centred on the beam's width (`placed_clamp`), of ``clamp_type`` or else the one that fits the
    width. When none fits, the consoles get no clamps: `check_supports` says why.

    Returns
    -------
    tuple
        The six consoles' K values (workpiece X), and the clamps as ``{"console", "y", "type", "rotation"}``.
    """
    x0, _ = workpiece_origin(machine)
    start, end = x0 + END_INSET, x0 + length - END_INSET
    positions = machine.default_console_positions()
    used = []
    for f in machine.fields:
        consoles = [c for c in machine.consoles if c.field == f.index]
        # where two fields meet, each keeps half the console spacing clear of the border
        border = MIN_CONSOLE_SPACING / 2
        low = max(start, f.travel_min_x + (border if f.index > 0 else 0.0))
        high = min(end, f.travel_max_x - (border if f.index < len(machine.fields) - 1 else 0.0))
        if not consoles or high < low:
            continue  # the beam does not reach this field: its consoles stay where they are defined
        span = high - low
        fits = 1 + int(span // MIN_CONSOLE_SPACING)
        wanted = max(2, math.ceil(span / MAX_SUPPORT_SPAN) + 1)
        count = max(1, min(len(consoles), fits, wanted))
        # consoles that are not needed park past the beam's end, if there is room in the field
        parked = len(consoles) - count
        park_from = max(high + PARK_CLEARANCE, x0 + length + PARK_CLEARANCE)
        if parked and park_from + (parked - 1) * MIN_CONSOLE_SPACING > f.travel_max_x:
            count = min(len(consoles), fits)
            parked = len(consoles) - count
            park_from = f.travel_max_x - (parked - 1) * MIN_CONSOLE_SPACING
        xs = _spread(low, high, count) + [park_from + i * MIN_CONSOLE_SPACING for i in range(parked)]
        for console, x in zip(consoles, xs):
            positions[console.index] = x
        used.extend(c.index for c in consoles[:count])
    try:
        clamps = [placed_clamp(machine, index, width, clamp_type) for index in sorted(used)]
    except ClampError:
        clamps = []
    return [float(round(console_k(machine, x))) for x in positions], clamps


def check_supports(machine: Machine, consoles: List[float], clamps: List[dict], length: float, width: float) -> List[str]:
    """What is wrong with a placement: consoles outside their travel, too close or out of order,
    clamps on unknown consoles or types or turned as they do not turn, clamps not under the beam or
    wider than it, and no clamp at all (with why, when none fits). Each makes the setup unusable."""
    problems, too_wide = [], {}
    if len(consoles) != len(machine.consoles):
        return [f"{len(consoles)} console positions given, the machine has {len(machine.consoles)}."]
    if not clamps:
        try:
            fitting_clamp(machine, width)
            problems.append("No clamp holds the beam.")
        except ClampError as error:
            problems.append(str(error))
    xs = [console_machine_x(machine, k) for k in consoles]
    for console, x in zip(machine.consoles, xs):
        low, high = machine.console_travel(console)
        if not low <= x <= high:
            travel = f"{console_k(machine, low):.0f} to {console_k(machine, high):.0f}"
            problems.append(f"Console K{console.index + 1} at {consoles[console.index]:.0f} is outside its travel ({travel}).")
    for a, b in zip(machine.consoles, machine.consoles[1:]):
        if xs[b.index] - xs[a.index] < MIN_CONSOLE_SPACING - 1e-6:
            problems.append(f"Consoles K{a.index + 1} and K{b.index + 1} are closer than {MIN_CONSOLE_SPACING:.0f} mm or out of order.")
    for clamp in clamps:
        index, kind = clamp["console"], clamp["type"]
        if not 0 <= index < len(consoles):
            problems.append(f"A clamp is on console {index + 1}, which does not exist.")
            continue
        if kind not in machine.clamp_types:
            problems.append(f"Clamp type {kind} on K{index + 1} is not one of the machine's.")
        k = consoles[index]
        if not 0 <= k <= length:
            problems.append(f"The clamp on K{index + 1} is not under the beam.")
        if kind not in machine.clamp_types:
            continue
        rotation = clamp.get("rotation", 0)
        if rotation not in clamp_rotations(kind):
            problems.append(f"The {kind} clamp on K{index + 1} is turned {rotation}°, which it does not turn.")
            continue
        _, _, y_min, y_max = cup_box(machine, kind, rotation)
        cup_width = y_max - y_min
        y = clamp["y"]
        if cup_width and not (y + y_min < width and y + y_max > 0):
            problems.append(f"The clamp on K{index + 1} is beside the beam, not under it.")
        elif cup_width and cup_width > width + 1e-6:
            too_wide.setdefault((kind, rotation, cup_width), []).append(f"K{index + 1}")
    for (kind, rotation, cup_width), labels in too_wide.items():
        turned = f" turned {rotation}°" if rotation else ""
        problems.append(
            f"The {kind} cups{turned} on {', '.join(labels)} are wider ({cup_width:.0f} mm) than the beam "
            f"({width:.0f} mm): they will not seal."
        )
    return problems


def _footprint(machine: Machine, component: str, face_only: bool) -> Tuple[float, float, float, float]:
    from .meshes import component_mesh

    if not component:
        return 0.0, 0.0, 0.0, 0.0
    mesh = component_mesh(machine.component_path(component))
    points = [mesh.vertex_coordinates(vertex) for vertex in mesh.vertices()]
    top = max(z for _, _, z in points)
    kept = [(x, y) for x, y, z in points if not face_only or z >= top - CUP_FACE_DEPTH]
    xs, ys = [x for x, _ in kept], [y for _, y in kept]
    return min(xs), max(xs), min(ys), max(ys)


def turned_box(box: Tuple[float, float, float, float], rotation: int) -> Tuple[float, float, float, float]:
    """A footprint (x min, x max, y min, y max) turned by ``rotation`` (a multiple of 90°,
    counter-clockwise seen from above) about the origin."""
    x_min, x_max, y_min, y_max = box
    for _ in range((rotation // 90) % 4):
        x_min, x_max, y_min, y_max = -y_max, -y_min, x_min, x_max
    return x_min, x_max, y_min, y_max


def cup_box(machine: Machine, clamp_type: str, rotation: int = 0) -> Tuple[float, float, float, float]:
    """The footprint of the cup's face (x min, x max, y min, y max, mm) around its clamp's position,
    the cup turned by ``rotation`` about it; all zero when the clamp type has no cup drawing. The face
    is the part of the drawing within `CUP_FACE_DEPTH` of its top: a swivelling cup's base is wider."""
    kind = machine.clamp_types[clamp_type]
    box = _footprint(machine, kind.cup, face_only=True)
    return turned_box((box[0], box[1], box[2] + kind.cup_offset_y, box[3] + kind.cup_offset_y), rotation)


def carrier_box(machine: Machine, clamp_type: str) -> Tuple[float, float, float, float]:
    """The footprint of the clamp's carrier (x min, x max, y min, y max, mm) around its position."""
    return _footprint(machine, machine.clamp_types[clamp_type].carrier, face_only=False)


def console_variables(consoles: List[float]) -> dict:
    """The job's console variables, ``{"K1": ..., ..., "K6": ...}``, in whole mm as HOPS VARS hold them."""
    return {f"K{i + 1}": int(round(k)) for i, k in enumerate(consoles)}


def flip_message(consoles: List[float]) -> str:
    """The flip stop's text for the operator: turn the beam over and where the consoles go now."""
    positions = " ".join(f"{name}={value}" for name, value in console_variables(consoles).items())
    return f"flip beam 180deg, consoles {positions}"
