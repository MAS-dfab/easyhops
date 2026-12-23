from __future__ import annotations

import math
from typing import TYPE_CHECKING
from typing import List
from typing import Optional
from typing import Tuple

from compas.tolerance import TOL

from ..contour_commands import CloseContour
from ..contour_commands import ContourLine
from ..contour_commands import ContourLineAngle
from ..contour_commands import ContourStart
from ..hop_core import EasySnapXY
from ..hop_core import EasySnapZ
from ..hop_core import HopsSystemVars
from ..machining_commands import G01
from ..machining_commands import CompensationMode
from ..machining_commands import EndPoint
from ..machining_commands import LeadInOutMode
from ..machining_commands import MillingContour
from ..machining_commands import MillingContourStart
from ..machining_commands import MillingOperation
from ..machining_commands import StartPoint
from ..tool_library import CastorD61
from ..tool_library import MachiningTool
from ..work_planes import FreePlane
from ..work_planes import WorkPlane
from ._work_planes import work_planes
from .geometry import double_cut_face_lengths

if TYPE_CHECKING:
    from compas_timber.fabrication import DoubleCut

    from ..hop_job import HOPSMachining


def _referenced_on(double_cut: "DoubleCut", ref_side_index: int, face_width: float, depth: float) -> "DoubleCut":
    """The same cut, referenced on the long side ``ref_side_index`` instead of its own.

    ``face_width`` and ``depth`` are the section's dimensions seen from the cut's own side. In a side's
    frame (x along the beam, y across the face, z out of it) face i's normal is
    ``(±sin(angle_i) sin(inclination_i), -cos(angle_i) sin(inclination_i), cos(inclination_i))``, + for the
    start, and both faces pass through the start point ``(start_x, start_y, 0)``. Each quarter turn takes a
    point ``(x, y, z)`` to ``(x, z + depth, -y)`` in the next side's frame. The new start point is where
    the ridge, the faces' intersection, meets the new side. Angles and inclinations follow as compas_timber
    measures them, and the faces are numbered as BTLx numbers them, angle_1 below angle_2: a quarter turn
    can swap them.

    Raises:
    -------
    ValueError
        If the ridge does not meet the new side within its width: the cut cannot be referenced there.
    """
    sign = 1.0 if double_cut.orientation == "start" else -1.0
    normals = []
    for angle, inclination in ((double_cut.angle_1, double_cut.inclination_1), (double_cut.angle_2, double_cut.inclination_2)):
        a, i = math.radians(angle), math.radians(inclination)
        normals.append((sign * math.sin(a) * math.sin(i), -math.cos(a) * math.sin(i), math.cos(i)))
    point = (double_cut.start_x, double_cut.start_y, 0.0)
    for _ in range((ref_side_index - double_cut.ref_side_index) % 4):
        normals = [(n[0], n[2], -n[1]) for n in normals]
        point = (point[0], point[2] + depth, -point[1])
        face_width, depth = depth, face_width

    (ax, ay, az), (bx, by, bz) = normals
    ridge = (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)
    t = -point[2] / ridge[2] if not TOL.is_zero(ridge[2]) else None
    start_y = point[1] + t * ridge[1] if t is not None else None
    if start_y is None or not -TOL.absolute <= start_y <= face_width + TOL.absolute:
        raise ValueError(f"DoubleCut on ref side {double_cut.ref_side_index} cannot be referenced on ref side {ref_side_index}: its ridge does not meet that side.")
    start_x = point[0] + t * ridge[0]

    faces = []
    for nx, ny, nz in normals:
        vx, vy = -ny, nx  # the face's trace on the side, z x normal, turned to point across the face
        if vy < 0:
            vx, vy = -vx, -vy
        angle = math.degrees(math.atan2(vy, vx))
        faces.append((round(angle if sign > 0 else 180.0 - angle, 9), round(math.degrees(math.acos(max(-1.0, min(1.0, nz)))), 9)))
    (angle_1, inclination_1), (angle_2, inclination_2) = sorted(faces, key=lambda face: face[0])
    # rounded far below the machine's resolution, as the jack rafter cut's referencing is
    return type(double_cut)(double_cut.orientation, round(start_x, 9), round(start_y, 9), angle_1, inclination_1, angle_2, inclination_2, ref_side_index=ref_side_index)


