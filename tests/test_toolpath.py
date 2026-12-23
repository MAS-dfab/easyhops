"""Reading machinings into tool poses, on a toy part 1000 x 100 x 120 (length, width, depth)."""

from types import SimpleNamespace

import pytest

from easyhops.hop_core import EasySnapXY, EasySnapZ
from easyhops.machining_commands import (
    G01,
    CompensationMode,
    DrillingOperation,
    EndPoint,
    MillingOperation,
    OpenPocketOperation,
    SawingFreeOperation,
    StartPoint,
)
from easyhops.toolpath import Unreadable, plane_frame, toolpath, value
from easyhops.work_planes import FreePlane, WorkPlane

PART = (1000.0, 100.0, 120.0)


def machining(plane, *operations, tool=503):
    return SimpleNamespace(tool=SimpleNamespace(position=tool), work_plane=plane, operations=list(operations))


def close(a, b):
    return a == pytest.approx(b, abs=1e-6)


def test_formulas_read_part_variables_and_degrees():
    assert value("_RY/SIN(30)", {"_RY": 100}) == pytest.approx(200)
    assert value(EasySnapZ.TOP_EDGE, {}) == 0
    with pytest.raises(Unreadable, match="_AT_MAXDEPTH is not known"):
        value("_AT_MAXDEPTH", {})


@pytest.mark.parametrize(
    "plane, local, part",
    [
        (WorkPlane.TOP, (10, 20, -5), (10, 20, 115)),
        (WorkPlane.FRONT, (10, 20, -5), (10, 5, 20)),
        (WorkPlane.BACK, (10, 20, -5), (990, 95, 20)),
        (WorkPlane.START, (10, 20, -5), (5, 90, 20)),
        (WorkPlane.END, (10, 20, -5), (995, 10, 20)),
    ],
)
def test_fixed_planes_lie_on_their_faces_looking_out(plane, local, part):
    assert close(plane_frame(plane, PART).point(*local), part)


def test_free_plane_tilts_then_turns():
    frame = plane_frame(FreePlane(x=100, y=0, z=0, tilt_angle=90, rotation_angle=0, easy_snap_xy=EasySnapXY.DISABLED, easy_snap_z=EasySnapZ.TOP_EDGE), PART)
    assert close(frame.origin, (100, 0, 120)) and close(frame.z, (0, -1, 0))  # tilted up to face the front


def test_milling_goes_down_cuts_and_lifts_with_the_tool_beside_its_path():
    start = StartPoint(x=0, y=10, z=-5, radius_compensation=CompensationMode.RIGHT)
    op = MillingOperation(start, [G01(200, 10, 0)], EndPoint())
    passes = toolpath([machining(WorkPlane.TOP, op)], PART, tool_radius=lambda n: 30).passes
    poses = passes[0].poses
    assert passes[0].tool == 503 and [p.cutting for p in poses] == [False, True, True, False]
    assert close(poses[1].point, (0, -20, 115)) and close(poses[2].point, (200, -20, 115))  # right of +x is -y
    assert close(poses[0].point, (0, -20, 135)) and close(poses[1].axis, (0, 0, 1))


def test_rear_left_measures_from_the_rear_edge():
    op = MillingOperation(StartPoint(x=0, y=10, z=0, easy_snap_xy=EasySnapXY.REAR_LEFT), [G01(50, 0, 0, easy_snap_xy=EasySnapXY.RELATIVE)], EndPoint())
    poses = toolpath([machining(WorkPlane.TOP, op)], PART).passes[0].poses
    assert close(poses[1].point, (0, 90, 120)) and close(poses[2].point, (50, 90, 120))


