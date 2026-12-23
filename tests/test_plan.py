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


# ---- tool changes -------------------------------------------------------------------------

from easyhops.plan import Setup  # noqa: E402
from easyhops.plan import Step  # noqa: E402
from easyhops.plan import ToolChange  # noqa: E402
from easyhops.plan import active_tool  # noqa: E402
from easyhops.plan import add_tool_change  # noqa: E402
from easyhops.plan import default_tool_changes  # noqa: E402
from easyhops.plan import move_tool_change  # noqa: E402
from easyhops.plan import remove_tool_change  # noqa: E402
from easyhops.plan import set_tool_change  # noqa: E402
from easyhops.plan import split_step  # noqa: E402
from easyhops.plan import unsplit_step  # noqa: E402
from easyhops.tool_library import ToolCallType  # noqa: E402


def toy_library():
    """Only what the tool changes read of a ToolLibrary: each tool's kind and its edges' HOPS numbers."""

    def tool(name, kind, number):
        return SimpleNamespace(name=name, tool_type=kind, cutting_edges=[SimpleNamespace(id=number)])

    return SimpleNamespace(
        tool_data=[tool("Saw blade", ToolCallType.SAW, 201), tool("Castor", ToolCallType.ROUTER, 503), tool("Laser", None, 900)]
    )


def changes(plan):
    return [(c.tool, c.at) for c in plan.tool_changes]


def test_default_plan_changes_the_tool_where_the_default_tool_changes():
    b = beam(proc("Lap", 0), proc("JackRafterCut", 0), proc("Lap", 0))
    plan = default_plan(b, machine_ref_side_index=0)
    assert [s.processing for s in plan.steps] == [1, 0, 2]
    assert changes(plan) == [(201, 0), (503, 1)]  # the saw, then one change for both laps
    assert [active_tool(plan, i) for i in range(3)] == [201, 503, 503]
    assert BeamPlan.from_data(plan.to_data()) == plan


def test_a_plan_written_before_tool_changes_gets_the_default_ones():
    b = beam(proc("JackRafterCut", 0), proc("Lap", 0))
    data = default_plan(b, machine_ref_side_index=0).to_data()
    del data["tool_changes"]
    old = BeamPlan.from_data(data)
    assert old.tool_changes == []
    assert changes(default_tool_changes(b, old)) == [(201, 0), (503, 1)]


def test_a_step_without_a_tool_before_it_is_an_error():
    b = beam(proc("Lap", 0))
    plan = remove_tool_change(default_plan(b, machine_ref_side_index=0), 0)
    (error,) = check(b, plan)
    assert error.step == 0 and "add a tool change before it" in error.message


def test_tool_change_edits():
    b = beam(proc("JackRafterCut", 0), proc("Lap", 0), proc("Lap", 0))
    plan = default_plan(b, machine_ref_side_index=0)  # [201] JRC [503] Lap Lap
    added = add_tool_change(plan, 2, 201, library=toy_library())
    assert changes(added) == [(201, 0), (503, 1), (201, 2)] and active_tool(added, 2) == 201
    assert changes(add_tool_change(plan, 3, 201)) == [(201, 0), (503, 1), (201, 3)]  # after the last step
    assert changes(set_tool_change(plan, 1, 201)) == [(201, 0), (201, 1)]
    assert changes(move_tool_change(plan, 1, 2)) == [(201, 0), (503, 2)]
    assert changes(remove_tool_change(plan, 0)) == [(503, 1)]
    assert changes(plan) == [(201, 0), (503, 1)]  # the original is untouched
    with pytest.raises(PlanError, match="no tool 999"):
        add_tool_change(plan, 0, 999, library=toy_library())
    with pytest.raises(PlanError, match="not a cutting tool"):
        set_tool_change(plan, 0, 900, library=toy_library())
    with pytest.raises(PlanError, match="no tool change 3"):
        remove_tool_change(plan, 2)


def test_moving_a_step_leaves_the_tool_changes_among_the_others():
    b = beam(proc("JackRafterCut", 0), proc("Lap", 0), proc("Lap", 0))
    plan = default_plan(b, machine_ref_side_index=0)  # [201] JRC [503] Lap1 Lap2
    moved = move_step(plan, step=0, to=2)  # the cut after the laps: it now gets the router
    assert [s.processing for s in moved.steps] == [1, 2, 0] and changes(moved) == [(201, 0), (503, 0)]
    first = move_step(plan, step=2, to=0)  # Lap2 first, after the saw change
    assert [s.processing for s in first.steps] == [2, 0, 1] and active_tool(first, 0) == 201
    kept = move_step(plan, step=2, to=1, before_tool_change=True)  # Lap2 before the router change
    assert [s.processing for s in kept.steps] == [0, 2, 1] and changes(kept) == [(201, 0), (503, 2)]


