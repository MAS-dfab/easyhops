from __future__ import annotations

import math
from typing import TYPE_CHECKING
from typing import List
from typing import Optional

from compas.geometry import Frame
from compas.geometry import Point
from compas.geometry import Vector
from compas.tolerance import TOL

from ..hop_core import EasySnapXY
from ..hop_core import EasySnapZ
from ..hop_core import HopsSystemVars
from ..machining_commands import G01
from ..machining_commands import AngledLine
from ..machining_commands import CompensationMode
from ..machining_commands import EndPoint
from ..machining_commands import LeadInOutMode
from ..machining_commands import MillingOperation
from ..machining_commands import ProcessMode
from ..machining_commands import StartPoint
from ..tool_library import CastorD61
from ..tool_library import MachiningTool
from ..work_planes import FreePlane
from ..work_planes import WorkPlane
from ._work_planes import work_planes

if TYPE_CHECKING:
    from compas_timber.fabrication import Lap

    from ..hop_job import HOPSMachining


class LapStrategies:
    @staticmethod
    @work_planes(WorkPlane.TOP, WorkPlane.FRONT, WorkPlane.BACK)
    def milling(
        lap: "Lap",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining for a contour milling operation derived from a Lap processing.

        Mills the lap's floor with straight passes along its start edge, the tool's axis in the start
        wall, so its flank cuts the wall and its end the floor.

        The work plane origin is at (start_x, start_y, 0), tilted by ``90 - inclination`` and rotated
        by ``180 - angle``. Each pass runs at the corrected depth ``-depth / cos(tilt_angle)``, with the
        slope as a Z ramp ``z = -tan(slope) * x``, from where the lap's front face crosses the floor to
        where its back face does, over the lap's whole length. The passes step one after another from
        the start wall to the end wall, the first with its edge on the start wall and the last on the
        end wall.

        On the front or back face the same plane stands on that face, turned about its normal
        until its x axis is level, as EBENEF needs; the passes are turned back by as much, so the
        tool moves as it would on the top.

        Parameters
        ----------
        lap : Lap
            The Lap processing containing the geometric information.
        machine_ref_side_index : int
            The long side facing up on the machine (0-3). The side facing the consoles is refused:
            no plane reaches it.
        tool : MachiningTool, optional
            Defaults to CastorD61 (WZF503).

        Returns
        -------
        List[HOPSMachining]
            A single HOPSMachining instance.

        Raises
        ------
        ValueError
            If the lap is shorter than the tool is wide: every pass would cut into a wall.
        """
        from ..hop_job import HOPSMachining

        tool = tool or CastorD61()
        if lap.length < tool.diameter and not TOL.is_close(lap.length, tool.diameter):
            raise ValueError(
                f"Lap is {lap.length:g} mm long and the {type(tool).__name__} is {tool.diameter:g} mm wide: "
                f"it would cut {tool.diameter - lap.length:.3g} mm into the lap's wall. Pass a narrower tool."
            )

        rotation_angle = 180.0 - lap.angle
        tilt_angle = 90.0 - lap.inclination
        sweep_direction = 1

        # If the face is tilted in the opposite direction (negative inclination), flip the rotation by 180 degrees
        # and take the absolute value of the tilt, so that the tool approaches from the correct side of the joint.
        if tilt_angle < 0.0:
            rotation_angle += 180.0
            tilt_angle = abs(tilt_angle)
            sweep_direction = -1

        if work_plane == WorkPlane.TOP:
            plane = FreePlane(
                x=lap.start_x,
                y=lap.start_y,
                z=0.0,
                tilt_angle=tilt_angle,
                rotation_angle=rotation_angle,
                easy_snap_xy=EasySnapXY.FRONT_LEFT,
                easy_snap_z=EasySnapZ.RELATIVE,
                offset_z=0.0,
            )
            turn = 0.0
        else:
            plane, turn = _on_side_face(lap, work_plane, tilt_angle, rotation_angle)

        # Depth corrected for tilt: plunge further when the face is angled
        sp_z = -lap.depth / math.cos(math.radians(tilt_angle))

        # The passes lie in the plane's y, from the start wall into the lap: the tool runs on the right of
        # its path (x * sweep_direction), so the lap is on -y * sweep_direction.
        num_passes = math.ceil(round(lap.length / tool.diameter, 6))
        step = (lap.length - tool.diameter) / (num_passes - 1) if num_passes > 1 else 0.0
        pass_y = [-sweep_direction * j * step for j in range(num_passes)]

        # Each pass spans every x where the lap's front or back face crosses the floor, over the lap's length.
        x_start, x_end = _sweep(lap, tilt_angle, rotation_angle, sp_z, -sweep_direction * lap.length, sweep_direction)
        slope = math.tan(math.radians(lap.slope))

        def turned(x, y):
            """A point (x, y) in the lap's axes, in the plane's."""
            c, s = math.cos(turn), math.sin(turn)
            return round(x * c + y * s, 3) + 0.0, round(-x * s + y * c, 3) + 0.0

        milling_operations = []
        for y in pass_y:
            sp_x, sp_y = turned(x_start, y)
            g01_x, g01_y = turned(x_end - x_start, 0.0)
            milling_operations.append(
                MillingOperation(
                    start_point=StartPoint(
                        x=sp_x,
                        y=sp_y,
                        z=round(sp_z - slope * x_start, 3) + 0.0,
                        radius_compensation=CompensationMode.RIGHT,
                        lead_in_mode=LeadInOutMode.LINEAR,
                        lead_in_factor=None,
                        easy_snap_xy=EasySnapXY.DISABLED,
                        easy_snap_z=EasySnapZ.TOP_EDGE,
                    ),
                    moves=[
                        G01(
                            x=g01_x,
                            y=g01_y,
                            z=round(-slope * (x_end - x_start), 3) + 0.0,
                            easy_snap_xy=EasySnapXY.RELATIVE,
                            easy_snap_z=EasySnapZ.RELATIVE,
                        )
                    ],
                    end_point=EndPoint(),
                )
            )

        return [
            HOPSMachining(
                tool=tool,
                work_plane=plane,
                operations=milling_operations,
                comments=[
                    "; ---------------------------------",
                    ";Lap_Milling",
                    "; ---------------------------------",
                ],
            )
        ]

    @staticmethod
    @work_planes(WorkPlane.TOP, WorkPlane.FRONT, WorkPlane.BACK)
    def pocketing(
        lap: "Lap",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining for a pocket milling operation derived from a Lap processing.

        Clears the lap with parallel passes, one tool diameter apart along its length, each an
        angled line across the face at the lap's depth. A lap on the side facing up is milled on
        EBENE0; one on the front or back face on an EBENEF standing on that face.

        Parameters
        ----------
        lap : Lap
            The Lap processing containing the geometric information.
        machine_ref_side_index : int
            The long side facing up on the machine (0-3). The side facing the consoles is refused:
            no plane reaches it.
        tool : MachiningTool, optional
            Defaults to CastorD61 (WZF503).

        Returns
        -------
        List[HOPSMachining]
            A single HOPSMachining instance.
        """
        from ..hop_job import HOPSMachining

        tool = tool or CastorD61()
        angle = 180 - lap.angle if lap.orientation == "start" else lap.angle
        length = abs(HopsSystemVars.Z_DIM / math.cos(math.radians(angle)))
        x = lap.start_x if lap.orientation == "start" else lap.start_x - lap.length / math.sin(math.radians(angle))
        lead_in_mode = LeadInOutMode.LINEAR
        lead_in_factor = HopsSystemVars.LEAD_IN_OUT_FACTOR
        if TOL.is_close(angle, 90.0):
            length = HopsSystemVars.Z_DIM  # avoid numerical issues with cos(90) = 0 and resulting infinite length

        if work_plane == WorkPlane.TOP:
            plane = WorkPlane.TOP
            easy_snap_xy = EasySnapXY.FRONT_LEFT
            length = abs(HopsSystemVars.Y_DIM / math.sin(math.radians(angle)))
            process_mode = ProcessMode.WITH_ROTATION if angle >= 90.0 else ProcessMode.NO_CHANGE
            radius_compensation = CompensationMode.RIGHT
            if TOL.is_close(angle, 90.0):
                length = HopsSystemVars.Y_DIM  # avoid numerical issues with cos(90) = 0 and resulting infinite length
        elif work_plane == WorkPlane.FRONT:
            plane = FreePlane(
                x=lap.start_x,
                y=lap.start_y,
                z=0.0,
                tilt_angle=90 - lap.slope,
                rotation_angle=90 - lap.inclination,
                easy_snap_xy=EasySnapXY.FRONT_LEFT,
                easy_snap_z=EasySnapZ.BOTTOM_SIDE,
                offset_z=0.0,
            )
            x = 0.0
            easy_snap_xy = EasySnapXY.DISABLED
            process_mode = ProcessMode.NO_CHANGE
            radius_compensation = CompensationMode.RIGHT
            if TOL.is_positive(angle - 90.0):
                length = abs(HopsSystemVars.Z_DIM / math.sin(math.radians(angle)))
                process_mode = ProcessMode.WITH_ROTATION
            elif TOL.is_negative(angle - 90.0):
                length = abs(HopsSystemVars.Z_DIM / math.sin(math.radians(180 - angle))) + HopsSystemVars.TOOL_RADIUS
                process_mode = ProcessMode.WITH_ROTATION
                lead_in_mode = LeadInOutMode.NONE
            else:
                length = HopsSystemVars.Z_DIM  # avoid numerical issues with sin(90) = 1 and resulting length equal to Z_DIM, which is correct but we set it explicitly for clarity

        else:  # WorkPlane.BACK
            plane = FreePlane(
                x=lap.start_x,
                y=lap.start_y,
                z=0.0,
                tilt_angle=lap.slope + 90.0,
                rotation_angle=lap.inclination + 90.0,
                easy_snap_xy=EasySnapXY.REAR_LEFT,
                easy_snap_z=EasySnapZ.TOP_SIDE,
                offset_z=0.0,
            )
            x = 0.0
            easy_snap_xy = EasySnapXY.DISABLED
            radius_compensation = CompensationMode.RIGHT
            if TOL.is_positive(angle - 90.0):
                length = -abs(HopsSystemVars.Z_DIM / math.sin(math.radians(angle))) - HopsSystemVars.TOOL_RADIUS
                lead_in_factor = str(HopsSystemVars.LEAD_IN_OUT_FACTOR) + "*2"
            elif TOL.is_negative(angle - 90.0):
                length = -abs(HopsSystemVars.Z_DIM / math.sin(math.radians(180 - angle)))
            else:
                length = (
                    -HopsSystemVars.Z_DIM
                )  # avoid numerical issues with sin(90) = 1 and resulting length equal to Z_DIM, which is correct but we set it explicitly for clarity
            process_mode = ProcessMode.NO_CHANGE

        num_passes = max(1, math.ceil(lap.length / tool.diameter))
        tool_offset = lap.length - num_passes * tool.diameter  # this should always be negative or zero, since num_passes is the ceiling of length/diameter
        assert tool_offset <= 0, (
            f"Unexpected positive offset {tool_offset} for lap length {lap.length} and tool diameter {tool.diameter}. "
            "This should not happen since num_passes is calculated as the ceiling of length/diameter."
        )
        sin_angle = math.sin(math.radians(180 - lap.angle))
        step = (lap.length - tool.diameter) / (num_passes - 1) / sin_angle if num_passes > 1 else 0
        if work_plane == WorkPlane.BACK:
            step = -step  # the back face's plane is turned half round: its x axis runs against the part's

        milling_operations = [
            MillingOperation(
                start_point=StartPoint(
                    x=x + round(j * step, 3) + 0.0,
                    y=lap.start_y,
                    z=-lap.depth,
                    radius_compensation=radius_compensation,
                    lead_in_mode=lead_in_mode,
                    lead_in_factor=lead_in_factor,
                    easy_snap_xy=easy_snap_xy,
                    easy_snap_z=EasySnapZ.TOP_EDGE,
                    process_mode=process_mode,
                    # lead_in_factor=str(HopsSystemVars.LEAD_IN_OUT_FACTOR) + "*2",
                ),
                moves=[AngledLine(length=length, angle=angle, z=0.0, corner_radius=0.0, easy_snap_z=EasySnapZ.RELATIVE)],
                end_point=EndPoint(
                    lead_out_mode=LeadInOutMode.LINEAR,
                    # lead_out_factor=str(HopsSystemVars.LEAD_IN_OUT_FACTOR) + "*2"
                ),
            )
            for j in range(num_passes)
        ]

        return [
            HOPSMachining(
                tool=tool,
                work_plane=plane,
                operations=milling_operations,
                comments=[
                    "; ---------------------------------",
                    ";Lap_Pocketing",
                    "; ---------------------------------",
                ],
            )
        ]


def _on_side_face(lap, work_plane, tilt_angle, rotation_angle):
    """Lap.milling's plane for a lap on the front or back face, and its turn from the lap's x axis.

    The top's plane is Rz(rotation)·Rx(tilt) in the face's own axes: x along the part, y across the face
    from its ref edge, the normal out of it. With the face's side up, the front face's y runs up from the
    bottom edge and its normal points to the front; the back face's y runs down from the top edge and its
    normal points to the rear. EBENEF keeps its x axis level, so the plane is turned about its normal until
    it is; the turn, in radians, says by how much.
    """
    tilt, rotation = math.radians(tilt_angle), math.radians(rotation_angle)
    x = Vector(math.cos(rotation), math.sin(rotation), 0.0)
    normal = Vector(math.sin(rotation) * math.sin(tilt), -math.cos(rotation) * math.sin(tilt), math.cos(tilt))

    up = 1.0 if work_plane == WorkPlane.FRONT else -1.0

    def on_part(v):
        return Vector(v.x, -up * v.z, up * v.y)

    x, normal = on_part(x), on_part(normal)
    level = Vector(0.0, 0.0, 1.0).cross(normal)
    if TOL.is_zero(level.length):
        raise ValueError(
            f"Lap on ref side {lap.ref_side_index}: with angle {lap.angle} and inclination {lap.inclination} its "
            f"milling plane lies flat on the {work_plane.name} face, and no EBENEF stands on a face that way."
        )
    level.unitize()
    turn = math.atan2(level.dot(normal.cross(x)), level.dot(x))
    if work_plane == WorkPlane.FRONT:
        origin, snap_xy, snap_z = Point(lap.start_x, 0.0, lap.start_y), EasySnapXY.FRONT_LEFT, EasySnapZ.BOTTOM_SIDE
    else:
        origin, snap_xy, snap_z = Point(lap.start_x, 0.0, -lap.start_y), EasySnapXY.REAR_LEFT, EasySnapZ.TOP_SIDE
    plane = FreePlane.from_frame(Frame(origin, level, normal.cross(level)), easy_snap_xy=snap_xy, easy_snap_z=snap_z)
    plane.tilt_angle, plane.rotation_angle = round(plane.tilt_angle, 3), round(plane.rotation_angle, 3)
    return plane, turn


def _sweep(lap, tilt_angle, rotation_angle, z, far_y, sweep_direction):
    """Where Lap.milling's passes start and end along the lap's x axis.

    In the lap's axes (x along the start edge, y into the start wall, origin on the lap's ref edge), the
    lap's front boundary is where the face's own y is 0 and its back boundary where it is ``lap.width``.
    Both cross the floor (at ``z``) along lines; the passes cover them between the start wall (y 0) and
    the end wall (``far_y``), in the direction of the sweep.
    """
    tilt, rotation = math.radians(tilt_angle), math.radians(rotation_angle)
    # the face's y component of the plane's x axis, y axis and normal
    along_x, along_y, along_z = math.sin(rotation), math.cos(tilt) * math.cos(rotation), -math.cos(rotation) * math.sin(tilt)
    xs = [(face_y - y * along_y - z * along_z) / along_x for face_y in (0.0, lap.width) for y in (0.0, far_y)]
    low, high = min(xs), max(xs)
    return (low, high) if sweep_direction > 0 else (high, low)
