"""LapStrategies.pocketing against compas_timber's Lap: parallel passes clear the lap between its walls.

The golden HOPS files in ``tests/golden/lap_pocketing`` hold two laps on RS1, pocketed with the lap on each
plane it machines on. After a change, rewrite them with ``python tests/test_lap_pocketing.py``, simulate them
in HOPS 8's BetterSim and export the part next to them as ``.stl``.
"""

import math
from pathlib import Path

import pytest

from compas.geometry import Point
from compas.geometry import Vector
from compas.geometry import distance_point_plane_signed
from test_lap_milling import RADIUS
from test_lap_milling import UP
from test_lap_milling import _beam
from test_lap_milling import _ebenef
from test_lap_milling import _lap
from test_lap_milling import _lap_planes
from test_lap_milling import _part_frame
from test_lap_milling import assert_bettersim_cuts_the_laps

from easyhops.hop_core import HopsSystemVars
from easyhops.hop_job import HOPSJob
from easyhops.machining_commands import AngledLine
from easyhops.machining_commands import CompensationMode
from easyhops.machining_commands import StartPoint
from easyhops.strategies import LapStrategies
from easyhops.work_planes import FreePlane
from easyhops.work_planes import WorkPlane

GOLDEN = Path(__file__).parent / "golden" / "lap_pocketing"
GOLDEN_LAPS = ({"start_x": 250.0, "angle": 60.0, "length": 100.0}, {"start_x": 650.0, "angle": 120.0, "length": 150.0})


def _golden_hop(plane_name):
    up = UP[plane_name]
    beam = _beam(up)
    beam.name = f"RS{up + 1}_up"
    job = HOPSJob.from_element(beam)
    for params in GOLDEN_LAPS:
        job.add(LapStrategies.pocketing(_lap(beam, **params), machine_ref_side_index=up))
    return str(job)


def _golden_file(plane_name):
    return GOLDEN / f"RS{UP[plane_name] + 1}_up.hop"


def _blocks(text):
    """Each machining's plane and its (SP, angled line) pairs, read back from a HOPS file."""
    blocks = []
    for line in text.splitlines():
        if line.startswith("EBENE0()"):
            blocks.append((WorkPlane.TOP, []))
        elif line.startswith("EBENEF("):
            blocks.append((FreePlane.from_hop_line(line), []))
        elif line.startswith("SP("):
            start = StartPoint.from_hop_line(line)
        elif line.startswith("CALL _WGerade_V5"):
            blocks[-1][1].append((start, AngledLine.from_hop_line(line)))
    return blocks


def _toolpath(plane, moves, width, depth):
    """Each pass's start, end and the side its tool runs on, in the part's frame."""
    if plane == WorkPlane.TOP:
        origin, x, y, normal = Point(0.0, 0.0, depth), Vector(1.0, 0.0, 0.0), Vector(0.0, 1.0, 0.0), Vector(0.0, 0.0, 1.0)
    else:
        origin, x, y, normal = _ebenef(plane, width, depth)
    passes = []
    for sp, line in moves:
        start = origin + x * sp.x + y * sp.y + normal * sp.z
        angle = math.radians(float(line.angle))
        end = start + (x * math.cos(angle) + y * math.sin(angle)) * float(line.length)
        right = (end - start).cross(normal).unitized()
        passes.append((start, end, right if sp.radius_compensation == CompensationMode.RIGHT else -right))
    return passes


def _assert_clears_the_lap(planes, passes):
    """Every pass runs on the floor from the lap's front face to its back face; the first tool touches the start
    wall, the last the end wall, from inside."""
    start_wall, end_wall, _, floor, front, back = planes
    for start, end, _ in passes:
        assert abs(distance_point_plane_signed(start, floor)) < 2e-3
        assert abs(distance_point_plane_signed(end, floor)) < 2e-3
        for face in (front, back):  # the faces' normals point out of the lap
            assert max(distance_point_plane_signed(start, face), distance_point_plane_signed(end, face)) > -2e-3
    inside = [distance_point_plane_signed(p + side * RADIUS, wall) for (p, _, side), wall in ((passes[0], start_wall), (passes[-1], end_wall))]
    assert all(abs(d + RADIUS) < 2e-3 for d in inside)  # the walls' normals point out of the lap


@pytest.mark.parametrize("plane_name", UP)
@pytest.mark.parametrize("angle", [90.0, 60.0, 120.0])
def test_passes_clear_the_lap_from_wall_to_wall(angle, plane_name):
    up = UP[plane_name]
    beam = _beam(up)
    lap = _lap(beam, angle=angle, length=150.0)
    (machining,) = LapStrategies.pocketing(lap, machine_ref_side_index=up)
    moves = [(operation.start_point, operation.moves[0]) for operation in machining.operations]
    passes = _toolpath(machining.work_plane, moves, *_part_frame(beam, up)[1:])
    _assert_clears_the_lap(_lap_planes(lap, beam, up), passes)


@pytest.mark.parametrize("plane_name", UP)
def test_golden(plane_name):
    assert _golden_hop(plane_name) == _golden_file(plane_name).read_text(encoding="utf-8")


@pytest.mark.parametrize("plane_name", UP)
def test_golden_clears_both_laps_from_wall_to_wall(plane_name):
    """Intended result: two through laps on RS1, 25 mm deep, cleared from wall to wall.

    The first at x 250, 100 mm long, its walls at 60 degrees to the part's axis (two passes); the second at
    x 650, 150 mm long, its walls at 120 degrees (three passes). The file is read back, and every pass checked
    against compas_timber's planes for the lap.
    """
    up = UP[plane_name]
    beam = _beam(up)
    blocks = _blocks(_golden_file(plane_name).read_text(encoding="utf-8"))
    assert len(blocks) == len(GOLDEN_LAPS)
    for params, (plane, moves) in zip(GOLDEN_LAPS, blocks):
        lap = _lap(beam, **params)
        _assert_clears_the_lap(_lap_planes(lap, beam, up), _toolpath(plane, moves, *_part_frame(beam, up)[1:]))


@pytest.mark.parametrize("plane_name", UP)
def test_golden_bettersim_clears_both_laps(plane_name):
    """BetterSim's part from the golden file has both laps, where compas_timber has them."""
    assert_bettersim_cuts_the_laps(_golden_file(plane_name).with_suffix(".stl"), GOLDEN_LAPS, UP[plane_name])


def test_a_lap_facing_the_consoles_is_refused():
    with pytest.raises(ValueError, match="faces the consoles"):
        LapStrategies.pocketing(_lap(_beam(2)), machine_ref_side_index=2)


if __name__ == "__main__":
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for name in UP:
        HopsSystemVars.reset_all()
        _golden_file(name).write_text(_golden_hop(name), encoding="utf-8", newline="")