def test_horizontal_drilling_goes_in_along_its_rotation():
    op = DrillingOperation(x=200, y=0, z=30, depth=-60, diameter=4, rotation=-90, easy_snap_xy=EasySnapXY.REAR_LEFT, easy_snap_z=EasySnapZ.TOP_SIDE)
    poses = toolpath([machining(WorkPlane.TOP, op, tool=607)], PART).passes[0].poses
    assert close(poses[1].point, (200, 100, 90)) and close(poses[2].point, (200, 40, 90))  # in from the back
    assert close(poses[1].axis, (0, 1, 0))


def test_an_upright_saw_cuts_along_its_line_with_its_spindle_across():
    op = SawingFreeOperation(sx=500, sy=0, sz=0, ex=500, ey=100, ez=-110, easy_snap_z=EasySnapZ.TOP_SIDE)
    poses = toolpath([machining(WorkPlane.TOP, op, tool=201)], PART, tool_radius=lambda n: 175).passes[0].poses
    assert close(poses[1].point, (500, 0, 185)) and close(poses[2].point, (500, 100, 185))  # its centre, 110 deep
    assert close(tuple(abs(c) for c in poses[1].axis), (1, 0, 0))


@pytest.mark.parametrize("side, x", [(CompensationMode.RIGHT, 501.6), (CompensationMode.LEFT, 498.4)])
def test_a_saw_cuts_beside_its_line_on_the_side_bl_names(side, x):
    op = SawingFreeOperation(sx=500, sy=0, sz=0, ex=500, ey=100, ez=-110, radius_compensation=side, easy_snap_z=EasySnapZ.TOP_SIDE)
    poses = toolpath([machining(WorkPlane.TOP, op, tool=201)], PART, lambda n: 175, lambda n: 3.2).passes[0].poses
    assert close(poses[1].point, (x, 0, 185))  # cutting along +y: right is +x, as BetterSim cut it


def test_a_pocket_macro_is_named_as_computed_by_hops():
    op = OpenPocketOperation(sx=0, rotation_angle=0, z_expr="_RZ")
    result = toolpath([machining(WorkPlane.TOP, op)], PART)
    assert result.passes == []
    assert result.skipped == ["Machining 1: HOPS computes the path of the open pocket macro when it runs; it is not drawn."]


class Lines:
    """Another package's operation: ready HOPS lines."""

    def __init__(self, *lines):
        self.lines = lines

    def __str__(self):
        return "\n".join(self.lines)


def test_five_axis_lines_hold_the_tip_in_the_part_and_turn_the_axis_by_a_then_b():
    op = Lines("VSP (100,0,60,0,90,0,0,0,0,3,1,0,0)", "VG01 (100,0,60,0,90,10000)", "VG01 (100,30,60,90,90,_V)", "VEP (0)")
    (cut,) = toolpath([machining(None, op)], PART).passes
    assert cut.kind == "mill" and [p.cutting for p in cut.poses] == [False, False, True]
    assert close(cut.poses[1].point, (100, 0, 60)) and close(cut.poses[1].axis, (0, -1, 0))  # holder in front
    assert close(cut.poses[2].axis, (1, 0, 0))  # A 90 turns it to the end


def test_a_horzb_line_drills_as_the_drilling_operation_does():
    line = str(DrillingOperation(500, 50, 0, -40, 10, 0, 0, -90, EasySnapXY.FRONT_LEFT, EasySnapZ.TOP_SIDE)).strip()
    (from_lines,) = toolpath([machining(None, Lines("EBENE0()", line))], PART).passes
    (from_object,) = toolpath([machining(WorkPlane.TOP, DrillingOperation.from_hop_line(line))], PART).passes
    assert from_lines.kind == "drill" and from_lines.poses == from_object.poses


def test_lines_with_one_unread_line_draw_nothing():
    result = toolpath([machining(None, Lines("VSP (0,0,0,0,0,0,0,0,0,3,1,0,0)", "G01 (1,2,3)", "VEP (0)"))], PART)
    assert result.passes == [] and result.skipped == ["Machining 1: the line 'G01 (1,2,3)' is not read yet."]
