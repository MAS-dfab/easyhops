"""LapStrategies.milling against compas_timber's Lap: the passes mill the lap's floor from wall to wall.

The toolpath is put in the part's frame as HOPS reads it (x along the part, y from the front edge, z up from
the bottom edge), with the lap's planes from compas_timber's ``_planes_from_params_and_beam``.

The golden HOPS files in ``tests/golden/lap_milling`` hold two laps on RS1, milled with the lap on each plane
it machines on. After a change, rewrite them with ``python tests/test_lap_milling.py``, simulate them in
HOPS 8's BetterSim and export the part next to them as ``.stl``.
"""

import math
import struct
from pathlib import Path

import pytest

from compas.geometry import Frame
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import Vector
from compas.geometry import distance_point_plane_signed
from compas.geometry import intersection_plane_plane_plane
from compas_timber.elements import Beam
from compas_timber.fabrication import Lap
from compas_timber.fabrication import MachiningLimits

from easyhops.hop_core import EasySnapXY
from easyhops.hop_core import EasySnapZ
from easyhops.hop_core import HopsSystemVars
from easyhops.hop_job import HOPSJob
from easyhops.strategies import LapStrategies
from easyhops.machining_commands import G01
from easyhops.machining_commands import StartPoint
from easyhops.strategies._work_planes import WorkPlaneError
from easyhops.tool_library import CastorD61
from easyhops.work_planes import FreePlane

RADIUS = CastorD61().diameter / 2
UP = {"TOP": 0, "FRONT": 3, "BACK": 1}  # the side up that puts a lap on RS1 on that plane


def _beam(up):
    beam = Beam(Frame.worldXY(), length=1000, width=100, height=200)
    beam.attributes["ref_side_index"] = up
    HopsSystemVars.reset_all()
    HOPSJob.from_element(beam)  # seeds the part's dimensions for this side up
    return beam


def _lap(beam, **params):
    limits = MachiningLimits(face_limited_front=False, face_limited_back=False, face_limited_top=False)
    params = {"start_x": 300.0, "length": 100.0, "depth": 25.0, **params}
    return Lap(machining_limits=limits, ref_side_index=0, width=beam.get_dimensions_relative_to_side(0)[0], **params)


def _part_frame(beam, up):
    """The part's frame for ``up`` facing up: origin at the front edge of the bottom, y from the front."""
    side = beam.ref_sides[up]
    width, depth = beam.get_dimensions_relative_to_side(up)
    return Frame(side.point - side.normal * depth, side.xaxis, side.yaxis), width, depth


def _in_part(frame, plane):
    point = Vector.from_start_end(frame.point, plane.point)
    axes = (frame.xaxis, frame.yaxis, frame.zaxis)
    return Plane(Point(*(point.dot(a) for a in axes)), Vector(*(plane.normal.dot(a) for a in axes)))


def _ebenef(plane, width, depth):
    """The free plane's origin and axes in the part's frame, its snaps resolved."""
    y = width - plane.y if plane.easy_snap_xy == EasySnapXY.REAR_LEFT else plane.y
    z = depth + plane.z if plane.easy_snap_z == EasySnapZ.TOP_SIDE else plane.z
    tilt, rotation = math.radians(plane.tilt_angle), math.radians(plane.rotation_angle)
    x = Vector(math.cos(rotation), math.sin(rotation), 0.0)
    normal = Vector(math.sin(rotation) * math.sin(tilt), -math.cos(rotation) * math.sin(tilt), math.cos(tilt))
    return Point(plane.x, y, z), x, normal.cross(x), normal


def _toolpath(plane, moves, width, depth):
    """Each pass's start, end and the side its tool runs on, in the part's frame, from its EBENEF and (SP, G01)s."""
    origin, x, y, normal = _ebenef(plane, width, depth)
    passes = []
    for sp, g01 in moves:
        start = origin + x * sp.x + y * sp.y + normal * sp.z
        end = start + x * g01.x + y * g01.y + normal * g01.z
        passes.append((start, end, (end - start).cross(normal).unitized()))  # radius compensation RIGHT
    return passes


