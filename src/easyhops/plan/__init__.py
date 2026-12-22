"""A beam's fabrication plan: how its BTLx processings become one HOPS file.

The plan holds the decisions a person makes for one beam, as plain data:

- its **setups**: which long side faces up while it is machined. One setup, or two with a
  180° flip around the beam's length between them; the second always has the first's
  opposite side up.
- per setup, the machine's console positions (K1..K6) and the clamps on them;
- its **steps**: one per processing, in machining order, each in a setup and with the name
  of the strategy that turns it into HOPS (see `STRATEGIES`).

Everything here is data in, data out, so the hops_editor's panels, an agent's tools and the
generated script all go through the same functions. Building the HOPS from a plan lives
next to the strategies; this module needs neither them nor compas_timber, and reads only
``beam.features``, ``beam.attributes`` and each processing's ``PROCESSING_NAME`` and
``ref_side_index``.
"""

from .plan import LONG_SIDES
from .plan import STRATEGIES
from .plan import BeamPlan
from .plan import PlanError
from .plan import Setup
from .plan import Step
from .plan import PlanWarning
from .plan import check
from .plan import clamped_side
from .plan import default_plan
from .plan import flip
from .plan import machine_side
from .plan import move_console
from .plan import move_step
from .plan import set_strategy
from .plan import set_supports
from .plan import unflip

__all__ = [
    "LONG_SIDES",
    "STRATEGIES",
    "BeamPlan",
    "PlanError",
    "Setup",
    "Step",
    "PlanWarning",
    "check",
    "clamped_side",
    "default_plan",
    "flip",
    "machine_side",
    "move_console",
    "move_step",
    "set_strategy",
    "set_supports",
    "unflip",
]
