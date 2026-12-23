from __future__ import annotations

import math
from typing import TYPE_CHECKING
from typing import List
from typing import Optional

from compas.tolerance import TOL

from ..hop_core import EasySnapXY
from ..hop_core import EasySnapZ
from ..hop_core import HopsSystemVars
from ..machining_commands import G01
from ..machining_commands import CompensationMode
from ..machining_commands import ContourPocketOperation
from ..machining_commands import EndPoint
from ..machining_commands import LeadInOutMode
from ..machining_commands import MillingOperation
from ..machining_commands import OpenPocketOperation
from ..machining_commands import SawingFreeOperation
from ..machining_commands import StartPoint
from ..tool_library import BirdsmouthW41
from ..tool_library import CastorD61
from ..tool_library import MachiningTool
from ..tool_library import SaegeD350
from ..work_planes import FreePlane
from ..work_planes import WorkPlane
from ._work_planes import work_planes

if TYPE_CHECKING:
    from compas_timber.fabrication import JackRafterCut

    from ..hop_job import HOPSMachining


def _referenced_on(jack_rafter_cut: "JackRafterCut", ref_side_index: int, face_width: float, depth: float) -> "JackRafterCut":
    """The same cut, referenced on the long side ``ref_side_index`` instead of its own.

    ``face_width`` and ``depth`` are the section's dimensions seen from the cut's own side. In a side's
    frame (x along the beam, y across the face, z out of it) the cut's normal is
    ``(±sin(inclination) sin(angle), sin(inclination) cos(angle), -cos(inclination))``, + for the end,
    through the start point ``(start_x, start_y, -start_depth)``. Each quarter turn takes a point
    ``(x, y, z)`` to ``(x, z + depth, -y)`` in the next side's frame. The new cut starts on that side's
    reference edge, as compas_timber references it: start_y and start_depth 0.
    """
    sign = 1.0 if jack_rafter_cut.orientation == "end" else -1.0
    angle, inclination = math.radians(jack_rafter_cut.angle), math.radians(jack_rafter_cut.inclination)
    normal = (sign * math.sin(inclination) * math.sin(angle), math.sin(inclination) * math.cos(angle), -math.cos(inclination))
    point = (jack_rafter_cut.start_x, jack_rafter_cut.start_y, -jack_rafter_cut.start_depth)
    for _ in range((ref_side_index - jack_rafter_cut.ref_side_index) % 4):
        normal = (normal[0], normal[2], -normal[1])
        point = (point[0], point[2] + depth, -point[1])
        face_width, depth = depth, face_width

    start_x = point[0] + (normal[1] * point[1] + normal[2] * point[2]) / normal[0]
    angle = math.degrees(math.atan2(sign * normal[0], normal[1]))
    inclination = math.degrees(math.acos(max(-1.0, min(1.0, -normal[2]))))
    # rounded far below the machine's resolution, so a square cut stays exactly square
    return type(jack_rafter_cut)(
        jack_rafter_cut.orientation, round(start_x, 9), 0.0, 0.0, round(angle, 9), round(inclination, 9), ref_side_index=ref_side_index
    )


