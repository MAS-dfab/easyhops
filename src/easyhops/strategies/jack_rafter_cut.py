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
from ._warnings import warn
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
    def _rotation_angle(jack_rafter_cut: "JackRafterCut", machine_ref_side_index: int) -> float:
        """Compute the EbeneF rotation angle for a JackRafterCut given the machine orientation plane.

        When the JRC and the machine orientation share the same reference plane,
        the natural angle is used.  When they are on opposite long faces (ref_side
        indices 1 and 3), the angle is negated to account for the mirror transform.
        """
        base_angle = jack_rafter_cut.angle if jack_rafter_cut.orientation == "start" else 180 - jack_rafter_cut.angle
        jrc_rsi = jack_rafter_cut.ref_side_index
        if jrc_rsi == machine_ref_side_index:
            return base_angle
        elif {jrc_rsi, machine_ref_side_index} == {1, 3}:
            return -base_angle
        else:
            raise NotImplementedError(f"JRC ref_side_index={jrc_rsi} with machine_ref_side_index={machine_ref_side_index} is not yet supported.")

    @staticmethod
    @work_planes(WorkPlane.TOP, reference_on_top=_referenced_on)
    def sawing(
        jack_rafter_cut: "JackRafterCut",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
        depth: Optional[float] = None,
        min_depth: Optional[float] = None,
    ) -> "List[HOPSMachining]":
        """Create HOPSMachining instances for a sawing operation derived from a JackRafterCut processing.

        The saw cuts from the top side, so a cut referenced on another long side is first referenced on it.
        A cut the blade can't reach the bottom of is sawn as deep as it goes, with a `MachiningWarning`
        ``"partial_cut"`` saying how far short it stops.

        Parameters:
        -----------
        jack_rafter_cut : JackRafterCut
            The JackRafterCut processing containing the geometric information
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).
        tool : MachiningTool, optional
            The saw blade; defaults to SaegeD350.
        depth : float, optional
            How deep to saw below the top side (mm, measured square to it), as one half of a cut split
            across a flip is; default the whole section and a blade width more.
        min_depth : float, optional
            How deep the cut must reach, when sawing to ``depth`` is more than needed (a half of a split
            cut must reach the middle); it warns only when the saw falls short of this. Default ``depth``.

        Returns:
        --------
        List[HOPSMachining]
            One or more HOPSMachining instances representing this sawing operation
        """
        from ..hop_job import HOPSMachining

        tool = tool or SaegeD350()
        tool_max_depth = tool.max_depth

        # the blade's depth, along its tilt: through the section and a blade width more, or as deep as asked
        sine = math.sin(math.radians(jack_rafter_cut.inclination))
        through = depth is None
        must = HopsSystemVars.Z_DIM if through else (depth if min_depth is None else min_depth)
        depth = HopsSystemVars.Z_DIM / sine + tool.width if through else depth / sine
        if must / sine > tool_max_depth + TOL.absolute:
            short = must - tool_max_depth * sine
            if through:
                target, remedy = "the far side", "Accept the partial cut, or split it across the flip."
            else:
                target, remedy = f"the {must:.1f} mm it must reach", "Accept the partial cut."
            warn(
                "partial_cut",
                f"JackRafterCut sawing needs {must / sine:.1f} mm of blade; the saw reaches {tool_max_depth:.0f} mm, so the cut "
                f"stops {short:.1f} mm short of {target}. {remedy}",
            )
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
    def milling(
        jack_rafter_cut: "JackRafterCut",
        machine_ref_side_index: int = None,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining instance for a contour milling operation derived from a JackRafterCut.

        Uses the same sx/angle derivation as sawing(), but produces a FreePlane +
        MillingOperation (SP/G01/EP) instead of a SAEGEN command.

        Parameters:
        -----------
        jack_rafter_cut : JackRafterCut
            The JackRafterCut processing containing the geometric information
        tool : Optional[MachiningTool]
            The tool to use. Defaults to BirdsmouthW41 (WZF504).

        Returns:
        --------
        List[HOPSMachining]
            A single HOPSMachining instance representing this milling operation
        """
        from ..hop_job import HOPSMachining

        if jack_rafter_cut.ref_side_index != 3:
            raise NotImplementedError(f"Unsupported ref_side_index {jack_rafter_cut.ref_side_index} for JackRafterCut milling. Expected 3.")

        tool = tool or BirdsmouthW41()

        sx = jack_rafter_cut.start_x
        sy = jack_rafter_cut.start_y
        sz = jack_rafter_cut.start_depth
        angle = jack_rafter_cut.angle if jack_rafter_cut.orientation == "start" else 180 - jack_rafter_cut.angle

        easy_snap_xy_sp = EasySnapXY.REAR_RIGHT if angle >= 90 else EasySnapXY.REAR_LEFT
        easy_snap_xy_g01 = EasySnapXY.FRONT_RIGHT if angle >= 90 else EasySnapXY.FRONT_LEFT

        work_plane = FreePlane(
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
                work_plane=work_plane,
                operations=[milling_operation],
                comments=["; ---------------------------------", ";JackRafterCut_Milling", "; ---------------------------------"],
            )
        ]

    @staticmethod
    def open_pocket(
        jack_rafter_cut: "JackRafterCut",
        machine_ref_side_index: int = None,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining instance for an open pocket roughing operation.

        Produces three passes (WZF + 3× EbeneF/CALL OpenPocket) that rough out the
        angled cut face.

        Parameters:
        -----------
        jack_rafter_cut : JackRafterCut
            The JackRafterCut processing containing the geometric information
        tool : Optional[MachiningTool]
            The tool to use. Defaults to BirdsmouthW41 (WZF504).

        Returns:
        --------
        List[HOPSMachining]
            A single HOPSMachining instance with three OpenPocketOperation passes
        """
        from ..hop_job import HOPSMachining

        if jack_rafter_cut.ref_side_index != 3:
            raise NotImplementedError(f"Unsupported ref_side_index {jack_rafter_cut.ref_side_index} for JackRafterCut open pocket. Expected 3.")

        tool = tool or BirdsmouthW41()

        sx = jack_rafter_cut.start_x
        angle = jack_rafter_cut.angle if jack_rafter_cut.orientation == "start" else 180 - jack_rafter_cut.angle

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
    def contour_pocket(
        jack_rafter_cut: "JackRafterCut",
        machine_ref_side_index: int,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining for a contour-buffer pocket roughing of a JackRafterCut.

        Produces a single EbeneF + KB/KG01×4/KG01ZuKB + CALL _ExecutePocket_V5 block.

        Parameters:
        -----------
        jack_rafter_cut : JackRafterCut
            The JackRafterCut processing.
        machine_ref_side_index : int
            ref_side_index of the processing that defines the machine orientation.
        tool : Optional[MachiningTool]
            Defaults to CastorD61 (WZF503).

        Returns:
        --------
        List[HOPSMachining]
            A single HOPSMachining with one ContourPocketOperation.
        """
        from ..hop_job import HOPSMachining

        if jack_rafter_cut.ref_side_index != machine_ref_side_index:
            raise NotImplementedError(
                f"JackRafterCut contour pocketing currently only supports when the JRC ref_side_index matches the machine_ref_side_index. Got JRC ref_side_index={jack_rafter_cut.ref_side_index} and machine_ref_side_index={machine_ref_side_index}."  # noqa: E501
            )

        tool = tool or CastorD61()
        rotation_angle = JackRafterCutStrategies._rotation_angle(jack_rafter_cut, machine_ref_side_index)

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
