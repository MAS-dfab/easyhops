from __future__ import annotations

import math
from typing import TYPE_CHECKING
from typing import List
from typing import Optional

from compas.tolerance import TOL

from ..hop_core import EasySnapXY
from ..hop_core import EasySnapZ
from ..machining_commands import G01
from ..machining_commands import CompensationMode
from ..machining_commands import EndPoint
from ..machining_commands import LeadInOutMode
from ..machining_commands import MillingOperation
from ..machining_commands import StartPoint
from ..tool_library import CastorD61
from ..tool_library import MachiningTool
from ..work_planes import FreePlane
from ..work_planes import WorkPlane
from ._work_planes import work_planes

if TYPE_CHECKING:
    from compas_timber.fabrication import Pocket

    from ..hop_job import HOPSMachining

LAYER_DEPTH = 20.0  # the deepest layer the tool clears at once, in mm
RAMP_ANGLE = 5.0  # the angle the tool ramps down into each layer at, in degrees
STEP_OVER = 2.0 / 3.0  # the passes' spacing, as a share of the tool's diameter


class PocketStrategies:
    @staticmethod
    @work_planes(WorkPlane.TOP)
    def pocketing(
        pocket: "Pocket",
        work_plane: WorkPlane,
        tool: Optional[MachiningTool] = None,
    ) -> "List[HOPSMachining]":
        """Create a HOPSMachining that mills a Pocket out with an explicit toolpath.

        The pocket is cleared in layers of at most ``LAYER_DEPTH``. In each, the tool ramps down at
        ``RAMP_ANGLE`` along the first pass, back and forth if the pocket is short, then clears the floor
        with parallel passes along the pocket's length, ``STEP_OVER`` of its diameter apart, and goes once
        round the walls. It stays down from the first ramp to the last wall.

        The plane is an EBENEF at the pocket's start corner, turned by its angle: x runs along its length
        from the start wall, y along its width from the front wall. The tool centre runs one radius inside a
        wall, so the inside corners keep the tool's radius; where a side is open (not face limited) the
        passes run on to one radius past it, so nothing is left on that face.

        Pockets with a flat floor and walls square to it only: an inclination, slope, internal angle or
        tilted wall is refused. So is a pocket without a floor, or one too small for the tool.

        Parameters
        ----------
        pocket : Pocket
            The Pocket processing containing the geometric information.
        machine_ref_side_index : int
            The long side facing up on the machine (0-3). A pocket on another side is refused.
        tool : MachiningTool, optional
            Defaults to CastorD61 (WZF503).

        Returns
        -------
        List[HOPSMachining]
            A single HOPSMachining instance.

        Raises
        ------
        ValueError
            If the pocket's shape or size is one this strategy does not mill.
        """
        from ..hop_job import HOPSMachining

        tool = tool or CastorD61()
        _check_shape(pocket)
        if tool.max_depth is not None and pocket.start_depth > tool.max_depth:
            raise ValueError(f"Pocket is {pocket.start_depth:g} mm deep and the {type(tool).__name__} reaches {tool.max_depth:g} mm.")
        radius = tool.diameter / 2
        limits = pocket.machining_limits

        # where the tool centre may go: a radius inside a wall, a radius past an open side
        x0 = radius if limits.face_limited_start else -radius
        x1 = pocket.length - radius if limits.face_limited_end else pocket.length + radius
        y0 = radius if limits.face_limited_front else -radius
        y1 = pocket.width - radius if limits.face_limited_back else pocket.width + radius
        for name, low, high in (("long", x0, x1), ("wide", y0, y1)):
            if high < low and not TOL.is_close(low, high):
                size = pocket.length if name == "long" else pocket.width
                raise ValueError(f"Pocket is {size:g} mm {name} between its walls and the {type(tool).__name__} is {tool.diameter:g} mm wide: it does not fit.")
        if TOL.is_close(x0, x1):
            raise ValueError(f"Pocket is as long as the {type(tool).__name__} is wide ({tool.diameter:g} mm): there is no room to ramp in.")

        plane = FreePlane(
            x=pocket.start_x,
            y=pocket.start_y,
            z=0.0,
            rotation_angle=pocket.angle,
            tilt_angle=0.0,
            easy_snap_xy=EasySnapXY.FRONT_LEFT,
            easy_snap_z=EasySnapZ.TOP_SIDE,
        )

        count = max(1, math.ceil(round((y1 - y0) / (tool.diameter * STEP_OVER), 6)))
        rows = [y0 + (y1 - y0) * i / count for i in range(count + 1)] if y1 > y0 else [y0]
        layers = math.ceil(round(pocket.start_depth / LAYER_DEPTH, 6))
        depths = [-pocket.start_depth * (k + 1) / layers for k in range(layers)]

        moves = []
        x, z = x0, 0.0
        for depth in depths:
            # ramp down along the first row, back and forth, then clear the rows in a zig-zag
            legs = max(1, math.ceil(round((z - depth) / math.tan(math.radians(RAMP_ANGLE)) / (x1 - x0), 6)))
            for leg in range(legs):
                x = x1 if x == x0 else x0
                moves.append(_to(x, rows[0], z + (depth - z) * (leg + 1) / legs))
            z = depth
            for row in rows:
                moves.append(_to(x, row, z))
                x = x1 if x == x0 else x0
                moves.append(_to(x, row, z))
            # once round the walls from the last row's end, then to where the next layer ramps in
            loop = [(x0, rows[0]), (x1, rows[0]), (x1, rows[-1]), (x0, rows[-1])]
            here = loop.index((x, rows[-1]))
            moves += [_to(*loop[(here + k) % 4], z) for k in range(1, 5)]
            moves.append(_to(x0, rows[0], z))
            x = x0
        moves = [m for i, m in enumerate(moves) if i == 0 or (m.x, m.y, m.z) != (moves[i - 1].x, moves[i - 1].y, moves[i - 1].z)]

        operation = MillingOperation(
            start_point=StartPoint(
                x=round(x0, 3) + 0.0,
                y=round(rows[0], 3) + 0.0,
                z=0.0,
                radius_compensation=CompensationMode.CENTER,
                lead_in_mode=LeadInOutMode.NONE,
                easy_snap_xy=EasySnapXY.DISABLED,
                easy_snap_z=EasySnapZ.TOP_EDGE,
            ),
            moves=moves,
            end_point=EndPoint(),
        )
        return [
            HOPSMachining(
                tool=tool,
                work_plane=plane,
                operations=[operation],
                comments=[
                    "; ---------------------------------",
                    ";Pocket_Pocketing",
                    "; ---------------------------------",
                ],
            )
        ]


