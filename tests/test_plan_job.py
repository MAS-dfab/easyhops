"""A plan as a HOPS job, and the plan file, on toy beams with a toy strategy."""

from types import SimpleNamespace

import pytest

from easyhops import strategies
from easyhops.machine.job import build_job
from easyhops.plan import STRATEGIES
from easyhops.plan import PlanError
from easyhops.plan import default_plan
from easyhops.plan import flip
from easyhops.plan import move_step
from easyhops.plan import plan_file_text
from easyhops.plan import read_plan_file
from easyhops.plan import set_supports
from easyhops.utility_commands import MachineStop

CONSOLES = [100.0, 300.0, 500.0, 700.0, 900.0, 1100.0]


class ToyStrategies:
    """Each cut becomes a stop that names it and the side up, so the job shows what ran where."""

    @staticmethod
    def cut(processing, machine_ref_side_index=0):
        if processing.name == "refused":
            raise ValueError("the toy strategy refuses this one")
        return MachineStop(f"cut {processing.name} with {machine_ref_side_index} up")


@pytest.fixture(autouse=True)
def toy_strategy(monkeypatch):
    monkeypatch.setattr(strategies, "ToyStrategies", ToyStrategies, raising=False)
    monkeypatch.setitem(STRATEGIES, "Toy", [{"name": "cut", "label": "Cut", "macro": False, "tool_type": "ROUTER", "default_tool": 503}])


def toy_beam(*features):
    return SimpleNamespace(
        name="B",
        attributes={},
        features=[SimpleNamespace(PROCESSING_NAME="Toy", ref_side_index=side, name=name) for name, side in features],
        blank_length=1200.0,
        length=1200.0,
        get_dimensions_relative_to_side=lambda side: (100.0, 200.0) if side % 2 == 0 else (200.0, 100.0),
    )


def placed(plan):
    for index in range(len(plan.setups)):
        plan = set_supports(plan, index, consoles=CONSOLES, clamps=[])
    return plan


def test_build_job_runs_setup_by_setup_with_the_flip_stop_between():
    beam = toy_beam(("a", 0), ("b", 2))
    plan = placed(move_step(flip(default_plan(beam, machine_ref_side_index=0)), step=1, to=0, setup=0))
    text = str(build_job(beam, plan))
    order = [text.index(s) for s in ("cut b with 2 up", "flip beam 180deg", "cut a with 0 up")]
    assert order == sorted(order)
    assert "K3:=500" in text.replace(" ", "") and "RSI" in text


def test_build_job_refuses_while_the_plan_has_errors():
    beam = toy_beam(("a", 2))  # on the clamped side, and no flip
    with pytest.raises(PlanError, match=r"step 1 \(Toy\): .*clamps"):
        build_job(beam, placed(default_plan(beam, machine_ref_side_index=0)))


def test_build_job_refuses_a_setup_without_consoles():
    beam = toy_beam(("a", 0))
    with pytest.raises(PlanError, match="no consoles"):
        build_job(beam, default_plan(beam, machine_ref_side_index=0))


def test_build_job_names_the_step_a_strategy_refuses():
    beam = toy_beam(("a", 0), ("refused", 0))
    with pytest.raises(PlanError, match=r"step 2 \(Toy\): Toy cut refuses it: the toy strategy refuses"):
        build_job(beam, placed(default_plan(beam, machine_ref_side_index=0)))


def test_plan_file_reads_back_the_plans_it_was_written_with():
    plans = [placed(flip(default_plan(toy_beam(("a", 0)), name=name, machine_ref_side_index=1))) for name in ("B1", "B2")]
    text = plan_file_text("../M0L1.btlx", plans, file_name="M0L1_plan.py")
    source, read = read_plan_file(text)
    assert source == "../M0L1.btlx" and read == {p.beam: p for p in plans}
    compile(text, "M0L1_plan.py", "exec")  # a plain Python file
