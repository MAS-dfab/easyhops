from __future__ import annotations

import functools

from ..hop_core import HopsSystemVars
from ..work_planes import WorkPlane


class WorkPlaneError(ValueError):
    """A strategy was given a processing on a plane it does not machine on."""


def work_planes(*planes: WorkPlane, reference_on_top=None):
    """Declare the work planes a strategy machines on.

    The decorated body takes ``(processing, work_plane, ...)``. The strategy it makes takes
    ``(processing, machine_ref_side_index=0, ...)``, as every strategy does: it finds the processing's
    plane with `WorkPlane.from_ref_sides` and raises `WorkPlaneError`, saying why, when the plane is
    not one of ``planes``. The declared planes are kept on the strategy as ``work_planes``.

    For a body written for the top side only, as a macro bound to EBENE0 is, ``reference_on_top`` takes
    the processing's formula ``(processing, ref_side_index, face_width, depth)``: a processing on another
    long side is first referenced on the side facing up, ``face_width`` and ``depth`` being the
    section's dimensions seen from its own side.

    Example:
    --------
        >>> class LapStrategies:
        ...     @staticmethod
        ...     @work_planes(WorkPlane.TOP, WorkPlane.FRONT, WorkPlane.BACK)
        ...     def pocketing(lap, work_plane, tool=None):
        ...         ...
    """

    def decorate(body):
        @functools.wraps(body)
        def strategy(processing, machine_ref_side_index=0, *args, **kwargs):
            if reference_on_top and processing.ref_side_index in range(4) and processing.ref_side_index != machine_ref_side_index:
                processing = reference_on_top(processing, machine_ref_side_index, *_section(processing.ref_side_index, machine_ref_side_index))
            work_plane = WorkPlane.from_ref_sides(processing.ref_side_index, machine_ref_side_index)
            if work_plane not in planes:
                raise WorkPlaneError(_refusal(body.__qualname__, processing, machine_ref_side_index, work_plane, planes))
            return body(processing, work_plane, *args, **kwargs)

        strategy.work_planes = planes
        strategy.reference_on_top = reference_on_top
        strategy.__doc__ = "{}\n\nWork planes: {}.".format((body.__doc__ or "").rstrip(), ", ".join(p.name for p in planes))
        return strategy

    return decorate


def _section(ref_side_index, machine_ref_side_index):
    """The part's face width and depth seen from ``ref_side_index``; HOPSJob seeds them for the side facing up."""
    up = (HopsSystemVars.Y_DIM.numeric, HopsSystemVars.Z_DIM.numeric)
    return up if (ref_side_index - machine_ref_side_index) % 2 == 0 else up[::-1]


def _refusal(strategy, processing, machine_ref_side_index, work_plane, planes):
    where = "faces the consoles" if work_plane is None else f"is on {work_plane.name}"
    return (
        f"{processing.PROCESSING_NAME} on ref side {processing.ref_side_index} {where} with ref side {machine_ref_side_index} up; "
        f"{strategy} machines on {', '.join(p.name for p in planes)} only."
    )
