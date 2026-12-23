"""Where the tool goes in a program's machinings: a reading of what easyhops writes, as tool poses
in the part's frame, to see a strategy's toolpath before HOPS runs it.

The part's frame is HOPS's: x along the beam from its reference end, y from its front edge, z
from its bottom; ``(length, width, depth)`` are its ``DX``, ``DY``, ``DZ``. A pose is the tool's
reference point and its axis, from that point towards the spindle. The reference point is the
tip's centre for a router or a drill, and the blade's centre for a saw (its lowest point on the
cut's depth).

Read so far:

- work planes ``EBENE0`` to ``EBENE4`` and ``EBENEF``;
- milling (`MillingOperation`): its start point, ``G01``, ``G02M``, ``G03M`` and angled lines,
  with the radius compensation as an offset of the tool's centre;
- horizontal drilling (``HorzB``), free sawing (``_saege_frei_V7``), circular pockets
  (``_Kreistasche_V5``);
- an operation given as ready HOPS lines (another package's, such as CAM's), line by line:
  5-axis moves (``VSP``, ``VG01``, ``VEP``), ``EBENE0()`` to ``EBENE4()`` and ``HorzB``.

The pocket macros (`OpenPocketOperation`, `ContourPocketOperation`) are named as computed by
HOPS: HOPS works out their path when it runs. Everything else is listed in `Toolpath.skipped`
with why, not drawn wrong.

**Not yet checked against HOPS.** Written from the HOPS 8 help (``System/Help/EN``). These
readings in particular need checking:

1. The fixed planes' frames: x along the face as seen from outside, y up, z out of the face,
   origin at the face's bottom-left corner seen from outside.
2. Easy snap corners: a ``RIGHT`` corner measures x back from the far end, a ``REAR`` corner y
   back from the far edge, a ``CENTER`` from the middle. On a free plane, the edges are those of
   the part's box as the plane sees it.
3. ``EBENEF`` Z references 0 and 2 both count from the top edge.
4. A ``HorzB``'s Z goes down into the part from its reference edge. Its direction is
   ``(cos b1 cos b2, sin b1 cos b2, sin b2)``.
5. A saw's tilt leans the blade's top to the left of the cut direction for negative values.
   Its ``BL`` puts the blade beside the line, right of the cut direction for 2 and left for 1
   (BetterSim agrees for an upright cut).
6. Depth steps (``milling_steps``, ``depth_per_level``), lead-ins and lead-outs are not drawn:
   one pass at the final depth.
7. ``VSP`` and ``VG01`` hold the tool's tip in the part's frame whatever the work plane, and its
   axis is ``Rz(A) Rx(B) Z``. A ``VG01`` at a tool feed (``_V``, ``_VE``, ``_VA``) cuts; one at a
   number of mm/min moves clear.
"""

from __future__ import annotations

import ast
import math
import operator
from dataclasses import dataclass
from dataclasses import field
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

Vec = Tuple[float, float, float]

#: How far from the surface the tool is drawn coming in and going out (mm). HOPS's own clearance is
#: the machine's, not the program's.
CLEARANCE = 20.0
#: Segments an arc or a circle is drawn with, per full turn.
ARC_SEGMENTS = 72


@dataclass(frozen=True)
class ToolPose:
    """The tool at one point of its path: its reference point, its axis (unit, from that point
    towards the spindle), and whether it is cutting on the way there (False: moving clear)."""

    point: Vec
    axis: Vec
    cutting: bool = True


@dataclass
class ToolPass:
    """What one machining's tool does: its HOPS number, its kind (``"mill"``, ``"drill"``,
    ``"saw"``) and its poses, in order."""

    tool: Optional[int]
    kind: str
    poses: List[ToolPose] = field(default_factory=list)


@dataclass
class Toolpath:
    """The passes that could be read, and what could not with why."""

    passes: List[ToolPass] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)


class Unreadable(ValueError):
    """A machining this reading does not cover; the message says what."""


# ---- vectors ------------------------------------------------------------------------------


