"""Golden HOPS file for a plan exported whole: beam 7 of ``data/test.btlx`` with its default plan.

Intended result. The beam is 649.028 x 60 x 60 mm, machined with RS2 up (``machine_side``: no flip),
consoles and clamps from ``default_supports``:

1. JackRafterCut on RS1 at the end, x = 613.8 on RS1 (angle 60.5, inclination 110.1): sawn from the
   top (re-referenced onto RS2), through the whole section; the offcut past it falls away.
2. Lap on RS3 (FRONT) at x = 89.0: a 60 mm notch across the face, 24.3 mm deep, a little skewed
   (angle 88.6, inclination 82.4).
3. Lap on RS1 (BACK) at x = 292.4: a 60 mm notch across the face, 26.4 mm deep, nearly square
   (angle 90.4, inclination 91.9).

In the file: VARS DX/DY/DZ, RSI and K1..K6, then the steps in that order (the cut first, by ``_ORDER``).

The ``.hop`` was simulated in HOPS 8's BetterSim and the part it cut exported next to it as ``.stl``
(``python scripts/hops_view.py FILE.hop --export``). After a change, rewrite the ``.hop`` with
``python tests/test_golden_plan_export.py`` and export it from BetterSim again.
"""

from pathlib import Path

from compas_timber.btlx import BTLxReader

from easyhops import plan as hp
from easyhops.machine import load_machine
from easyhops.machine import placement
from easyhops.machine.job import build_job
from easyhops.machine.job import dimensions

HERE = Path(__file__).parent
GOLDEN = HERE / "golden" / "plan_export"
SOURCE = HERE.parent / "data" / "test.btlx"


def _beam_and_plan():
    beam = BTLxReader().read(str(SOURCE)).beams[6]
    plan = hp.default_plan(beam, name="Beam 7")
    dx, dy, _ = dimensions(beam, plan)
    consoles, clamps = placement.default_supports(load_machine(), dx, dy)
    return beam, hp.set_supports(plan, 0, consoles=consoles, clamps=clamps)


def _hop():
    return str(build_job(*_beam_and_plan()))


def test_golden():
    assert _hop() == (GOLDEN / "Beam_7.hop").read_text(encoding="utf-8")


if __name__ == "__main__":
    GOLDEN.mkdir(parents=True, exist_ok=True)
    (GOLDEN / "Beam_7.hop").write_text(_hop(), encoding="utf-8", newline="")
