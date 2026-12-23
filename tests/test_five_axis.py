"""The 5-axis moves and the HorzB placement easyhops writes for toolpaths computed outside it."""

import pytest

from easyhops.machining_commands import FiveAxisOperation
from easyhops.machining_commands import horzb_drilling


def test_upright_moves_are_one_vsp_a_vg01_each_and_vep():
    moves = FiveAxisOperation([((10, 20, 30), (0, 0, 1), "rapid", None), ((10, 20, 5.5), (0, 0, 1), "cut", 1200)])
    assert moves.lines == [
        "VSP (10,20,30,0,0,0,0,0,0,3,1,0,0)",
        "VG01 (10,20,30,0,0,10000)",
        "VG01 (10,20,5.5,0,0,1200)",
        "VEP (0)",
    ]
    assert not moves.turned


def test_the_holder_in_front_is_b_90_and_a_0_a_side_tool_turns_a():
    assert FiveAxisOperation.angles((0, -1, 0)) == pytest.approx((0, 90))
    assert FiveAxisOperation.angles((1, 0, 0)) == pytest.approx((90, 90))
    assert FiveAxisOperation([((0, 0, 0), (1, 0, 0), "cut", None)]).turned


def test_a_move_without_a_feed_needs_a_known_kind():
    with pytest.raises(ValueError, match="No feed for moves of kind spiral"):
        FiveAxisOperation([((0, 0, 0), (0, 0, 1), "spiral", None)])


def test_a_hole_from_the_front_is_a_horzb_in_the_middle_of_the_side():
    drilling, checks = horzb_drilling((100, 25, 30), (0, -1, 0), (500, 60, 60), 10)
    assert drilling is not None and checks == []


def test_a_hole_the_tool_leaves_through_no_face_is_not_a_horzb():
    assert horzb_drilling((100, 30, 30), (0, 0, -1), (500, 60, 60), 10) == (None, [])