def flipped_plan(steps, tool_changes):
    """Setup 1 with RS3 up, setup 2 with RS1 up; ``steps`` as (processing, setup, strategy)."""
    return BeamPlan(
        beam="B",
        setups=[Setup(2), Setup(0)],
        steps=[Step(p, setup=s, strategy=name) for p, s, name in steps],
        tool_changes=[ToolChange(tool, at) for tool, at in tool_changes],
    )


def test_a_split_half_gets_its_tool_where_another_is_active():
    b = beam(proc("JackRafterCut", 0), proc("Lap", 2))
    # setup 1: [503] Lap | setup 2: [201] JRC; half 2 starts setup 1, before its router change
    plan = flipped_plan([(1, 0, "milling"), (0, 1, "sawing")], [(503, 0), (201, 1)])
    split = split_step(plan, 1, b)
    assert [(s.processing, s.setup, s.half) for s in split.steps] == [(0, 0, 2), (1, 0, None), (0, 1, 1)]
    assert changes(split) == [(201, 0), (503, 1), (201, 2)]
    assert changes(unsplit_step(split, 0)) == [(503, 0), (201, 1)]  # the saw change before half 2 goes too


def test_a_split_half_changes_back_to_the_tool_the_next_steps_had():
    b = beam(proc("JackRafterCut", 2), proc("Lap", 2), proc("Lap", 0))
    # setup 1: [201] JRC [503] Lap | setup 2: Lap, still the router; half 2 goes before that Lap
    plan = flipped_plan([(0, 0, "sawing"), (1, 0, "milling"), (2, 1, "milling")], [(201, 0), (503, 1)])
    split = split_step(plan, 0, b)
    assert [(s.processing, s.setup, s.half) for s in split.steps] == [(0, 0, 1), (1, 0, None), (0, 1, 2), (2, 1, None)]
    assert changes(split) == [(201, 0), (503, 1), (201, 2), (503, 3)]


def test_an_easyhops_strategy_gets_another_tool_from_the_library(monkeypatch):
    from easyhops.plan import plan as module

    given = []
    monkeypatch.setattr(module, "_strategy", lambda processing, name: lambda p, machine_ref_side_index, **kw: given.append(kw) or [])
    b = sized_beam(proc("Lap", 0))
    plan = default_plan(b, machine_ref_side_index=0)  # 503: Lap pocketing's own tool
    run_step(b, plan, 0)
    assert given[-1] == {}  # it makes it with its built-in tool, as before tool changes
    other = set_tool_change(plan, 0, 504)
    with pytest.raises(PlanError, match="needs the machine's tool library"):
        run_step(b, other, 0)
    run_step(b, other, 0, library=SimpleNamespace(machining_tool=lambda number: ("tool", number)))
    assert given[-1] == {"tool": ("tool", 504)}


# ---- settings ------------------------------------------------------------------------------

from easyhops.plan import set_params  # noqa: E402


def test_set_params_takes_declared_settings_in_their_range():
    b = beam(proc("BirdsMouth", 0))
    plan = set_params(default_plan(b, machine_ref_side_index=0), 0, {"engagement_ratio": 0.25, "avoid_splintering": True}, b)
    assert plan.steps[0].params == {"engagement_ratio": 0.25, "avoid_splintering": True}
    assert set_params(plan, 0, {"engagement_ratio": None}, b).steps[0].params == {"avoid_splintering": True}
    assert set_strategy(plan, 0, "milling", beam=b).steps[0].params == {}  # a strategy starts from its defaults


def test_set_params_refuses_what_the_strategy_does_not_take():
    b = beam(proc("BirdsMouth", 0))
    plan = default_plan(b, machine_ref_side_index=0)
    with pytest.raises(PlanError, match="Engagement is at most 1; 2 is more"):
        set_params(plan, 0, {"engagement_ratio": 2}, b)
    with pytest.raises(PlanError, match="Engagement is a number, not 'a lot'"):
        set_params(plan, 0, {"engagement_ratio": "a lot"}, b)
    with pytest.raises(PlanError, match="Avoid splintering is on or off"):
        set_params(plan, 0, {"avoid_splintering": 1}, b)
    with pytest.raises(PlanError, match="has no setting 'speed' .it has: engagement_ratio, avoid_splintering"):
        set_params(plan, 0, {"speed": 3}, b)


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
    plan = set_tool_change(default_plan(b, machine_ref_side_index=0), 0, 405)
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
