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
from easyhops.plan import register_strategy
from easyhops.plan import remove_strategy
from easyhops.plan import run_step
from easyhops.plan import set_strategy
from easyhops.plan import step_work_plane
from easyhops.plan import strategy_option
from easyhops.plan import unflip
from easyhops.work_planes import WorkPlane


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
    plan = default_plan(b, machine_ref_side_index=0)
    assert [s.machine_ref_side_index for s in plan.setups] == [0]
    assert [s.processing for s in plan.steps] == [1, 0]  # the cut before the lap
    assert check(b, plan) == []


def test_default_plan_never_adds_a_flip():
    b = beam(proc("Lap", 0), proc("Lap", 2))
    plan = default_plan(b, machine_ref_side_index=0)
    assert [s.machine_ref_side_index for s in plan.setups] == [0]
    assert [(s.processing, s.setup) for s in plan.steps] == [(0, 0), (1, 0)]


def test_check_refuses_a_processing_on_the_clamped_side_and_suggests_a_flip():
    b = beam(proc("Lap", 2))
    (error,) = check(b, default_plan(b, machine_ref_side_index=0))
    assert error.level == "error" and error.step == 0
    assert "clamps" in error.message and "Add a flip" in error.message
    flipped = move_step(flip(default_plan(b, machine_ref_side_index=0)), step=0, to=0, setup=0)
    assert check(b, flipped) == []


def test_check_refuses_a_plane_the_strategy_does_not_declare():
    # drilling declares TOP, FRONT and BACK: a drilling on the start face is refused
    b = beam(proc("Drilling", 4))
    plan = default_plan(b, machine_ref_side_index=0)
    (error,) = check(b, plan)
    assert error.level == "error" and "START" in error.message and "TOP, FRONT, BACK only" in error.message
    assert step_work_plane(b, plan, 0) == WorkPlane.START


def test_check_skips_the_plane_of_a_strategy_not_migrated_yet():
    b = beam(proc("Lap", 4))  # Lap declares no work planes yet
    assert check(b, default_plan(b, machine_ref_side_index=0)) == []


def test_jack_rafter_sawing_reaches_the_clamped_side_through_the_top():
    b = beam(proc("JackRafterCut", 2))
    plan = default_plan(b, machine_ref_side_index=0)
    assert step_work_plane(b, plan, 0) == WorkPlane.TOP
    assert check(b, plan) == []
    milled = set_strategy(plan, 0, "milling")
    assert step_work_plane(b, milled, 0) is None and check(b, milled)[0].level == "error"


def test_check_flags_a_processing_without_strategy():
    b = beam(proc("Tenon", 0))
    plan = default_plan(b, machine_ref_side_index=0)
    assert plan.steps[0].strategy is None
    assert [w.level for w in check(b, plan)] == ["error"]


def test_flip_and_unflip_move_the_steps_with_their_setup():
    b = beam(proc("Lap", 0))
    plan = default_plan(b, machine_ref_side_index=0)
    flipped = flip(plan)
    assert [s.machine_ref_side_index for s in flipped.setups] == [2, 0] and flipped.steps[0].setup == 1
    assert plan.steps[0].setup == 0  # the original is untouched
    with pytest.raises(PlanError):
        flip(flipped)
    assert unflip(flipped).setups[0].machine_ref_side_index == 0


def test_move_step_into_the_other_setup():
    b = beam(proc("Lap", 2), proc("Lap", 0), proc("Lap", 0))
    plan = move_step(flip(default_plan(b, machine_ref_side_index=0)), step=0, to=0, setup=0)
    assert [(s.processing, s.setup) for s in plan.steps] == [(0, 0), (1, 1), (2, 1)]
    moved = move_step(plan, step=2, to=0, setup=0)
    assert [(s.processing, s.setup) for s in moved.steps] == [(2, 0), (0, 0), (1, 1)]


def test_set_strategy_refuses_one_the_processing_does_not_have():
    b = beam(proc("JackRafterCut", 0))
    plan = default_plan(b, machine_ref_side_index=0)
    assert set_strategy(plan, 0, "milling", beam=b).steps[0].strategy == "milling"
    with pytest.raises(PlanError):
        set_strategy(plan, 0, "drilling", beam=b)


def test_plan_round_trips_through_data():
    plan = flip(default_plan(beam(proc("Lap", 0)), machine_ref_side_index=1))
    assert BeamPlan.from_data(plan.to_data()) == plan


def test_flip_copies_supports_and_move_console_edits_one_setup():
    from easyhops.plan import Setup, BeamPlan, flip, move_console
    plan = BeamPlan(beam="b", setups=[Setup(0, consoles=[100.0] * 6, clamps=[{"console": 0, "y": 50, "type": "t"}])], steps=[])
    flipped = flip(plan)
    assert flipped.setups[0].consoles == [100.0] * 6 and flipped.setups[0].clamps == plan.setups[0].clamps
    moved = move_console(flipped, 0, 2, 700)
    assert moved.setups[0].consoles[2] == 700 and moved.setups[1].consoles[2] == 100
    assert BeamPlan.from_data(moved.to_data()).setups[0].consoles[2] == 700