def _add(a: Vec, b: Vec) -> Vec:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a: Vec, s: float) -> Vec:
    return (a[0] * s, a[1] * s, a[2] * s)


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a: Vec) -> Vec:
    n = math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2)
    return _scale(a, 1 / n) if n > 1e-12 else a


# ---- values -------------------------------------------------------------------------------

_FUNCTIONS = {
    "SIN": lambda d: math.sin(math.radians(d)),
    "COS": lambda d: math.cos(math.radians(d)),
    "TAN": lambda d: math.tan(math.radians(d)),
    "ABS": abs,
    "SQRT": math.sqrt,
    "ATAN": lambda v: math.degrees(math.atan(v)),
}
_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def value(item, variables: Dict[str, float]) -> float:
    """A HOPS value as a number: a number itself, an enum's value, or a formula of `variables`
    (``_RX``, ``_WZR`` ...) and HOPS's functions (degrees).

    Raises
    ------
    Unreadable
        For a variable it is not given, or a formula it does not read.
    """
    if isinstance(item, (int, float)):
        return float(item)
    raw = getattr(item, "value", item)
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    try:
        return float(text)
    except ValueError:
        pass
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as error:
        raise Unreadable(f"the formula {text!r} does not read") from error

    def evaluate(node):
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise Unreadable(f"{node.id} is not known before HOPS runs")
            return float(variables[node.id])
        if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
            return _OPERATORS[type(node.op)](evaluate(node.left), evaluate(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPERATORS:
            return _OPERATORS[type(node.op)](evaluate(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id.upper() in _FUNCTIONS:
            return _FUNCTIONS[node.func.id.upper()](*[evaluate(a) for a in node.args])
        raise Unreadable(f"the formula {text!r} does not read")

    return evaluate(tree)


# ---- work planes ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlaneFrame:
    """A work plane in the part's frame, with the part's extent as the plane sees it: its box's
    corners' x and y range, and its z range below (or at) the plane."""

    origin: Vec
    x: Vec
    y: Vec
    z: Vec
    x_range: Tuple[float, float]
    y_range: Tuple[float, float]
    z_range: Tuple[float, float]
    free: bool = False

    def point(self, x: float, y: float, z: float) -> Vec:
        return _add(self.origin, _add(_scale(self.x, x), _add(_scale(self.y, y), _scale(self.z, z))))

    def direction(self, x: float, y: float, z: float) -> Vec:
        return _unit(_add(_scale(self.x, x), _add(_scale(self.y, y), _scale(self.z, z))))


def _frame(origin: Vec, x: Vec, y: Vec, z: Vec, dimensions, free=False) -> PlaneFrame:
    length, width, depth = dimensions
    corners = [(a, b, c) for a in (0, length) for b in (0, width) for c in (0, depth)]
    local = [tuple(sum((p[i] - origin[i]) * axis[i] for i in range(3)) for axis in (x, y, z)) for p in corners]
    ranges = [(min(c[i] for c in local), max(c[i] for c in local)) for i in range(3)]
    return PlaneFrame(origin, x, y, z, ranges[0], ranges[1], ranges[2], free)


def plane_frame(plane, dimensions, variables: Optional[Dict[str, float]] = None) -> PlaneFrame:
    """The frame of work plane ``plane`` (a `WorkPlane` or a `FreePlane`; None for the top) on a
    part of ``dimensions`` (length, width, depth)."""
    from .work_planes import FreePlane
    from .work_planes import WorkPlane

    length, width, depth = dimensions
    if plane is None or plane == WorkPlane.TOP:
        return _frame((0, 0, depth), (1, 0, 0), (0, 1, 0), (0, 0, 1), dimensions)
    if plane == WorkPlane.FRONT:
        return _frame((0, 0, 0), (1, 0, 0), (0, 0, 1), (0, -1, 0), dimensions)
    if plane == WorkPlane.BACK:
        return _frame((length, width, 0), (-1, 0, 0), (0, 0, 1), (0, 1, 0), dimensions)
    if plane == WorkPlane.START:
        return _frame((0, width, 0), (0, -1, 0), (0, 0, 1), (-1, 0, 0), dimensions)
    if plane == WorkPlane.END:
        return _frame((length, 0, 0), (0, 1, 0), (0, 0, 1), (1, 0, 0), dimensions)
    if isinstance(plane, FreePlane):
        variables = variables or {}
        top = plane_frame(None, dimensions)
        x, y = snap_xy(top, value(plane.x, variables), value(plane.y, variables), plane.easy_snap_xy)
        z = value(plane.z, variables) + (0.0 if int(plane.easy_snap_z) in (0, 2) else -depth)
        r, t = math.radians(value(plane.rotation_angle, variables)), math.radians(value(plane.tilt_angle, variables))
        axis_x = (math.cos(r), math.sin(r), 0.0)
        axis_z = (math.sin(r) * math.sin(t), -math.cos(r) * math.sin(t), math.cos(t))
        origin = _add(top.point(x, y, z), _scale(axis_z, value(plane.offset_z or 0.0, variables)))
        return _frame(origin, axis_x, _cross(axis_z, axis_x), axis_z, dimensions, free=True)
    raise Unreadable(f"work plane {plane} is not read yet")


def snap_xy(frame: PlaneFrame, x: float, y: float, snap, current: Tuple[float, float] = (0.0, 0.0)) -> Tuple[float, float]:
    """``x``, ``y`` measured from easy snap corner ``snap`` (an `EasySnapXY` value) of the part as
    ``frame`` sees it, as the plane's own coordinates. A free plane measures from its origin when
    the snap is off or the front-left corner."""
    snap = int(snap or 0)
    (x0, x1), (y0, y1) = frame.x_range, frame.y_range
    if snap == 10:  # relative to where the tool is
        return current[0] + x, current[1] + y
    if snap in (0, 1) and frame.free:
        return x, y
    if snap == 0:
        return x, y
    column = {1: "l", 2: "c", 3: "r", 4: "r", 5: "r", 6: "c", 7: "l", 8: "l", 9: "c"}[snap]
    row = {1: "f", 2: "f", 3: "f", 4: "c", 5: "b", 6: "b", 7: "b", 8: "c", 9: "c"}[snap]
    u = {"l": x0 + x, "c": (x0 + x1) / 2 + x, "r": x1 - x}[column]
    v = {"f": y0 + y, "c": (y0 + y1) / 2 + y, "b": y1 - y}[row]
    return u, v


def _move_z(frame: PlaneFrame, z: float, snap, current: float) -> float:
    """A move's z: from the top edge (0), the bottom edge (1) or where the tool is (2)."""
    snap = int(snap if snap is not None else 2)
    if snap == 2:
        return current + z
    top = 0.0 if frame.free else frame.z_range[1]
    return top + z if snap == 0 else frame.z_range[0] + z


def _macro_z(frame: PlaneFrame, z: float, snap, down: bool) -> float:
    """A macro's reference height: from the bottom side (0), the centre (1) or the top side (2);
    ``down`` reads it into the part from there."""
    snap = int(snap if snap is not None else 2)
    bottom, top = frame.z_range[0], 0.0 if frame.free else frame.z_range[1]
    base = {0: bottom, 1: (bottom + top) / 2, 2: top}.get(snap, top)
    return base - z if down and snap != 0 else base + z


# ---- operations ---------------------------------------------------------------------------


def _offset(points: List[Tuple[float, float, float]], side: float) -> List[Tuple[float, float, float]]:
    """The plane points of a path moved ``side`` to its right (negative: left), segment by segment."""
    if not side or len(points) < 2:
        return points
    result = []
    for a, b in zip(points, points[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dy)
        if n < 1e-9:
            continue
        ox, oy = dy / n * side, -dx / n * side
        result += [(a[0] + ox, a[1] + oy, a[2]), (b[0] + ox, b[1] + oy, b[2])]
    return result or points


def _arc(start, end, centre, clockwise: bool) -> List[Tuple[float, float, float]]:
    a0 = math.atan2(start[1] - centre[1], start[0] - centre[0])
    a1 = math.atan2(end[1] - centre[1], end[0] - centre[0])
    sweep = a1 - a0
    if clockwise and sweep >= 0:
        sweep -= 2 * math.pi
    elif not clockwise and sweep <= 0:
        sweep += 2 * math.pi
    radius = math.hypot(start[0] - centre[0], start[1] - centre[1])
    count = max(2, int(abs(sweep) / (2 * math.pi) * ARC_SEGMENTS))
    points = []
    for i in range(1, count + 1):
        f = i / count
        angle = a0 + sweep * f
        points.append((centre[0] + radius * math.cos(angle), centre[1] + radius * math.sin(angle), start[2] + (end[2] - start[2]) * f))
    return points


def _milling(operation, frame: PlaneFrame, variables, radius: float) -> List[ToolPose]:
    from .machining_commands import G01
    from .machining_commands import G02M
    from .machining_commands import G03M
    from .machining_commands import AngledLine

    sp = operation.start_point
    x, y = snap_xy(frame, value(sp.x, variables), value(sp.y, variables), sp.easy_snap_xy)
    z = _move_z(frame, value(sp.z, variables), sp.easy_snap_z if sp.easy_snap_z is not None else 0, 0.0)
    path = [(x, y, z)]
    for move in operation.moves:
        cx, cy, cz = path[-1]
        if isinstance(move, AngledLine):
            length, angle = value(move.length, variables), math.radians(value(move.angle, variables))
            nz = _move_z(frame, value(move.z, variables), move.easy_snap_z, cz)
            path.append((cx + length * math.cos(angle), cy + length * math.sin(angle), nz))
        elif isinstance(move, (G01, G02M, G03M)):
            nx, ny = snap_xy(frame, value(move.x, variables), value(move.y, variables), move.easy_snap_xy, (cx, cy))
            nz = _move_z(frame, value(move.z, variables), move.easy_snap_z, cz)
            if isinstance(move, G01):
                path.append((nx, ny, nz))
            else:
                if int(getattr(move, "easy_snap_center", 0) or 0):
                    raise Unreadable(f"{type(move).__name__} with a snapped centre is not read yet")
                centre = (value(move.mx, variables), value(move.my, variables))
                path += _arc(path[-1], (nx, ny, nz), centre, clockwise=isinstance(move, G02M))
        else:
            raise Unreadable(f"{type(move).__name__} moves are not read yet")
    compensation = int(getattr(sp, "radius_compensation", 0) or 0)
    path = _offset(path, {1: -radius, 2: radius}.get(compensation, 0.0))
    up = frame.z
    points = [frame.point(*p) for p in path]
    above = lambda p: _add(p, _scale(up, CLEARANCE))  # noqa: E731
    return [ToolPose(above(points[0]), up, False)] + [ToolPose(p, up, True) for p in points] + [ToolPose(above(points[-1]), up, False)]


def _drilling(operation, frame: PlaneFrame, variables) -> List[ToolPose]:
    x, y = snap_xy(frame, value(operation.x, variables), value(operation.y, variables), operation.easy_snap_xy)
    z = _macro_z(frame, value(operation.z, variables), operation.easy_snap_z, down=True)
    b1, b2 = math.radians(value(operation.rotation, variables)), math.radians(value(operation.tilt, variables))
    direction = frame.direction(math.cos(b1) * math.cos(b2), math.sin(b1) * math.cos(b2), math.sin(b2))
    entry = frame.point(x, y, z)
    axis = _scale(direction, -1)
    bottom = _add(entry, _scale(direction, abs(value(operation.depth, variables))))
    clear = _add(entry, _scale(direction, -CLEARANCE))
    return [ToolPose(clear, axis, False), ToolPose(entry, axis, True), ToolPose(bottom, axis, True), ToolPose(clear, axis, False)]


def _sawing(operation, frame: PlaneFrame, variables, radius: float, width: float) -> List[ToolPose]:
    sx, sy = snap_xy(frame, value(operation.sx, variables), value(operation.sy, variables), operation.easy_snap_xy_start)
    ex, ey = snap_xy(frame, value(operation.ex, variables), value(operation.ey, variables), operation.easy_snap_xy_end)
    reference = _macro_z(frame, value(operation.sz, variables), operation.easy_snap_z, down=False)
    z = reference + value(operation.ez, variables)
    start, end = frame.point(sx, sy, z), frame.point(ex, ey, z)
    along = _unit(tuple(e - s for s, e in zip(start, end)))
    right = _cross(along, frame.z)
    tilt = math.radians(value(operation.tilt_angle, variables))
    blade_up = _unit(_add(_scale(frame.z, math.cos(tilt)), _scale(right, -math.sin(tilt))))
    # the spindle stands across the blade: the blade's plane holds the cut's direction and its up
    axis = _unit(_cross(along, blade_up))
    lift = _scale(blade_up, CLEARANCE + reference - z)
    # BL puts the blade beside the line, its face on it: its middle half its width to that side
    side = {1: -width / 2, 2: width / 2}.get(int(operation.radius_compensation or 0), 0.0)
    centre = _add(_scale(blade_up, radius), _scale(axis, side))
    start, end = _add(start, centre), _add(end, centre)
    return [
        ToolPose(_add(start, lift), axis, False),
        ToolPose(start, axis, True),
        ToolPose(end, axis, True),
        ToolPose(_add(end, lift), axis, False),
    ]


def _circle_pocket(operation, frame: PlaneFrame, variables, radius: float) -> List[ToolPose]:
    mx, my = snap_xy(frame, value(operation.mx, variables), value(operation.my, variables), operation.easy_snap_xy)
    top = _move_z(frame, 0.0, operation.easy_snap_z if operation.easy_snap_z is not None else 0, 0.0)
    depth = value(operation.depth, variables)
    step = abs(value(operation.step_depth, variables)) or abs(depth)
    ring = max(value(operation.radius, variables) - radius, 0.0)
    turns = max(1, math.ceil(abs(depth) / step))
    up = frame.z
    path = []
    for i in range(turns * ARC_SEGMENTS + 1):  # a helix down to the depth, then one more turn there
        f = i / ARC_SEGMENTS
        angle = 2 * math.pi * f
        z = top + depth * min(f / turns, 1.0)
        path.append(frame.point(mx + ring * math.cos(angle), my + ring * math.sin(angle), z))
    path += [
        frame.point(mx + ring * math.cos(2 * math.pi * i / ARC_SEGMENTS), my + ring * math.sin(2 * math.pi * i / ARC_SEGMENTS), top + depth) for i in range(1, ARC_SEGMENTS + 1)
    ]
    above = lambda p: _add(p, _scale(up, CLEARANCE))  # noqa: E731
    return [ToolPose(above(path[0]), up, False)] + [ToolPose(p, up, True) for p in path] + [ToolPose(above(path[-1]), up, False)]


#: The tool feeds of the machine's tool table: a 5-axis move at one of them cuts.
TOOL_FEEDS = ("_V", "_VE", "_VA")


def _five_axis_pose(args: List[str], variables, cutting: bool) -> ToolPose:
    x, y, z, a, b = (value(t, variables) for t in args[:5])
    a, b = math.radians(a), math.radians(b)
    return ToolPose((x, y, z), (math.sin(a) * math.sin(b), -math.cos(a) * math.sin(b), math.cos(b)), cutting)


def _lines(operation, frame: PlaneFrame, dimensions, variables) -> List[Tuple[str, List[ToolPose]]]:
    """The passes in an operation given as HOPS lines (``str(operation)``), as ``(kind, poses)``.

    Raises
    ------
    Unreadable
        For a line it does not read: then none of the operation is drawn.
    """
    from .hop_core import split_hop_args
    from .machining_commands import DrillingOperation
    from .work_planes import WorkPlane

    passes: List[Tuple[str, List[ToolPose]]] = []
    moves: Optional[List[ToolPose]] = None  # the 5-axis pass being read, between VSP and VEP
    for raw in str(operation).splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        name, _, rest = line.partition("(")
        rest = rest.rstrip(" ;")
        name, args = name.strip(), split_hop_args(rest[:-1] if rest.endswith(")") else rest)
        if moves is None and line.replace(" ", "") in {p.value for p in WorkPlane if p != WorkPlane.UNKNOWN}:
            frame = plane_frame(WorkPlane(line.replace(" ", "")), dimensions, variables)
        elif moves is None and name == "HorzB" and len(args) == 12:
            passes.append(("drill", _drilling(DrillingOperation.from_hop_line(line), frame, variables)))
        elif moves is None and name == "VSP" and len(args) >= 5:
            moves = [_five_axis_pose(args, variables, False)]
        elif moves is not None and name == "VG01" and len(args) == 6:
            moves.append(_five_axis_pose(args, variables, args[5].strip() in TOOL_FEEDS))
        elif moves is not None and name == "VEP":
            passes.append(("mill", moves))
            moves = None
        else:
            raise Unreadable(f"the line {line!r} is not read yet")
    if moves is not None:
        raise Unreadable("the 5-axis moves have no VEP")
    return passes


#: Macros whose path HOPS works out when it runs, by their plain names.
COMPUTED_BY_HOPS = {"OpenPocketOperation": "the open pocket macro", "ContourPocketOperation": "the contour pocket macro"}


def toolpath(
    machinings,
    dimensions,
    tool_radius: Callable[[int], float] = lambda number: 0.0,
    tool_width: Callable[[int], float] = lambda number: 0.0,
) -> Toolpath:
    """The tool's path through ``machinings`` (`HOPSMachining` s) on a part of ``dimensions``
    (length, width, depth), as far as this reading goes (see the module's list).

    ``tool_radius(number)`` gives a tool's radius (mm), for the radius compensation and ``_WZR``;
    ``tool_width(number)`` a saw blade's width (mm), for the side of the line it cuts on.
    """
    from .base_commands import OperationCommand
    from .machining_commands import DrillingOperation
    from .machining_commands import DrillingPocketOperation
    from .machining_commands import MillingOperation
    from .machining_commands import SawingFreeOperation

    length, width, depth = dimensions
    result = Toolpath()
    for index, machining in enumerate(machinings):
        tool = getattr(getattr(machining, "tool", None), "position", None)
        radius = tool_radius(tool) if tool is not None else 0.0
        width = tool_width(tool) if tool is not None else 0.0
        variables = {"_RX": length, "_RY": width, "_RZ": depth, "_WZR": radius, "_WZD": 2 * radius}
        try:
            frame = plane_frame(getattr(machining, "work_plane", None), dimensions, variables)
        except Unreadable as error:
            result.skipped.append(f"Machining {index + 1}: {error}.")
            continue
        operations = machining.operations if isinstance(machining.operations, list) else [machining.operations]
        for operation in operations:
            name = type(operation).__name__
            try:
                if isinstance(operation, MillingOperation):
                    passes = [("mill", _milling(operation, frame, variables, radius))]
                elif isinstance(operation, DrillingOperation):
                    passes = [("drill", _drilling(operation, frame, variables))]
                elif isinstance(operation, SawingFreeOperation):
                    passes = [("saw", _sawing(operation, frame, variables, radius, width))]
                elif isinstance(operation, DrillingPocketOperation):
                    passes = [("mill", _circle_pocket(operation, frame, variables, radius))]
                elif name in COMPUTED_BY_HOPS:
                    raise Unreadable(f"HOPS computes the path of {COMPUTED_BY_HOPS[name]} when it runs; it is not drawn")
                elif isinstance(operation, OperationCommand):
                    raise Unreadable(f"{name} is not read yet")
                else:  # ready HOPS lines
                    passes = _lines(operation, frame, dimensions, variables)
            except Unreadable as error:
                result.skipped.append(f"Machining {index + 1}: {error}.")
                continue
            result.passes += [ToolPass(tool, kind, poses) for kind, poses in passes]
    return result
