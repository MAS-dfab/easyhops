"""A beam's fabrication plan: how its BTLx processings become one HOPS file.

The plan holds the decisions a person makes for one beam, as plain data:

- its **setups**: which long side faces up while it is machined (``machine_ref_side_index``,
  the strategies' word). One setup, or two with a 180° flip around the beam's length between
  them; the second always has the first's opposite side up. The flip is the user's choice;
  `default_plan` never adds one.
- per setup, the machine's console positions (K1..K6) and the clamps on them;
- its **steps**: one per processing, in machining order, each in a setup and with the name
  of the strategy that turns it into HOPS (see `STRATEGIES`) and its settings;
- its **tool changes**, between the steps: each step is machined with the last tool changed to
  before it (`active_tool`), across the flip too.
  Another package, such as the CAM package, adds strategies with `register_strategy`;
  easyhops never imports it.

Everything here is data in, data out, so the hops_editor's panels, an agent's tools and the
generated script all go through the same functions. It does not need compas_timber: it reads
only ``beam.features``, ``beam.attributes`` and each processing's ``PROCESSING_NAME`` and
``ref_side_index``, and asks each step's strategy for the work planes it declares.
"""

from .plan import LONG_SIDES
from .plan import STRATEGIES
from .plan import BeamPlan
from .plan import PlanError
from .plan import Setup
from .plan import Step
from .plan import PlanWarning
from .plan import SPLIT_OVERLAP
from .plan import accept_warning
from .plan import beam_name
from .plan import check
from .plan import clamped_side
from .plan import default_plan
from .plan import flip
from .plan import machine_side
from .plan import matches
from .plan import plan_file_text
from .plan import read_plan_file
from .plan import register_strategy
from .plan import remove_strategy
from .plan import move_console
from .plan import move_step
from .plan import set_strategy
from .plan import run_step
from .plan import set_supports
from .plan import split_step
from .plan import step_work_plane
from .plan import strategy_option
from .plan import unflip
from .plan import unsplit_step
from .plan import ToolChange
from .plan import active_tool
from .plan import add_tool_change
from .plan import default_tool_changes
from .plan import move_tool_change
from .plan import remove_tool_change
from .plan import set_params
from .plan import set_tool_change

__all__ = [
    "LONG_SIDES",
    "STRATEGIES",
    "BeamPlan",
    "PlanError",
    "Setup",
    "Step",
    "PlanWarning",
    "SPLIT_OVERLAP",
    "accept_warning",
    "beam_name",
    "check",
    "clamped_side",
    "default_plan",
    "flip",
    "machine_side",
    "matches",
    "plan_file_text",
    "read_plan_file",
    "register_strategy",
    "remove_strategy",
    "move_console",
    "move_step",
    "set_strategy",
    "run_step",
    "set_supports",
    "split_step",
    "step_work_plane",
    "strategy_option",
    "unflip",
    "unsplit_step",
    "ToolChange",
    "active_tool",
    "add_tool_change",
    "default_tool_changes",
    "move_tool_change",
    "remove_tool_change",
    "set_params",
    "set_tool_change",
]
