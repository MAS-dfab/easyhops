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


def default_clamp(machine: Machine, width: float) -> str:
    """The widest stock cup whose face fits on a beam ``width`` (mm) wide; the narrowest when none fits."""
    stock = [name for name in STOCK_CLAMPS if name in machine.clamp_types] or sorted(machine.clamp_types)
    if not stock:
        return DEFAULT_CLAMP
    across = {name: cup_box(machine, name)[3] - cup_box(machine, name)[2] for name in stock}
    fitting = [name for name in stock if across[name] <= width + 1e-6]
    return max(fitting, key=across.get) if fitting else min(stock, key=across.get)


def centred_clamp_y(machine: Machine, clamp_type: str, width: float) -> float:
    """The clamp position (workpiece Y) that centres its cup on a beam ``width`` (mm) wide."""
    _, _, y_min, y_max = cup_box(machine, clamp_type) if clamp_type in machine.clamp_types else (0.0, 0.0, 0.0, 0.0)
    return round(width / 2 - (y_min + y_max) / 2, 3)


def default_supports(machine: Machine, length: float, width: float, clamp_type: Optional[str] = None) -> Tuple[List[float], List[dict]]:
    """A first placement of consoles and clamps under a beam ``length`` x ``width`` (mm).

    Per field, the consoles whose travel reaches under the beam are spread evenly between
    ``END_INSET`` from its ends, no further apart than ``MAX_SUPPORT_SPAN`` (as few as that allows,
    at least two when they fit). The field's other consoles are parked past the beam's end, or at their
    definition positions when the beam does not reach their field. Each console under the beam gets one
    clamp centred on the beam's width, of ``clamp_type`` or else the `default_clamp` for the width.

    Returns
    -------
    tuple
        The six consoles' K values (workpiece X), and the clamps as ``{"console", "y", "type"}``.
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
    clamp_type = clamp_type or default_clamp(machine, width)
    y = centred_clamp_y(machine, clamp_type, width)
    clamps = [{"console": index, "y": y, "type": clamp_type} for index in sorted(used)]
    return [float(round(console_k(machine, x))) for x in positions], clamps


def check_supports(machine: Machine, consoles: List[float], clamps: List[dict], length: float, width: float) -> List[str]:
    """What is wrong with a placement: consoles outside their travel, too close or out of order,
    clamps on unknown consoles or types, clamps not under the beam or wider than it."""
    problems, too_wide = [], {}
    if len(consoles) != len(machine.consoles):
        return [f"{len(consoles)} console positions given, the machine has {len(machine.consoles)}."]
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
        _, _, y_min, y_max = cup_box(machine, kind)
        cup_width = y_max - y_min
        y = clamp["y"]
        if cup_width and not (y + y_min < width and y + y_max > 0):
            problems.append(f"The clamp on K{index + 1} is beside the beam, not under it.")
        elif cup_width and cup_width > width + 1e-6:
            too_wide.setdefault((kind, cup_width), []).append(f"K{index + 1}")
    for (kind, cup_width), labels in too_wide.items():
        problems.append(f"The {kind} cups on {', '.join(labels)} are wider ({cup_width:.0f} mm) than the beam ({width:.0f} mm): they will not seal.")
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


def cup_box(machine: Machine, clamp_type: str) -> Tuple[float, float, float, float]:
    """The footprint of the cup's face (x min, x max, y min, y max, mm) around its clamp's position;
    all zero when the clamp type has no cup drawing. The face is the part of the drawing within
    `CUP_FACE_DEPTH` of its top: a swivelling cup's base is wider. Clamps stand as drawn, unturned,
    as Campus places them (``Rot`` 0 in its layouts)."""
    kind = machine.clamp_types[clamp_type]
    box = _footprint(machine, kind.cup, face_only=True)
    return box[0], box[1], box[2] + kind.cup_offset_y, box[3] + kind.cup_offset_y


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