class DoubleCutStrategies:
    @staticmethod
    def _ridge_geometry(double_cut: "DoubleCut", first_cut: bool) -> "tuple[float, float]":
        """Ridge-line angle (deg, against the milled plane's own edge) and length (mm).

        Computed live from angle_1/inclination_1/angle_2/inclination_2/orientation/start_x/start_y
        plus the beam cross-section (HopsSystemVars.X_DIM/Y_DIM/Z_DIM, auto-seeded by HOPSJob),
        instead of trusting double_cut.user_attributes["ridge_angle_1"/"_2"/"ridge_length"], which
        can go stale relative to the exported angle/inclination values.
        """
        # Raw ridge direction is orientation-independent: each cutting plane's normal for
        # orientation="end" is the exact negation of the "start" normal from the same raw
        # angle/inclination, so the two negations cancel in the n2 x n1 cross product.
        a1, i1 = math.radians(double_cut.angle_1), math.radians(double_cut.inclination_1)
        a2, i2 = math.radians(double_cut.angle_2), math.radians(double_cut.inclination_2)
        dx = math.sin(i1) * math.cos(i2) * math.cos(a1) - math.cos(i1) * math.sin(i2) * math.cos(a2)
        dy = math.sin(i1) * math.cos(i2) * math.sin(a1) - math.cos(i1) * math.sin(i2) * math.sin(a2)
        dz = math.sin(i1) * math.sin(i2) * math.sin(a1 - a2)
        norm = math.sqrt(dx**2 + dy**2 + dz**2)
        ux, uy, uz = dx / norm, dy / norm, dz / norm

        # True 3D ridge direction, for the length ray-cast: orientation="end" flips only the x
        # component (verified against ground-truth plane-intersection geometry).
        true_ux, true_uy, true_uz = (-ux, uy, uz) if double_cut.orientation == "end" else (ux, uy, uz)

        # Milling-direction angle, for WINKEL: "end" cuts approach from the other side of the
        # beam, which needs the full vector negated (angle supplement) - verified against a
        # reference machining file, not the same convention as the true direction above.
        angle_ux, angle_uy = (-ux, -uy) if double_cut.orientation == "end" else (ux, uy)
        edge_angle = a1 if first_cut else a2
        dot = max(-1.0, min(1.0, angle_ux * math.cos(edge_angle) + angle_uy * math.sin(edge_angle)))
        ridge_angle = math.degrees(math.acos(dot))

        # Ridge ray (start_x, start_y, 0) + t*(true_ux, true_uy, true_uz) — length to beam exit.
        face_length, face_width, face_depth = HopsSystemVars.X_DIM.numeric, HopsSystemVars.Y_DIM.numeric, HopsSystemVars.Z_DIM.numeric
        candidates = []
        if true_uz != 0.0:
            t = -face_depth / true_uz
            if t > 0:
                candidates.append(t)
        if true_uy != 0.0:
            for y_face in (0.0, face_width):
                t = (y_face - double_cut.start_y) / true_uy
                if t > 0:
                    candidates.append(t)
        if true_ux != 0.0:
            for x_face in (0.0, face_length):
                t = (x_face - double_cut.start_x) / true_ux
                if t > 0:
                    candidates.append(t)
        ridge_length = min(candidates) if candidates else 0.0

        return ridge_angle, ridge_length

    @staticmethod
    @work_planes(WorkPlane.TOP, reference_on_top=_referenced_on)
    def pocketing(
        double_cut: "DoubleCut",
        work_plane: WorkPlane,
        first_cut: Optional[bool] = None,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining for a DoubleCut pocket operation.

        Produces a single EbeneF + KB / KG01 / _KWGerade_V5 / KG01 / KG01ZuKB
        + CALL _ExecutePocket_ETH block — mirroring the hand-written hop files.

        The pocket is milled from the top side, so a cut referenced on another long side is first referenced
        on it; a cut whose ridge does not reach the top side is refused. Faces are numbered as on the side
        facing up, which can swap them.

        Parameters:
        -----------
        double_cut : DoubleCut
            The DoubleCut processing containing the geometric information.
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).
        first_cut : bool, optional
            True = first cut face (angle_1/inclination_1), False = second (angle_2/inclination_2).
            Defaults to None, which picks whichever face has the larger inclination
            (inclination_1 > inclination_2) — the steeper face is milled, keeping the spindle
            approaching from the top and avoiding an undercut. Pass True/False to override.
        tool : MachiningTool, optional
            Defaults to CastorD61 (WZF503).

        Returns:
        --------
        List[HOPSMachining]
            A single HOPSMachining instance.
        """
        from ..hop_job import HOPSMachining

        if first_cut is None:
            first_cut = double_cut.inclination_1 > double_cut.inclination_2

        tool = tool or CastorD61()
        tool_max_depth = tool.max_depth / 5

        # get the angle and inclination for the specified cut
        angle, inclination = (double_cut.angle_1, double_cut.inclination_1) if first_cut else (double_cut.angle_2, double_cut.inclination_2)
        angle = 0.0 if angle == 0.1 else angle  # BTLx export hack for 90-degree cuts
        # get the ridge geometry (angle and length) for the specified cut
        ridge_angle, ridge_length = DoubleCutStrategies._ridge_geometry(double_cut, first_cut)

        rotation_angle = 180 + angle if double_cut.orientation == "start" else 180 - angle
        inclination = 180 - inclination

        # Auto-calculate passes: how many tool.max_depth increments are needed to reach the full depth
        depth = math.sin(math.radians(inclination)) * double_cut.start_y
        n_passes = max(1, math.ceil(depth / tool_max_depth))  # hack since the depth is calculated without considering any roughing cuts.

        free_plane = FreePlane(
            x=double_cut.start_x,
            y=double_cut.start_y,
            z=0.0,
            rotation_angle=rotation_angle,
            tilt_angle=inclination,
            easy_snap_xy=EasySnapXY.FRONT_LEFT,
            easy_snap_z=EasySnapZ.TOP_SIDE,
            offset_z=0.0,
        )

        contour_name = str(double_cut.guid)[:4]  # use first 4 chars of the guid as a short identifier for the contour name
        # orientation="end" mirrors which side the contour is built on, on top of first_cut.
        right_side = first_cut != (double_cut.orientation == "end")
        corner_offset = HopsSystemVars.TOOL_RADIUS / math.sin(math.radians(ridge_angle))
        if right_side:
            contours = [
                ContourStart(contour_name, x=corner_offset, easy_snap_xy=EasySnapXY.DISABLED),
                ContourLineAngle(name="ridge_line", length=-(ridge_length + HopsSystemVars.TOOL_RADIUS), angle=ridge_angle),
                ContourLine("bottom_corner", easy_snap_xy=EasySnapXY.FRONT_RIGHT),
                ContourLine("top_corner", easy_snap_xy=EasySnapXY.REAR_RIGHT),
                CloseContour(),
            ]

        else:
            contours = [
                ContourStart(contour_name, x=-corner_offset, easy_snap_xy=EasySnapXY.DISABLED),
                ContourLineAngle(name="ridge_line", length=-(ridge_length + HopsSystemVars.TOOL_RADIUS), angle=ridge_angle),
                ContourLine("bottom_corner", easy_snap_xy=EasySnapXY.FRONT_LEFT),
                ContourLine("top_corner", easy_snap_xy=EasySnapXY.REAR_LEFT),
                CloseContour(),
            ]

        # If start_y already reaches past the tool-radius offset of the ridge-line start point,
        # the far ("top_corner") point falls on the wrong side and is redundant - drop it.
        corner_threshold = corner_offset if right_side else HopsSystemVars.Y_DIM.numeric - corner_offset
        if double_cut.start_y > corner_threshold:
            contours.pop(-2)  # drop the "top_corner" contour line

        milling_contours = [
            MillingOperation(
                start_point=MillingContourStart(z=tool_max_depth * j, radius_compensation=CompensationMode.CENTER, easy_snap_z=EasySnapZ.TOP_EDGE),
                moves=[MillingContour(contour_name=contour_name)],
                end_point=EndPoint(lead_out_mode=LeadInOutMode.NONE),
            )
            for j in reversed(range(n_passes))
        ]

        machining = HOPSMachining(
            tool=tool,
            work_plane=free_plane,
            operations=contours + milling_contours,
            comments=["; ---------------------------------", ";DoubleCut_Pocketing", "; ---------------------------------"],
        )
        return [machining]

    @staticmethod
    @work_planes(WorkPlane.TOP, reference_on_top=_referenced_on)
    def milling(
        double_cut: "DoubleCut",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
        first_cut: bool = True,
        engagement_ratio: float = 0.5,
        avoid_splintering: bool = False,
        step_depth: Optional[float] = None,
        face_lengths: Optional[Tuple[float, float]] = None,
    ) -> "List[HOPSMachining]":
        """Create HOPSMachining instances for a milling operation derived from a DoubleCut processing.

        When the required riser depth exceeds the tool's max depth, multiple passes are generated,
        each as a separate HOPSMachining with an incrementally deeper work plane offset.
        An additional area-based constraint ensures the triangular step cross-section never exceeds
        engagement_ratio of the tool's rectangular chip area (diameter x max_depth) per pass.

        The face is milled from the top side, so a cut referenced on another long side is first referenced
        on it; a cut whose ridge does not reach the top side is refused. Faces are numbered as on the side
        facing up, which can swap them.

        Parameters:
        -----------
        double_cut : DoubleCut
            The DoubleCut processing containing the geometric information
        machine_ref_side_index : int
            The long side facing up on the machine (0-3).
        tool : MachiningTool, optional
            The machining tool to use; defaults to CastorD61
        first_cut : bool
            In case of 90 degree cuts, determines whether this is the first cut (True) or second cut (False)
        engagement_ratio : float
            Maximum fraction of the tool's chip area per pass. Defaults to 0.5.
        avoid_splintering : bool
            When True, a scoring pre-pass is added before the main passes at the final (deepest)
            Z-level. The pre-pass approaches from the exit edge in the opposite direction and
            bites in by one tool radius (_WZR), severing wood fibers before the main cut.
            Defaults to False.
        step_depth : float, optional
            Depth of the step (mm) along the beam axis. It belongs to the joint, not to the DoubleCut
            parameters; the two face lengths follow from it as ``step_depth / |cos(angle_i)|``.
        face_lengths : tuple of float, optional
            The two face lengths (mm, face 1 then face 2) on the side facing up, given directly.
            Needed when a face runs across the beam (angle 90), where no step depth determines it.
            Takes precedence over ``step_depth``.

        Returns:
        --------
        List[HOPSMachining]
            One or more HOPSMachining instances representing this milling operation
        """
        from ..hop_job import HOPSMachining

        tool = tool or CastorD61()

        if double_cut.angle_1 == 0.1:
            first_cut = True  # hack to determine first vs second cut in the case of 90 degree cuts, since the angle is not correctly exported from BTLx (0.1 instead of 0.0)

        if face_lengths is None:
            if step_depth is None:
                raise ValueError("DoubleCut milling needs the step depth or the two face lengths: neither is a DoubleCut parameter.")
            face_lengths = double_cut_face_lengths(double_cut, step_depth)
        face_1, face_2 = face_lengths

        # tread: the milled face; riser: the other face, which sets the depth passes
        if first_cut:
            angle = double_cut.angle_1
            inclination = double_cut.inclination_1
            riser_length, tread_length = face_2, face_1
            radius_compensation = CompensationMode.RIGHT if double_cut.orientation == "end" else CompensationMode.LEFT
        else:
            angle = double_cut.angle_2
            inclination = double_cut.inclination_2
            riser_length, tread_length = face_1, face_2
            radius_compensation = CompensationMode.RIGHT if double_cut.orientation == "start" else CompensationMode.LEFT

        angle = 0.0 if angle == 0.1 else angle  # NOTE: hack in BTLx export to avoid issues with 90 degree cuts

        step_area = 0.5 * riser_length * tread_length
        tool_area = tool.diameter * tool.max_depth
        n_z_passes = max(
            max(1, math.ceil(riser_length / tool.max_depth)),
            max(1, math.ceil(step_area / (engagement_ratio * tool_area))) if tool_area > 0 else 1,
        )
        depth_per_z_pass = riser_length / n_z_passes

        n_x_passes = max(1, math.ceil(tread_length / tool.diameter))
        x_step = tread_length / n_x_passes

        rotation_angle = 180 + angle if double_cut.orientation == "start" else 180 - angle

        x_sign = 1 if radius_compensation == CompensationMode.LEFT else -1
        pre_pass_compensation = CompensationMode.RIGHT if radius_compensation == CompensationMode.LEFT else CompensationMode.LEFT

        # add a pre-pass to score the wood fibers and reduce splintering on the final pass, if requested
        pre_pass_operation = MillingOperation(
            start_point=StartPoint(
                x=0.0,
                y=-HopsSystemVars.Z_DIM,
                radius_compensation=pre_pass_compensation,
                lead_in_mode=LeadInOutMode.LINEAR,
                lead_in_factor="_ANF*2/3",
                easy_snap_z=EasySnapZ.TOP_EDGE,
            ),
            moves=[G01(x=0.0, y=HopsSystemVars.TOOL_RADIUS, z=0.0, easy_snap_xy=EasySnapXY.RELATIVE)],
            end_point=EndPoint(lead_out_mode=LeadInOutMode.LATERAL),
        )

        milling_operations = [
            MillingOperation(
                start_point=StartPoint(
                    x=x_sign * x_step * (n_x_passes - 1 - j),
                    radius_compensation=radius_compensation,
                    lead_in_mode=LeadInOutMode.LINEAR,
                    easy_snap_z=EasySnapZ.TOP_EDGE,
                ),
                moves=[G01(x=0.0, y="-_RZ", z=0.0, easy_snap_xy=EasySnapXY.RELATIVE)],
                end_point=EndPoint(lead_out_mode=LeadInOutMode.NONE),
            )
            for j in range(n_x_passes)
        ]

        n_passes = n_z_passes
        result = []
        for i in range(n_passes):
            comment_label = f"DoubleCut_Milling (Pass {i + 1}/{n_passes})" if n_passes > 1 else "DoubleCut_Milling"
            comment = "\n".join(["; ---------------------------------", f";{comment_label}", "; ---------------------------------"])
            free_plane = FreePlane(
                x=double_cut.start_x,
                y=double_cut.start_y,
                z=0.0,
                rotation_angle=rotation_angle,
                tilt_angle=inclination,
                easy_snap_xy=EasySnapXY.FRONT_LEFT,
                easy_snap_z=EasySnapZ.RELATIVE,
                offset_z=depth_per_z_pass * (n_passes - 1 - i),
            )
            is_final_pass = i == n_passes - 1
            operations = [pre_pass_operation] + milling_operations if (avoid_splintering and is_final_pass) else milling_operations
            result.append(HOPSMachining(tool=tool, work_plane=free_plane, operations=operations, comments=[comment]))
        return result
