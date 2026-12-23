from __future__ import annotations

import math
from typing import TYPE_CHECKING
from typing import List
from typing import Optional

from ..hop_core import EasySnapXY
from ..hop_core import EasySnapZ
from ..hop_core import HopsSystemVars
from ..machining_commands import G01
from ..machining_commands import CompensationMode
from ..machining_commands import EndPoint
from ..machining_commands import LeadInOutMode
from ..machining_commands import MillingOperation
from ..machining_commands import StartPoint
from ..tool_library import BirdsmouthW41
from ..tool_library import CastorD61
from ..tool_library import MachiningTool
from ..work_planes import FreePlane
from ..work_planes import WorkPlane
from ._work_planes import work_planes
from .geometry import step_joint_heel_angle

if TYPE_CHECKING:
    from compas_timber.fabrication import StepJoint

    from ..hop_job import HOPSMachining


class StepJointStrategies:
    @staticmethod
    @work_planes(WorkPlane.FRONT, WorkPlane.BACK)
    def milling(
        step_joint: "StepJoint",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create HOPSMachining instances for a StepJoint double-shape milling operation.

        Generates three cut groups:
        - Block 1 (EBENE1): riser face, tool left compensation
        - Block 2 (EBENEF): tread face, tool left compensation
        - Block 3 (EBENEF, n passes): heel face, tool right compensation

        The number of heel passes is determined by ``tool.max_depth`` vs the
        required displacement into the beam.

        Parameters
        ----------
        step_joint : StepJoint
            The StepJoint processing.
        machine_ref_side_index : int
            The long side facing up on the machine (0-3). The step joint must be on the front or back face:
            the tool mills it from the side.
        tool : MachiningTool, optional
            Defaults to CastorD61 (WZF503).

        Returns
        -------
        List[HOPSMachining]
            2 + n_passes HOPSMachining instances.
        """
        from ..hop_job import HOPSMachining

        tool = tool or CastorD61()

        if step_joint.step_shape != "double":
            raise NotImplementedError(f"Only 'double' step shape is supported, got '{step_joint.step_shape}'")
        if step_joint.orientation == "end":
            heel_dx = step_joint.start_x + step_joint.heel_depth / math.sin(math.radians(180 - step_joint.strut_inclination))
        else:
            heel_dx = step_joint.start_x - step_joint.heel_depth / math.sin(math.radians(180 - step_joint.strut_inclination))
        heel_dy = step_joint.heel_depth / math.cos(math.radians(180 - step_joint.strut_inclination))

        front = work_plane == WorkPlane.FRONT
        if not front:
            x = -heel_dx
            heel_work_plane = WorkPlane.BACK
            compensation_mode = CompensationMode.RIGHT if step_joint.orientation == "end" else CompensationMode.LEFT
            step_easy_snap_xy = EasySnapXY.FRONT_LEFT
            step_rotation_angle = 180 - (180 - step_joint.strut_inclination) / 2

        else:
            x = heel_dx
            heel_work_plane = WorkPlane.FRONT
            compensation_mode = CompensationMode.LEFT if step_joint.orientation == "end" else CompensationMode.RIGHT
            step_easy_snap_xy = EasySnapXY.REAR_LEFT
            step_rotation_angle = (180 - step_joint.strut_inclination) / 2


        # ------------------------------------------------------------------ #
        # Block 1 — EBENE1 (standard front face), heel_cut                   #
        # ------------------------------------------------------------------ #
        heel_operation = MillingOperation(
            start_point=StartPoint(
                x=x,
                y=HopsSystemVars.Z_DIM,
                z=-heel_dy,
                radius_compensation=compensation_mode,
                lead_in_mode=LeadInOutMode.LINEAR,
                easy_snap_xy=EasySnapXY.DISABLED,
                easy_snap_z=EasySnapZ.TOP_EDGE,
            ),
            moves=[
                G01(x=0.0, y=-HopsSystemVars.Z_DIM, z=0, easy_snap_xy=EasySnapXY.RELATIVE),
            ],
            end_point=EndPoint(lead_out_mode=LeadInOutMode.NONE),
        )

        block1 = HOPSMachining(
            tool=tool,
            work_plane=heel_work_plane,
            operations=[heel_operation],
            comments=[
                "; ---------------------------------",
                ";StepJoint_Heel",
                "; ---------------------------------",
            ],
        )

        # ------------------------------------------------------------------ #
        # Block 2 — EBENEF, step face (left compensation)                    #
        # ------------------------------------------------------------------ #
        if step_joint.orientation == "start":
            x_step = step_joint.start_x - HopsSystemVars.Y_DIM / math.tan(math.radians(180.0 - step_joint.strut_inclination))
            step_rotation_angle = -step_rotation_angle
        else:
            x_step = step_joint.start_x + HopsSystemVars.Y_DIM / math.tan(math.radians(180.0 - step_joint.strut_inclination))

        step_operation = MillingOperation(
            start_point=StartPoint(
                radius_compensation=compensation_mode,
                lead_in_mode=LeadInOutMode.LINEAR,
                easy_snap_xy=EasySnapXY.DISABLED,
                easy_snap_z=EasySnapZ.TOP_EDGE,
            ),
            moves=[
                G01(x=0, y=-HopsSystemVars.Z_DIM, z=0, easy_snap_xy=EasySnapXY.RELATIVE),
            ],
            end_point=EndPoint(lead_out_mode=LeadInOutMode.NONE),
        )
        block2 = HOPSMachining(
            tool=tool,
            work_plane=FreePlane(
                x=x_step,
                y=0.0,
                z=0.0,
                tilt_angle=90.0,
                rotation_angle=step_rotation_angle,
                easy_snap_xy=step_easy_snap_xy,
                easy_snap_z=EasySnapZ.TOP_SIDE,
            ),
            operations=[step_operation],
            comments=[
                "; ---------------------------------",
                ";StepJoint_Step",
                "; ---------------------------------",
            ],
        )

        # ------------------------------------------------------------------ #
        # Block 3 — EBENEF, heel face (right compensation), multi-pass        #
        # ------------------------------------------------------------------ #
        # the joint sits on a side adjacent to the machine's top side: its section depth is the view's Y
        heel_angle = step_joint_heel_angle(step_joint, HopsSystemVars.Y_DIM.numeric)


        rotation_angle = heel_angle - 90 if front else -heel_angle - 90
        end_easy_snap_xy = EasySnapXY.FRONT_RIGHT if front else EasySnapXY.FRONT_LEFT

        if step_joint.orientation == "start":
            end_easy_snap_xy = EasySnapXY.FRONT_LEFT if front else EasySnapXY.FRONT_RIGHT
            rotation_angle = -rotation_angle
        else:
            end_easy_snap_xy = EasySnapXY.FRONT_RIGHT if front else EasySnapXY.FRONT_LEFT

        heel_operations = [
            MillingOperation(
                start_point=StartPoint(
                    radius_compensation=compensation_mode,
                    lead_in_mode=LeadInOutMode.LINEAR,
                    easy_snap_xy=EasySnapXY.DISABLED,
                    easy_snap_z=EasySnapZ.TOP_EDGE,
                ),
                moves=[
                    G01(x=0, y="-" + str(HopsSystemVars.Z_DIM) + "-" + str(HopsSystemVars.TOOL_RADIUS), z=0, easy_snap_xy=EasySnapXY.RELATIVE),
                    G01(x=0, y="-" + str(HopsSystemVars.TOOL_RADIUS), z=0, easy_snap_xy=end_easy_snap_xy),
                ],
                end_point=EndPoint(),
            )
        ]

        block3 = HOPSMachining(
            tool=BirdsmouthW41(),
            work_plane=FreePlane(
                x=heel_dx,
                y=heel_dy,
                z=0.0,
                tilt_angle=90.0,
                rotation_angle=rotation_angle,
                easy_snap_xy=EasySnapXY.FRONT_LEFT if front else EasySnapXY.REAR_LEFT,
                easy_snap_z=EasySnapZ.TOP_SIDE,
            ),
            operations=heel_operations,
            comments=[
                "; ---------------------------------",
                ";StepJoint_Body",
                "; ---------------------------------",
            ],
        )
        return [block1, block2, block3]