def _to(x, y, z):
    """A G01 to (x, y) in the plane, ``z`` below the top."""
    return G01(x=round(x, 3) + 0.0, y=round(y, 3) + 0.0, z=round(z, 3) + 0.0, easy_snap_xy=EasySnapXY.DISABLED, easy_snap_z=EasySnapZ.TOP_EDGE)


def _check_shape(pocket):
    """Refuse a pocket that is not a box with a flat floor and walls square to it."""
    if not pocket.machining_limits.face_limited_bottom:
        raise ValueError("Pocket has no floor (it is not limited at the bottom): Pocket.pocketing mills pockets with a floor only.")
    leans = [
        (name, value, square)
        for name, value, square in (
            ("inclination", pocket.inclination, 0.0),
            ("slope", pocket.slope, 0.0),
            ("internal angle", pocket.internal_angle, 90.0),
            ("ref side tilt", pocket.tilt_ref_side, 90.0),
            ("start side tilt", pocket.tilt_start_side, 90.0),
            ("end side tilt", pocket.tilt_end_side, 90.0),
            ("opposite side tilt", pocket.tilt_opp_side, 90.0),
        )
        if not TOL.is_close(value, square)
    ]
    if leans:
        found = ", ".join(f"{name} {value:g} (not {square:g})" for name, value, square in leans)
        raise ValueError(f"Pocket.pocketing mills pockets with a flat floor and walls square to it only; this one has {found}.")
