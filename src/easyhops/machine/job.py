"""A setup's consoles in the HOPS job: the first setup's as the job's K1..K6 variables (which its
layout file repeats), a later setup's in the text of the stop before it, for the operator."""

from __future__ import annotations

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