class JackRafterCutStrategies:
    @staticmethod
    def _rotation_angle(jack_rafter_cut: "JackRafterCut") -> float:
        """The cut's angle on the top side, measured from the beam's start: ``angle`` at the start, ``180 - angle`` at the end."""
        return jack_rafter_cut.angle if jack_rafter_cut.orientation == "start" else 180 - jack_rafter_cut.angle

    @staticmethod
    def _vertical_face_only(jack_rafter_cut: "JackRafterCut", strategy: str) -> None:
        """Refuse a cut whose face is not vertical on the top side: ``strategy`` mills a vertical face only."""
        if not TOL.is_close(jack_rafter_cut.inclination, 90.0):
            raise ValueError(
                f"JackRafterCut {strategy} mills a vertical face only; this cut is inclined {jack_rafter_cut.inclination:.3f} degrees on ref side "
                f"{jack_rafter_cut.ref_side_index}, the side facing up."
            )

    @staticmethod
    @work_planes(WorkPlane.TOP, reference_on_top=_referenced_on)
    def sawing(jack_rafter_cut: "JackRafterCut", work_plane: WorkPlane, tool: Optional[MachiningTool] = None) -> "List[HOPSMachining]":
        """Create HOPSMachining instances for a sawing operation derived from a JackRafterCut processing.

        The saw cuts from the top side, so a cut referenced on another long side is first referenced on it.

        Parameters:
        -----------
        jack_rafter_cut : JackRafterCut
            The JackRafterCut processing containing the geometric information
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).
        tool : MachiningTool, optional
            The saw blade; defaults to SaegeD350.

        Returns:
        --------
        List[HOPSMachining]
            One or more HOPSMachining instances representing this sawing operation
        """
        from ..hop_job import HOPSMachining

        tool = tool or SaegeD350()
        tool_max_depth = tool.max_depth

        depth = HopsSystemVars.Z_DIM / math.sin(math.radians(jack_rafter_cut.inclination)) + tool.width
        dx = HopsSystemVars.Y_DIM / math.tan(math.radians(jack_rafter_cut.angle))

        # ex/ey derived directly from dx and Y_DIM (algebraically equivalent to the
        # macro's own EX/EY:=SX/SY+COS/SIN(angle)*length formula, without the
        # intermediate angle/length/sin() computation).
        if jack_rafter_cut.orientation == "start":
            sx = jack_rafter_cut.start_x + dx
            ex = jack_rafter_cut.start_x
            easy_snap_xy = EasySnapXY.REAR_LEFT
        else:
            sx = jack_rafter_cut.start_x
            ex = sx - dx
            easy_snap_xy = EasySnapXY.FRONT_LEFT

        sy = jack_rafter_cut.start_y
        sz = jack_rafter_cut.start_depth
        ey = sy + HopsSystemVars.Y_DIM
        radius_compensation = CompensationMode.RIGHT
        tilt_angle = 90 - jack_rafter_cut.inclination  # this needs to be always negative for a 5-axis sawing operation
        if TOL.is_positive(tilt_angle):
            tilt_angle = -tilt_angle
            sx, ex = ex, sx
            sy, ey = ey, sy
            radius_compensation = CompensationMode.LEFT

        sawing_operation = SawingFreeOperation(
            sx=sx,
            sy=sy,
            sz=sz,
            ex=ex,
            ey=ey,
            ez=-min(tool_max_depth, depth),
            radius_compensation=radius_compensation,
            tilt_angle=tilt_angle,
            easy_snap_xy_start=easy_snap_xy,
            easy_snap_xy_end=easy_snap_xy,
            easy_snap_z=EasySnapZ.TOP_SIDE,
        )

        return [
            HOPSMachining(
                tool=tool,
                work_plane=work_plane,
                operations=[sawing_operation],
                comments=["; ---------------------------------", ";JackRafterCut_Sawing", "; ---------------------------------"],
            )
        ]

    @staticmethod
    @work_planes(WorkPlane.TOP, reference_on_top=_referenced_on)
    def milling(
        jack_rafter_cut: "JackRafterCut",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining instance for a contour milling operation derived from a JackRafterCut.

        Uses the same sx/angle derivation as sawing(), but produces a FreePlane +
        MillingOperation (SP/G01/EP) instead of a SAEGEN command.

        The tool mills down from the top side along a vertical face, so a cut referenced on another long side
        is first referenced on it, and a cut whose face is not vertical there (inclination other than 90) is
        refused.

        Parameters:
        -----------
        jack_rafter_cut : JackRafterCut
            The JackRafterCut processing containing the geometric information
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).
        tool : Optional[MachiningTool]
            The tool to use. Defaults to BirdsmouthW41 (WZF504).

        Returns:
        --------
        List[HOPSMachining]
            A single HOPSMachining instance representing this milling operation
        """
        from ..hop_job import HOPSMachining

        JackRafterCutStrategies._vertical_face_only(jack_rafter_cut, "milling")
        tool = tool or BirdsmouthW41()

        sx = jack_rafter_cut.start_x
        sy = jack_rafter_cut.start_y
        sz = jack_rafter_cut.start_depth
        angle = JackRafterCutStrategies._rotation_angle(jack_rafter_cut)

        easy_snap_xy_sp = EasySnapXY.REAR_RIGHT if angle >= 90 else EasySnapXY.REAR_LEFT
        easy_snap_xy_g01 = EasySnapXY.FRONT_RIGHT if angle >= 90 else EasySnapXY.FRONT_LEFT

        free_plane = FreePlane(
            x=sx,
            y=sy,
            z=sz,
            tilt_angle=90,
            rotation_angle=angle,
            easy_snap_xy=EasySnapXY.FRONT_LEFT,
            easy_snap_z=EasySnapZ.RELATIVE,
            offset_z=0.0,
        )

        milling_operation = MillingOperation(
            start_point=StartPoint(
                radius_compensation=CompensationMode.CENTER,
                lead_in_mode=LeadInOutMode.LINEAR,
                easy_snap_xy=easy_snap_xy_sp,
                easy_snap_z=EasySnapZ.TOP_EDGE,
                start_correction_above=False,
                distance_to_view=0.5,
            ),
            moves=[G01(x=0.0, y=0.0, z=0.0, easy_snap_xy=easy_snap_xy_g01)],
            end_point=EndPoint(),
        )

        return [
            HOPSMachining(
                tool=tool,
                work_plane=free_plane,
                operations=[milling_operation],
                comments=["; ---------------------------------", ";JackRafterCut_Milling", "; ---------------------------------"],
            )
        ]

    @staticmethod
    @work_planes(WorkPlane.TOP, reference_on_top=_referenced_on)
    def open_pocket(
        jack_rafter_cut: "JackRafterCut",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining instance for an open pocket roughing operation.

        Produces three passes (WZF + 3× EbeneF/CALL OpenPocket) that rough out the
        angled cut face.

        The pocket goes straight down from the top side, so a cut referenced on another long side is first
        referenced on it, and a cut whose face is not vertical there (inclination other than 90) is refused.

        Parameters:
        -----------
        jack_rafter_cut : JackRafterCut
            The JackRafterCut processing containing the geometric information
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).
        tool : Optional[MachiningTool]
            The tool to use. Defaults to BirdsmouthW41 (WZF504).

        Returns:
        --------
        List[HOPSMachining]
            A single HOPSMachining instance with three OpenPocketOperation passes
        """
        from ..hop_job import HOPSMachining

        JackRafterCutStrategies._vertical_face_only(jack_rafter_cut, "open pocket")
        tool = tool or BirdsmouthW41()

        sx = jack_rafter_cut.start_x
        angle = JackRafterCutStrategies._rotation_angle(jack_rafter_cut)

        corner = 2 if angle < 90 else 0
        length = f"_RY/SIN({angle})"
        width = f"ABS(_RY*SIN(90-{angle}))"

        operations = [
            OpenPocketOperation(
                sx=sx,
                rotation_angle=angle,
                z_expr=f"_RZ*{i}/3",
                corner=corner,
                length=length,
                width=width,
            )
            for i in range(1, 4)
        ]

        return [
            HOPSMachining(
                tool=tool,
                work_plane=None,
                operations=operations,
                comments=["; ---------------------------------", ";JackRafterCut_OpenPocket", "; ---------------------------------"],
            )
        ]

    @staticmethod
    @work_planes(WorkPlane.TOP, reference_on_top=_referenced_on)
    def contour_pocket(
        jack_rafter_cut: "JackRafterCut",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining for a contour-buffer pocket roughing of a JackRafterCut.

        Produces a single EbeneF + KB/KG01×4/KG01ZuKB + CALL _ExecutePocket_V5 block.

        The pocket is milled from the top side, so a cut referenced on another long side is first referenced
        on it.

        Parameters:
        -----------
        jack_rafter_cut : JackRafterCut
            The JackRafterCut processing.
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).
        tool : Optional[MachiningTool]
            Defaults to CastorD61 (WZF503).

        Returns:
        --------
        List[HOPSMachining]
            A single HOPSMachining with one ContourPocketOperation.
        """
        from ..hop_job import HOPSMachining

        tool = tool or CastorD61()
        rotation_angle = JackRafterCutStrategies._rotation_angle(jack_rafter_cut)

        operation = ContourPocketOperation(
            sx=jack_rafter_cut.start_x,
            sy=jack_rafter_cut.start_y,
            sz=jack_rafter_cut.start_depth,
            tilt_angle=jack_rafter_cut.inclination,
            rotation_angle=rotation_angle,
            easy_snap_xy=EasySnapXY.REAR_LEFT,
        )

        return [
            HOPSMachining(
                tool=tool,
                work_plane=None,
                operations=[operation],
                comments=["; ---------------------------------", ";JackRafterCut_ContourPocket", "; ---------------------------------"],
            )
        ]