def _lap_planes(lap, beam, up):
    """The lap's planes (start, end, top, bottom, front, back) in the part's frame."""
    frame = _part_frame(beam, up)[0]
    return [_in_part(frame, p) for p in lap._planes_from_params_and_beam(beam)]


def _passes(lap, plane_name):
    """The lap's planes and its passes, milled with the lap on ``plane_name``."""
    up = UP[plane_name]
    beam = _beam(up)
    (machining,) = LapStrategies.milling(lap, machine_ref_side_index=up)
    moves = [(operation.start_point, operation.moves[0]) for operation in machining.operations]
    return _lap_planes(lap, beam, up), _toolpath(machining.work_plane, moves, *_part_frame(beam, up)[1:])


def _assert_mills_the_lap(planes, passes, length):
    """Every pass runs on the floor and reaches its corners; the first tool touches the start wall, the last the end wall."""
    start_wall, end_wall, _, floor, front, back = planes
    assert len(passes) == math.ceil(round(length / (2 * RADIUS), 6))
    corners = [Point(*intersection_plane_plane_plane(wall, floor, face)) for wall in (start_wall, end_wall) for face in (front, back)]
    for start, end, _ in passes:
        assert abs(distance_point_plane_signed(start, floor)) < 2e-3
        assert abs(distance_point_plane_signed(end, floor)) < 2e-3
        direction, reach = (end - start).unitized(), (end - start).length
        for corner in corners:
            along = Vector.from_start_end(start, corner).dot(direction)
            assert -2e-3 <= along <= reach + 2e-3  # compas_timber sets the faces 1e-3 out
    first, last = passes[0], passes[-1]
    assert abs(abs(distance_point_plane_signed(first[0] + first[2] * RADIUS, start_wall)) - RADIUS) < 2e-3
    assert abs(abs(distance_point_plane_signed(last[0] + last[2] * RADIUS, end_wall)) - RADIUS) < 2e-3
    gaps = [abs(distance_point_plane_signed(b[0], start_wall)) - abs(distance_point_plane_signed(a[0], start_wall)) for a, b in zip(passes, passes[1:])]
    assert all(0 < gap <= 2 * RADIUS + 1e-6 for gap in gaps)


CASES = {
    "square": {},
    "angle 60": {"angle": 60.0},
    "angle 120": {"angle": 120.0},
    "inclination 70": {"inclination": 70.0},
    "inclination 110": {"inclination": 110.0},
}


@pytest.mark.parametrize("plane_name", UP)
@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("length", [2 * RADIUS, 100.0, 150.0])
def test_passes_mill_the_lap_from_wall_to_wall(case, plane_name, length):
    """Every pass runs on the floor and reaches its corners; the first tool touches the start wall, the last the end wall."""
    lap = _lap(Beam(Frame.worldXY(), length=1000, width=100, height=200), length=length, **CASES[case])
    _assert_mills_the_lap(*_passes(lap, plane_name), length)


@pytest.mark.xfail(strict=True, reason="the depth -depth/cos(tilt) leaves out the angle: off 90 both ways, the floor is missed by about 1 mm")
def test_passes_run_on_the_floor_with_angle_and_inclination_both_off_square():
    lap = _lap(Beam(Frame.worldXY(), length=1000, width=100, height=200), angle=60.0, inclination=120.0)
    (_, _, _, floor, _, _), passes = _passes(lap, "TOP")
    assert all(abs(distance_point_plane_signed(start, floor)) < 2e-3 for start, _, _ in passes)


def test_a_lap_shorter_than_the_tool_is_refused():
    beam = _beam(0)
    with pytest.raises(ValueError, match="60 mm long and the CastorD61 is 61.014 mm wide: it would cut 1.01 mm"):
        LapStrategies.milling(_lap(beam, length=60.0), machine_ref_side_index=0)


def test_a_lap_facing_the_consoles_is_refused():
    beam = _beam(2)
    with pytest.raises(WorkPlaneError, match="faces the consoles"):
        LapStrategies.milling(_lap(beam), machine_ref_side_index=2)


def _stl_vertices(path):
    data = path.read_bytes()
    count = struct.unpack_from("<I", data, 80)[0]
    return {struct.unpack_from("<3f", data, 84 + 50 * i + 12 + 12 * corner) for i in range(count) for corner in range(3)}