# ---- tools --------------------------------------------------------------------------------

from easyhops.plan import set_tool  # noqa: E402
from easyhops.tool_library import ToolCallType  # noqa: E402


def toy_library():
    """Only what set_tool reads of a ToolLibrary: each tool's kind and its edges' HOPS numbers."""

    def tool(name, kind, number):
        return SimpleNamespace(name=name, tool_type=kind, cutting_edges=[SimpleNamespace(id=number)])

    return SimpleNamespace(tool_data=[tool("Saw blade", ToolCallType.SAW, 201), tool("Castor", ToolCallType.ROUTER, 503)])


def test_set_tool_keeps_the_tool_as_plain_data():
    b = beam(proc("JackRafterCut", 0))
    plan = set_tool(default_plan(b, machine_ref_side_index=0), 0, 201, beam=b, library=toy_library())
    assert plan.steps[0].tool == 201
    assert BeamPlan.from_data(plan.to_data()).steps[0].tool == 201
    assert set_tool(plan, 0, None).steps[0].tool is None  # back to the strategy's default


def test_set_tool_refuses_a_tool_of_another_kind():
    b = beam(proc("JackRafterCut", 0))
    with pytest.raises(PlanError, match="Castor .503. is not a saw tool"):
        set_tool(default_plan(b, machine_ref_side_index=0), 0, 503, beam=b, library=toy_library())
    with pytest.raises(PlanError, match="no tool 999"):
        set_tool(default_plan(b, machine_ref_side_index=0), 0, 999, beam=b, library=toy_library())


def test_a_strategy_of_another_tool_kind_drops_the_tool():
    b = beam(proc("JackRafterCut", 0))
    sawn = set_tool(default_plan(b, machine_ref_side_index=0), 0, 201, beam=b, library=toy_library())
    assert set_strategy(sawn, 0, "milling", beam=b).steps[0].tool is None
    milled = set_tool(set_strategy(sawn, 0, "milling", beam=b), 0, 503, beam=b, library=toy_library())
    assert set_strategy(milled, 0, "open_pocket", beam=b).steps[0].tool == 503  # both routers


# ---- strategies from another package (register_strategy) ---------------------------------------


@pytest.fixture
def registry(monkeypatch):
    """STRATEGIES and the registered strategies as they were, after the test."""
    from easyhops.plan import plan as module

    monkeypatch.setattr(module, "STRATEGIES", {k: list(v) for k, v in module.STRATEGIES.items()})
    monkeypatch.setattr(module, "_REGISTERED", {})


def sized_beam(*features):
    """A toy beam run_step can seed the part's dimensions from."""
    b = beam(*features)
    b.length = b.blank_length = 1000.0
    b.get_dimensions_relative_to_side = lambda side: (100.0, 200.0)
    return b


CAM_CLEAR = {"name": "clear", "label": "Clear", "tool_type": "ROUTER", "default_tool": 403}


def test_a_registered_strategy_is_offered_and_makes_its_step(registry):
    calls = []

    def run(beam, processing, machine_ref_side_index, tool, params):
        calls.append((processing.PROCESSING_NAME, machine_ref_side_index, tool, params))
        return ["the CAM lines"]

    register_strategy("Lap", CAM_CLEAR, run, first=True)
    b = sized_beam(proc("Lap", 0))
    plan = set_tool(default_plan(b, machine_ref_side_index=0), 0, 405)
    assert plan.steps[0].strategy == "clear"  # first: the default
    assert check(b, plan) == []
    assert run_step(b, plan, 0) == (["the CAM lines"], [])
    assert calls[-1] == ("Lap", 0, 405, {})


def test_a_registered_strategy_can_replace_easyhops_ones(registry):
    register_strategy("Lap", CAM_CLEAR, lambda *args: [])
    remove_strategy("Lap", "pocketing")
    remove_strategy("Lap", "milling")
    b = beam(proc("Lap", 0))
    assert default_plan(b).steps[0].strategy == "clear"  # the only one left
    assert strategy_option("Lap", "pocketing") is None and strategy_option("Lap", "milling") is None
    with pytest.raises(PlanError, match="already has a strategy 'clear'"):
        register_strategy("Lap", CAM_CLEAR, lambda *args: [])
    with pytest.raises(PlanError, match="needs name, label, tool_type, default_tool"):
        register_strategy("Pocket", {"name": "clear", "label": "Clear"}, lambda *args: [])


def test_check_says_where_a_strategy_nobody_registered_comes_from():
    b = beam(proc("Lap", 0))
    plan = default_plan(b, machine_ref_side_index=0)
    plan.steps[0].strategy = "clear"  # as a plan file the editor wrote with the CAM strategies
    (error,) = check(b, plan)
    assert "no strategy 'clear'" in error.message and "known only where that package added it" in error.message
