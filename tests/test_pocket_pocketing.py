"""PocketStrategies.pocketing against compas_timber's Pocket: layers, ramps, passes and walls.

The toolpath is put in the part's frame as HOPS reads it (x along the part, y from the front edge, z up from
the bottom edge), with the pocket's planes from compas_timber's ``_planes_from_params_and_element``.

The golden HOPS file in ``tests/golden/pocket_pocketing`` holds two pockets on RS1, with RS1 up. After a
change, rewrite it with ``python tests/test_pocket_pocketing.py``, simulate it in HOPS 8's BetterSim and
export the part next to it as ``.stl``.
"""

import math
from pathlib import Path

import pytest

from compas.geometry import Frame
from compas.geometry import distance_point_plane_signed
from compas_timber.elements import Beam
from compas_timber.fabrication import MachiningLimits
from compas_timber.fabrication import Pocket
from test_lap_milling import _ebenef
from test_lap_milling import _in_part
from test_lap_milling import _part_frame
from test_lap_milling import _stl_vertices

from easyhops.hop_core import HopsSystemVars
from easyhops.hop_job import HOPSJob
from easyhops.machining_commands import G01
from easyhops.machining_commands import StartPoint
from easyhops.strategies import PocketStrategies
from easyhops.strategies._work_planes import WorkPlaneError
from easyhops.strategies.pocket import LAYER_DEPTH
from easyhops.strategies.pocket import RAMP_ANGLE
from easyhops.tool_library import CastorD61
from easyhops.work_planes import FreePlane

RADIUS = CastorD61().diameter / 2


def _beam(up=0):
    beam = Beam(Frame.worldXY(), length=1000, width=160, height=200)
    beam.attributes["ref_side_index"] = up
    HopsSystemVars.reset_all()
    HOPSJob.from_element(beam)  # seeds the part's dimensions for this side up
    return beam


def _pocket(open_sides=(), **params):
    limits = MachiningLimits(**{f"face_limited_{side}": False for side in open_sides})
    params = {"start_x": 300.0, "start_y": 40.0, "start_depth": 45.0, "length": 150.0, "width": 80.0, **params}
    return Pocket(machining_limits=limits, ref_side_index=0, **params)


def _points(plane, start, moves, width, depth):
    """The tool centre's corners along the path, in the part's frame."""
    origin, x, y, normal = _ebenef(plane, width, depth)

    def at(move):
        return origin + x * move.x + y * move.y + normal * move.z

    return [at(start)] + [at(move) for move in moves]


def _path(pocket, beam):
    (machining,) = PocketStrategies.pocketing(pocket, machine_ref_side_index=0)
    (operation,) = machining.operations
    return _points(machining.work_plane, operation.start_point, operation.moves, *_part_frame(beam, 0)[1:])


def _planes(pocket, beam):
    """The pocket's planes (start, end, top, bottom, front, back) in the part's frame."""
    frame = _part_frame(beam, 0)[0]
    return [_in_part(frame, p) for p in pocket._planes_from_params_and_element(beam)]


def _distance_to_segment(p, a, b):
    ab = b - a
    t = 0.0 if ab.length == 0 else max(0.0, min(1.0, (p - a).dot(ab) / ab.length**2))
    return math.dist(p, a + ab * t)