def _cut_corners(lap, beam, up):
    """The corners the lap leaves on the part, in the part's frame.

    Each wall meets the floor and the top at the front and back faces. Where the floor rises out through the
    top before reaching a wall, as it does under a leaning wall, the lap ends where the floor meets the top.
    """
    start_wall, end_wall, top, floor, front, back = _lap_planes(lap, beam, up)
    corners = []
    for wall in (start_wall, end_wall):
        for face in (front, back):
            low = Point(*intersection_plane_plane_plane(wall, floor, face))
            if distance_point_plane_signed(low, top) > 0:  # the lap's top is its ref side, its normal out of the part
                corners.append(Point(*intersection_plane_plane_plane(floor, top, face)))
            else:
                corners += [low, Point(*intersection_plane_plane_plane(wall, top, face))]
    return corners


def assert_bettersim_cuts_the_laps(path, laps, up):
    """BetterSim's part has a vertex at each lap corner, to 2 mm.

    BetterSim works on a grid (about 1.25 mm) and bevels corners by up to 1.6 mm, hence the 2 mm: that catches
    a lap in the wrong place, turned the wrong way or not cut, not a fraction of a degree; the toolpath tests
    check the numbers.
    """
    vertices = _stl_vertices(path)
    beam = _beam(up)
    for params in laps:
        for corner in _cut_corners(_lap(beam, **params), beam, up):
            assert min(math.dist(corner, vertex) for vertex in vertices) < 2.0


GOLDEN = Path(__file__).parent / "golden" / "lap_milling"
GOLDEN_LAPS = ({"start_x": 250.0, "angle": 60.0, "length": 100.0}, {"start_x": 650.0, "inclination": 110.0, "length": 150.0})


def _golden_hop(plane_name):
    up = UP[plane_name]
    beam = _beam(up)
    beam.name = f"RS{up + 1}_up"
    job = HOPSJob.from_element(beam)
    for params in GOLDEN_LAPS:
        job.add(LapStrategies.milling(_lap(beam, **params), machine_ref_side_index=up))
    return str(job)


def _golden_file(plane_name):
    return GOLDEN / f"RS{UP[plane_name] + 1}_up.hop"


@pytest.mark.parametrize("plane_name", UP)
def test_golden(plane_name):
    assert _golden_hop(plane_name) == _golden_file(plane_name).read_text(encoding="utf-8")


@pytest.mark.parametrize("plane_name", UP)
def test_golden_mills_both_laps_from_wall_to_wall(plane_name):
    """Intended result: two through laps on RS1, 25 mm deep, the floor milled flat from wall to wall.

    The first at x 250, 100 mm long, its walls at 60 degrees to the part's axis (two passes); the second at
    x 650, 150 mm long, square in plan with its walls leaning 20 degrees (three passes). The file is read
    back, and every pass checked against compas_timber's planes for the lap.
    """
    up = UP[plane_name]
    beam = _beam(up)
    width, depth = _part_frame(beam, up)[1:]
    blocks = []
    for line in _golden_file(plane_name).read_text(encoding="utf-8").splitlines():
        if line.startswith("EBENEF("):
            blocks.append((FreePlane.from_hop_line(line), []))
        elif line.startswith("SP("):
            start = StartPoint.from_hop_line(line)
        elif line.startswith("G01("):
            blocks[-1][1].append((start, G01.from_hop_line(line)))
    assert len(blocks) == len(GOLDEN_LAPS)
    for params, (plane, moves) in zip(GOLDEN_LAPS, blocks):
        lap = _lap(beam, **params)
        _assert_mills_the_lap(_lap_planes(lap, beam, up), _toolpath(plane, moves, width, depth), lap.length)


@pytest.mark.parametrize("plane_name", UP)
def test_golden_bettersim_mills_both_laps(plane_name):
    """BetterSim's part from the golden file has both laps, where compas_timber has them."""
    assert_bettersim_cuts_the_laps(_golden_file(plane_name).with_suffix(".stl"), GOLDEN_LAPS, UP[plane_name])


if __name__ == "__main__":
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for name in UP:
        _golden_file(name).write_text(_golden_hop(name), encoding="utf-8", newline="")
