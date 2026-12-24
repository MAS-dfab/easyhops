from __future__ import annotations

import math
import warnings
from typing import TYPE_CHECKING
from typing import List
from typing import Optional

from compas.tolerance import TOL

from easyhops.hop_core import EasySnapXY
from easyhops.hop_core import EasySnapZ
from easyhops.hop_core import HopsSystemVars

from ..machining_commands import DrillingOperation
from ..machining_commands import DrillingPocketOperation
from ..tool_library import SRSLD12
from ..tool_library import MachiningTool
from ..work_planes import WorkPlane
from ._warnings import MachiningWarning
from ._work_planes import work_planes

if TYPE_CHECKING:
    from compas_timber.fabrication import Drilling

    from ..hop_job import HOPSMachining

#: How far a drill's diameter may be from its hole's (mm).
DIAMETER_TOLERANCE = 0.1


class DrillingStrategies:
    @staticmethod
    @work_planes(WorkPlane.TOP, WorkPlane.FRONT, WorkPlane.BACK)
    def pocketing(
        drilling: "Drilling",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create HOPSMachining instances for a milling operation derived from a Longitudinal processing with a contouring strategy.

        Parameters:
        -----------
        longitudinal_cut : LongitudinalCut
            The LongitudinalCut processing containing the geometric information
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).
        tool : MachiningTool, optional
            The machining tool to use; defaults to CastorD61

        Returns:
        --------
        List[HOPSMachining]
            One or more HOPSMachining instances representing this milling operation
        """
        from ..hop_job import HOPSMachining

        tool = tool or SRSLD12()

        easy_snap_xy = EasySnapXY.FRONT_RIGHT if work_plane == WorkPlane.BACK else EasySnapXY.FRONT_LEFT

        drilling_operation = DrillingPocketOperation(
            mx=drilling.start_x, my=drilling.start_y, radius=drilling.diameter / 2, depth=-drilling.depth, step_depth=tool.max_depth, easy_snap_xy=easy_snap_xy
        )

        comment_label = "Drilling_Pocketing"
        comment = "\n".join(["; ---------------------------------", f"; {comment_label}", "; ---------------------------------"])

        return [HOPSMachining(tool=tool, work_plane=work_plane, operations=drilling_operation, comments=[comment])]

    @staticmethod
    @work_planes(WorkPlane.TOP, WorkPlane.FRONT, WorkPlane.BACK)
    def pre_drilling(
        drilling: "Drilling",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining instance for a conical pre-drill operation.

        Uses a small-diameter drill at a tilt angle clamped to at least ``conical_max_angle``
        to create a pilot hole before the main drilling operation.

        Parameters:
        -----------
        drilling : Drilling
            The Drilling processing containing the geometric information.
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).
        tool : MachiningTool, optional
            The pre-drill tool to use; defaults to position 301 (Folding Tool).

        Returns:
        --------
        List[HOPSMachining]
            One HOPSMachining instance for the pre-drill operation.
        """
        from ..hop_job import HOPSMachining

        tool = tool or MachiningTool(position=301)  # Folding Tool
        conical_max_angle = 40.0

        if work_plane == WorkPlane.TOP:
            x = drilling.start_x
            y = drilling.start_y
            z = 0.0
            rotation = 180 - drilling.angle
            tilt = -drilling.inclination
            easy_snap_xy = EasySnapXY.FRONT_LEFT
            easy_snap_z = EasySnapZ.TOP_SIDE
        elif work_plane == WorkPlane.FRONT:
            x = drilling.start_x
            y = 0.0
            z = drilling.start_y
            rotation = drilling.inclination
            tilt = 180 - drilling.angle
            easy_snap_xy = EasySnapXY.FRONT_LEFT
            easy_snap_z = EasySnapZ.TOP_SIDE

        elif work_plane == WorkPlane.BACK:
            x = drilling.start_x
            y = 0.0
            z = drilling.start_y
            rotation = 180 - drilling.inclination if TOL.is_close(drilling.angle, 180) else -(180 - drilling.inclination)
            tilt = drilling.angle
            easy_snap_xy = EasySnapXY.REAR_LEFT
            easy_snap_z = EasySnapZ.TOP_SIDE

        predrill_operation = DrillingOperation(
            x=x,
            y=y,
            z=z,
            depth=-8.0,
            diameter=1.0,
            rotation=rotation,
            tilt=math.copysign(max(abs(tilt), conical_max_angle), tilt) if not TOL.is_zero(tilt, 1e-3) else 0.0,
            easy_snap_xy=easy_snap_xy,
            easy_snap_z=easy_snap_z,
        )
        comment = "\n".join(["; ---------------------------------", "; Drilling_PreDrilling", "; ---------------------------------"])
        return [HOPSMachining(tool=tool, work_plane=WorkPlane.TOP, operations=predrill_operation, comments=[comment])]

    @staticmethod
    @work_planes(WorkPlane.TOP, WorkPlane.FRONT, WorkPlane.BACK)
    def drilling(
        drilling: "Drilling",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
        reach: Optional[float] = None,
        tool_diameter: Optional[float] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining instance for a drilling operation.

        The hole is drilled along its axis as long as it is: to its depth, or through the part when
        its depth is not limited. Where the drill reaches less, it drills as far as it reaches and
        warns a `MachiningWarning` ``"too_deep"``. A drill makes a hole as wide as itself: one that is
        thinner or thicker than the hole warns ``"wrong_diameter"``.

        Parameters:
        -----------
        drilling : Drilling
            The Drilling processing containing the geometric information.
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).
        tool : MachiningTool, optional
            The machining tool to use; defaults to position 607.
        reach : float, optional
            How deep the drill reaches (mm): its usable length in the machine's tool file. None: no limit.
        tool_diameter : float, optional
            How wide the drill is (mm), in the machine's tool file. None: not checked.

        Returns:
        --------
        List[HOPSMachining]
            One HOPSMachining instance for the drilling operation.
        """
        from ..hop_job import HOPSMachining

        tool = tool or MachiningTool(position=607)
        if tool_diameter is not None and not TOL.is_close(drilling.diameter, tool_diameter, rtol=0.0, atol=DIAMETER_TOLERANCE):
            size = "small" if tool_diameter < drilling.diameter else "large"
            message = "Drilling on ref side {} is {:g} mm wide, but the drill is {:g} mm: the hole comes out too {}. Choose a drill of {:g} mm."
            warnings.warn(
                MachiningWarning("wrong_diameter", message.format(drilling.ref_side_index, drilling.diameter, tool_diameter, size, drilling.diameter)),
                stacklevel=2,
            )
        length = _hole_length(drilling, work_plane)
        if reach is not None and length > reach:
            rest = "make the hole shallower" if drilling.depth_limited else "drill the rest from the opposite side after a flip"
            message = "Drilling on ref side {} is {:.0f} mm long, but the drill reaches {:.0f} mm, so {:.0f} mm stays undrilled. Choose a longer drill, or {}."
            warnings.warn(MachiningWarning("too_deep", message.format(drilling.ref_side_index, length, reach, length - reach, rest)), stacklevel=2)
            length = reach

        if work_plane == WorkPlane.TOP:
            x = drilling.start_x
            y = drilling.start_y
            z = 0.0
            rotation = 180 - drilling.angle
            tilt = -drilling.inclination
            easy_snap_xy = EasySnapXY.FRONT_LEFT
            easy_snap_z = EasySnapZ.TOP_SIDE

        elif work_plane == WorkPlane.FRONT:
            x = drilling.start_x
            y = 0.0
            z = drilling.start_y
            rotation = drilling.inclination
            tilt = 180 - drilling.angle
            easy_snap_xy = EasySnapXY.FRONT_LEFT
            easy_snap_z = EasySnapZ.TOP_SIDE

        elif work_plane == WorkPlane.BACK:
            x = drilling.start_x
            y = 0.0
            z = drilling.start_y
            rotation = 180 - drilling.inclination if TOL.is_close(drilling.angle, 180) else -(180 - drilling.inclination)
            tilt = drilling.angle
            easy_snap_xy = EasySnapXY.REAR_LEFT
            easy_snap_z = EasySnapZ.TOP_SIDE

        drilling_operation = DrillingOperation(
            x=x,
            y=y,
            z=z,
            depth=-length,
            diameter=drilling.diameter,
            rotation=rotation,
            tilt=tilt,
            easy_snap_xy=easy_snap_xy,
            easy_snap_z=easy_snap_z,
        )

        comment = "\n".join(["; ---------------------------------", "; Drilling_Drilling", "; ---------------------------------"])
        return [HOPSMachining(tool=tool, work_plane=WorkPlane.TOP, operations=drilling_operation, comments=[comment])]


def _hole_length(drilling: "Drilling", work_plane: WorkPlane) -> float:
    """How long ``drilling``'s hole is along its axis (mm): to its depth below its ref side, or through
    the part when its depth is not limited. The part's dimensions are the ones seeded for the job."""
    if drilling.depth_limited:
        depth = drilling.depth
    else:  # the section seen from the hole's own side: the top's depth, or the width from FRONT and BACK
        depth = (HopsSystemVars.Z_DIM if work_plane == WorkPlane.TOP else HopsSystemVars.Y_DIM).numeric
    return depth / math.sin(math.radians(drilling.inclination))