def _assert_mills_the_pocket(pocket, beam, points):
    """No move goes below the floor or within a radius of a closed wall; the ramps are no steeper than RAMP_ANGLE,
    the layers no deeper than LAYER_DEPTH; at the floor the tool clears all of it but the inside corners' fillets."""
    start, end, _, floor, front, back = _planes(pocket, beam)
    sides = {"start": start, "end": end, "front": front, "back": back}
    closed = {name: plane for name, plane in sides.items() if getattr(pocket.machining_limits, f"face_limited_{name}")}
    # compas_timber's walls: start, end and back face out of the pocket, front into it, the floor down
    out = {"start": 1.0, "end": 1.0, "front": -1.0, "back": 1.0}

    def inside(p, name):
        return -out[name] * distance_point_plane_signed(p, sides[name])

    for p in points:
        assert distance_point_plane_signed(p, floor) < 2e-3
        for name in closed:
            assert inside(p, name) > RADIUS - 2e-3
    levels = sorted({round(p.z, 3) for p in points}, reverse=True)
    assert all(a - b <= LAYER_DEPTH + 1e-6 for a, b in zip(levels, levels[1:]))
    for a, b in zip(points, points[1:]):
        run = math.hypot(b.x - a.x, b.y - a.y)
        assert abs(b.z - a.z) <= run * math.tan(math.radians(RAMP_ANGLE)) + 1e-3

    bottom = [(a, b) for a, b in zip(points, points[1:]) if abs(distance_point_plane_signed(a, floor)) < 2e-3 and abs(distance_point_plane_signed(b, floor)) < 2e-3]
    for i in range(int(pocket.length) // 5 + 1):  # every 5 mm, and the far walls
        for j in range(int(pocket.width) // 5 + 1):
            p = _floor_point(pocket, beam, min(5 * i, pocket.length), min(5 * j, pocket.width))
            near = [name for name in closed if inside(p, name) < RADIUS]
            if len(near) >= 2 and math.dist(p, _fillet_centre(pocket, beam, near)) > RADIUS:
                continue  # in an inside corner's fillet
            assert min(_distance_to_segment(p, a, b) for a, b in bottom) <= RADIUS + 1e-3


def _floor_point(pocket, beam, u, v):
    """The point ``u`` along the pocket's length and ``v`` along its width, on its floor."""
    origin, x, y, normal = _ebenef(_plane_of(pocket), *_part_frame(beam, 0)[1:])
    return origin + x * u + y * v - normal * pocket.start_depth


def _fillet_centre(pocket, beam, near):
    u = RADIUS if "start" in near else pocket.length - RADIUS
    v = RADIUS if "front" in near else pocket.width - RADIUS
    return _floor_point(pocket, beam, u, v)


def _plane_of(pocket):
    return FreePlane(pocket.start_x, pocket.start_y, 0.0, tilt_angle=0.0, rotation_angle=pocket.angle, easy_snap_xy=1, easy_snap_z=2)


CASES = {
    "closed": {},
    "turned 30": {"angle": 30.0},
    "turned -20, shallow": {"angle": -20.0, "start_depth": 12.0},
    "deep, short": {"start_depth": 90.0, "length": 70.0},
    "open at the front": {"open_sides": ("front",), "start_y": 0.0},
    "open at both ends": {"open_sides": ("start", "end"), "length": 120.0},
}


@pytest.mark.parametrize("case", CASES)
def test_path_mills_the_pocket(case):
    beam = _beam()
    pocket = _pocket(**CASES[case])
    _assert_mills_the_pocket(pocket, beam, _path(pocket, beam))


@pytest.mark.parametrize(
    "params, message",
    [
        ({"inclination": 10.0}, "inclination 10 \\(not 0\\)"),
        ({"tilt_start_side": 80.0}, "start side tilt 80 \\(not 90\\)"),
        ({"width": 60.0}, "60 mm wide between its walls and the CastorD61 is 61.014 mm wide"),
        ({"length": CastorD61().diameter}, "no room to ramp in"),
        ({"start_depth": 140.0}, "140 mm deep and the CastorD61 reaches 130 mm"),
        ({"open_sides": ("bottom",)}, "has no floor"),
    ],
)
def test_refusals(params, message):
    _beam()
    with pytest.raises(ValueError, match=message):
        PocketStrategies.pocketing(_pocket(**params), machine_ref_side_index=0)


def test_a_pocket_on_the_front_is_refused():
    _beam(3)
    with pytest.raises(WorkPlaneError, match="is on FRONT"):
        PocketStrategies.pocketing(_pocket(), machine_ref_side_index=3)


GOLDEN = Path(__file__).parent / "golden" / "pocket_pocketing"
GOLDEN_POCKETS = (
    {"start_x": 250.0, "start_y": 40.0, "angle": 30.0, "length": 150.0, "width": 80.0, "start_depth": 45.0},
    {"start_x": 650.0, "start_y": 0.0, "length": 120.0, "width": 70.0, "start_depth": 30.0, "open_sides": ("front",)},
)
GOLDEN_FILE = GOLDEN / "RS1_up.hop"


def _golden_hop():
    beam = _beam()
    beam.name = "RS1_up"
    job = HOPSJob.from_element(beam)
    for params in GOLDEN_POCKETS:
        job.add(PocketStrategies.pocketing(_pocket(**params), machine_ref_side_index=0))
    return str(job)


def test_golden():
    assert _golden_hop() == GOLDEN_FILE.read_text(encoding="utf-8")


def test_golden_mills_both_pockets():
    """Intended result: two pockets on RS1. The first closed, at x 250 and 40 from the front, turned 30 degrees,
    150 by 80 and 45 deep, in three 15 mm layers; its inside corners keep the tool's 30.5 mm radius. The second
    a housing open to the front, at x 650, 120 by 70 and 30 deep, in two layers; its two corners on the front face
    are sharp. The file is read back, and its path checked against compas_timber's planes for each pocket.
    """
    beam = _beam()
    blocks, start = [], None
    for line in GOLDEN_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith("EBENEF("):
            blocks.append([FreePlane.from_hop_line(line), None, []])
        elif line.startswith("SP("):
            blocks[-1][1] = StartPoint.from_hop_line(line)
        elif line.startswith("G01("):
            blocks[-1][2].append(G01.from_hop_line(line))
    assert len(blocks) == len(GOLDEN_POCKETS)
    for params, (plane, start, moves) in zip(GOLDEN_POCKETS, blocks):
        _assert_mills_the_pocket(_pocket(**params), beam, _points(plane, start, moves, *_part_frame(beam, 0)[1:]))


def test_golden_bettersim_mills_both_pockets():
    """BetterSim's part has each pocket where compas_timber has it: its floor at the pocket's depth, spanning
    its length and width, nothing cut below the floor or outside the pocket.

    BetterSim works on a grid (about 1.25 mm) and bevels corners by up to 1.6 mm, hence the 2 mm.
    """
    beam = _beam()
    top = _part_frame(beam, 0)[2]
    vertices = _stl_vertices(GOLDEN_FILE.with_suffix(".stl"))
    for params in GOLDEN_POCKETS:
        pocket = _pocket(**params)
        origin = _floor_point(pocket, beam, 0.0, 0.0)
        along, across = _floor_point(pocket, beam, 1.0, 0.0) - origin, _floor_point(pocket, beam, 0.0, 1.0) - origin
        near = []
        for x, y, z in vertices:
            u = (x - origin.x) * along.x + (y - origin.y) * along.y
            v = (x - origin.x) * across.x + (y - origin.y) * across.y
            if -40 < u < pocket.length + 40 and -40 < v < pocket.width + 40 and z < top - 0.5:
                near.append((u, v, z))
        floor = top - pocket.start_depth
        assert min(z for _, _, z in near) > floor - 2.0
        assert all(-2.0 < u < pocket.length + 2.0 and -2.0 < v < pocket.width + 2.0 for u, v, _ in near)
        bottom = [(u, v) for u, v, z in near if abs(z - floor) < 2.0]
        assert abs(min(u for u, _ in bottom)) < 2.0 and abs(max(u for u, _ in bottom) - pocket.length) < 2.0
        assert abs(min(v for _, v in bottom)) < 2.0 and abs(max(v for _, v in bottom) - pocket.width) < 2.0


if __name__ == "__main__":
    GOLDEN.mkdir(parents=True, exist_ok=True)
    GOLDEN_FILE.write_text(_golden_hop(), encoding="utf-8", newline="")
