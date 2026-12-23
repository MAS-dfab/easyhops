"""A beam's plan as a HOPS job: `build_job` makes it, `write_beam` writes its .hop and .jlx.

The first setup's consoles become the job's K1..K6 variables (which its layout file repeats); a
later setup's are in the text of the stop before it, for the operator. A flipped beam is one job:
setup 1's steps, the stop, then setup 2's.
"""

from __future__ import annotations

from pathlib import Path
from typing import List

from .placement import console_variables
from .placement import flip_message


def set_console_variables(job, consoles: List[float]):
    """Write ``consoles`` (six K values, mm) into ``job``'s VARS as K1..K6; returns the job."""
    for name, value in console_variables(consoles).items():
        job.vars.add_variable(name, value, f"Console {name} (mm from the workpiece origin)")
    return job


def flip_stop(consoles: List[float]):
    """The machine stop before a flipped setup: turn the beam over, and move the consoles to ``consoles``."""
    from ..utility_commands import MachineStop

    return MachineStop(flip_message(consoles))


def _refusal(beam, plan, problems) -> str:
    lines = []
    for problem in problems:
        if problem.step is None:
            lines.append(f"- {problem.message}")
        else:
            step = plan.steps[problem.step]
            name = beam.features[step.processing].PROCESSING_NAME if 0 <= step.processing < len(beam.features) else "?"
            lines.append(f"- step {problem.step + 1} ({name}): {problem.message}")
    return "{} can't be exported yet:\n{}".format(plan.beam, "\n".join(lines))


def dimensions(beam, plan) -> tuple:
    """The workpiece's DX, DY, DZ (mm) as the machine sees it in the plan's first setup."""
    width, height = beam.get_dimensions_relative_to_side(plan.setups[0].machine_ref_side_index)
    return getattr(beam, "blank_length", beam.length), width, height


def build_job(beam, plan, library=None):
    """The HOPS job for ``beam`` machined as ``plan`` says.

    Each step goes through its strategy (`run_step`) with its setup's ``machine_ref_side_index`` and
    its ``params``, setup by setup in plan order, with `flip_stop` before setup 2. ``library`` is the
    machine's `~easyhops.tool_library.ToolLibrary`, which `check` and `run_step` hold the tools to.

    Raises `PlanError`, listing the reasons, while `check` finds errors in the plan, while a setup
    has no consoles placed, or when a strategy refuses its processing.
    """
    from ..hop_core import FinishedPart
    from ..hop_core import HopsSystemVars
    from ..hop_core import ParkMode
    from ..hop_core import ParkPosition
    from ..hop_core import VarsDefinition
    from ..hop_job import HOPSJob
    from ..plan.plan import PlanError
    from ..plan.plan import check
    from ..plan.plan import run_step

    errors = [w for w in check(beam, plan, library) if w.level == "error"]
    if errors:
        raise PlanError(_refusal(beam, plan, errors))
    unplaced = [str(i + 1) for i, s in enumerate(plan.setups) if len(s.consoles) != 6]
    if unplaced:
        raise PlanError(f"{plan.beam} can't be exported yet: setup {', '.join(unplaced)} has no consoles placed.")

    first = plan.setups[0]
    HopsSystemVars.reset_all()  # the part's dimensions, which strategies read, are this job's alone
    dx, dy, dz = dimensions(beam, plan)
    job_vars = VarsDefinition(dx=dx, dy=dy, dz=dz)
    job_vars.add_variable("RSI", str(first.machine_ref_side_index), "ReferenceSideIndex (0-5)")
    job = HOPSJob(job_vars, FinishedPart(), ParkPosition(mode=ParkMode.RIGHT_FRONT), [], ref_side_index=first.machine_ref_side_index)
    set_console_variables(job, first.consoles)

    for index, setup in enumerate(plan.setups):
        if index:
            job.add(flip_stop(setup.consoles))
        for number, step in enumerate(plan.steps):
            if step.setup != index:
                continue
            processing = beam.features[step.processing]
            try:
                machinings, _ = run_step(beam, plan, number, library)  # its warnings were accepted: check found no errors
                job.add(machinings)
            except (ValueError, NotImplementedError) as error:
                where = f"step {number + 1} ({processing.PROCESSING_NAME}, {step.strategy})"
                raise PlanError(f"{plan.beam} can't be exported yet: {where}: {error}") from error
    return job


def file_stem(beam_name: str) -> str:
    """A beam's name made safe as a file name."""
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in beam_name).strip(" .") or "beam"


def write_beam(beam, plan, machine, folder, hop_dir: str = "") -> List[Path]:
    """Write ``plan``'s job for ``beam`` as ``<beam>.hop`` and its layout as ``<beam>.jlx`` in ``folder``.

    ``hop_dir`` is the folder Campus finds the .hop in, written into the layout; default ``folder``.
    Returns the two paths. Raises `PlanError` as `build_job` does, before writing anything.
    """
    from ..tool_library import ToolLibrary
    from .jlx import write_layout

    tool_file = getattr(machine, "tool_file", None)
    job = build_job(beam, plan, ToolLibrary(tool_file) if tool_file else None)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = file_stem(plan.beam)
    hop, jlx = folder / f"{stem}.hop", folder / f"{stem}.jlx"
    job.to_hop_file(str(hop))
    first = plan.setups[0]
    write_layout(jlx, machine, hop.name, hop_dir or str(folder.resolve()), dimensions(beam, plan), first.consoles, first.clamps)
    return [hop, jlx]


def export_plan_file(path, machine=None) -> List[Path]:
    """Write every beam of a plan file again: the BTLx it names is read, and each beam that has a
    plan without errors gets its .hop and .jlx beside the plan file. The others are reported."""
    from compas_timber.btlx import BTLxReader

    from ..plan.plan import PlanError
    from ..plan.plan import beam_name
    from ..plan.plan import default_tool_changes
    from ..plan.plan import matches
    from ..plan.plan import read_plan_file
    from .layout import load_machine

    path = Path(path)
    source, plans = read_plan_file(path.read_text(encoding="utf-8"))
    machine = machine or load_machine()
    model = BTLxReader().read(str((path.parent / source).resolve()))
    written = []
    for index, beam in enumerate(model.beams):
        name = beam_name(beam, index)
        plan = plans.get(name)
        if plan is None or not matches(beam, plan):
            print(f"{name}: no plan for its processings in {path.name}; skipped.")
            continue
        if plan.steps and not plan.tool_changes:  # written before tool changes existed
            plan = default_tool_changes(beam, plan)
        try:
            written += write_beam(beam, plan, machine, path.parent)
        except PlanError as error:
            print(error)
    print(f"Wrote {len(written)} files to {path.parent}.")
    return written
