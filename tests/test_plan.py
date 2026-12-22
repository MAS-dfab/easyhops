"""easyhops.plan on toy beams: a beam is only its features and attributes here."""

from types import SimpleNamespace

import pytest

from easyhops.plan import BeamPlan
from easyhops.plan import PlanError
from easyhops.plan import check
from easyhops.plan import default_plan
from easyhops.plan import flip
from easyhops.plan import machine_side
from easyhops.plan import move_step
from easyhops.plan import set_strategy
from easyhops.plan import unflip


def proc(name, side):
    return SimpleNamespace(PROCESSING_NAME=name, ref_side_index=side)


def beam(*features, **attributes):
    return SimpleNamespace(name="B", features=list(features), attributes=attributes)


def test_machine_side_prefers_the_beams_own_attribute():
    assert machine_side(beam(proc("Lap", 1), ref_side_index=3)) == 3


def test_machine_side_avoids_a_flip_then_takes_the_busiest_side():
    # side 1 up clamps side 3, which has nothing: no flip, and side 1 has two laps
    b = beam(proc("Lap", 1), proc("Lap", 1), proc("Lap", 0))
    assert machine_side(b) == 1


def test_default_plan_without_processings_on_the_clamped_side_has_one_setup():
    b = beam(proc("Lap", 0), proc("JackRafterCut", 0))
    plan = default_plan(b, up_side=0)
    assert [s.up_side for s in plan.setups] == [0]
    assert [s.processing for s in plan.steps] == [1, 0]  # the cut before the lap
    assert check(b, plan) == []


def test_default_plan_puts_the_clamped_sides_processings_first_before_a_flip():
    b = beam(proc("Lap", 0), proc("Lap", 2))
    plan = default_plan(b, up_side=0)
    assert [s.up_side for s in plan.setups] == [2, 0]
    assert [(s.processing, s.setup) for s in plan.steps] == [(1, 0), (0, 1)]
    assert check(b, plan) == []


def test_check_warns_about_a_processing_on_the_clamped_side():
    b = beam(proc("Lap", 2))
    plan = default_plan(b, up_side=0)
    plan = unflip(plan, keep=1)
    (warning,) = check(b, plan)
    assert warning.level == "warning" and warning.step == 0 and "clamps" in warning.message


def test_check_flags_a_processing_without_strategy():
    b = beam(proc("Tenon", 0))
    plan = default_plan(b, up_side=0)
    assert plan.steps[0].strategy is None
    assert [w.level for w in check(b, plan)] == ["error"]


def test_flip_and_unflip_move_the_steps_with_their_setup():
    b = beam(proc("Lap", 0))
    plan = default_plan(b, up_side=0)
    flipped = flip(plan)
    assert [s.up_side for s in flipped.setups] == [2, 0] and flipped.steps[0].setup == 1
    assert plan.steps[0].setup == 0  # the original is untouched
    with pytest.raises(PlanError):
        flip(flipped)
    assert unflip(flipped).setups[0].up_side == 0


def test_move_step_into_the_other_setup():
    b = beam(proc("Lap", 2), proc("Lap", 0), proc("Lap", 0))
    plan = default_plan(b, up_side=0)  # steps: (0, setup 0), (1, setup 1), (2, setup 1)
    moved = move_step(plan, step=2, to=0, setup=0)
    assert [(s.processing, s.setup) for s in moved.steps] == [(2, 0), (0, 0), (1, 1)]


def test_set_strategy_refuses_one_the_processing_does_not_have():
    b = beam(proc("JackRafterCut", 0))
    plan = default_plan(b, up_side=0)
    assert set_strategy(plan, 0, "milling", beam=b).steps[0].strategy == "milling"
    with pytest.raises(PlanError):
        set_strategy(plan, 0, "drilling", beam=b)


def test_plan_round_trips_through_data():
    plan = flip(default_plan(beam(proc("Lap", 0)), up_side=1))
    assert BeamPlan.from_data(plan.to_data()) == plan


def test_flip_copies_supports_and_move_console_edits_one_setup():
    from easyhops.plan import Setup, BeamPlan, flip, move_console
    plan = BeamPlan(beam="b", setups=[Setup(0, consoles=[100.0] * 6, clamps=[{"console": 0, "y": 50, "type": "t"}])], steps=[])
    flipped = flip(plan)
    assert flipped.setups[0].consoles == [100.0] * 6 and flipped.setups[0].clamps == plan.setups[0].clamps
    moved = move_console(flipped, 0, 2, 700)
    assert moved.setups[0].consoles[2] == 700 and moved.setups[1].consoles[2] == 100
    assert BeamPlan.from_data(moved.to_data()).setups[0].consoles[2] == 700
