"""Processing geometry the strategies need, derived from the processings' own BTLx parameters.

These replace values that a project-specific compas_timber branch used to store on the processings
as ``user_attributes`` (riser/tread lengths, heel angle), which released compas_timber does not have.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING
from typing import Tuple

if TYPE_CHECKING:
    from compas_timber.fabrication import BirdsMouth
    from compas_timber.fabrication import DoubleCut
    from compas_timber.fabrication import StepJoint

#: Below this |cos|, a DoubleCut face runs across the beam and its length cannot follow from a depth along it.
_ACROSS_THE_BEAM = 1e-6


def birdsmouth_face_lengths(birdsmouth: "BirdsMouth") -> Tuple[float, float]:
    """Lengths (mm) of a BirdsMouth's two faces across its section.

    A face inclined at ``inclination_i`` to the reference side reaches the notch depth over
    ``depth / |sin(inclination_i)|``.

    Returns
    -------
    tuple of float
        ``(face 1, face 2)``, for the planes of ``inclination_1`` and ``inclination_2``.
    """
    depth = birdsmouth.depth
    return tuple(depth / abs(math.sin(math.radians(inclination))) for inclination in (birdsmouth.inclination_1, birdsmouth.inclination_2))


def double_cut_face_lengths(double_cut: "DoubleCut", step_depth: float) -> Tuple[float, float]:
    """Lengths (mm) of a DoubleCut's two faces on its reference side, for a cut ``step_depth`` deep.

    ``step_depth`` is measured along the beam axis; a face at ``angle_i`` to the axis reaches it over
    ``step_depth / |cos(angle_i)|``. The depth is not a DoubleCut parameter: it belongs to the joint
    the cut is part of, so the caller provides it.

    Raises
    ------
    ValueError
        When a face runs across the beam (angle 90): its length does not follow from a depth along
        the beam, and must be given directly.
    """
    lengths = []
    for index, angle in enumerate((double_cut.angle_1, double_cut.angle_2), start=1):
        angle = 0.0 if angle == 0.1 else angle  # BTLx export writes 0.1 for 0
        cos = abs(math.cos(math.radians(angle)))
        if cos < _ACROSS_THE_BEAM:
            raise ValueError(f"DoubleCut face {index} runs across the beam (angle {angle}): give its face lengths instead of a step depth.")
        lengths.append(step_depth / cos)
    return tuple(lengths)


def step_joint_heel_angle(step_joint: "StepJoint", section_depth: float) -> float:
    """Angle (degrees) between the heel face and the middle face of a double StepJoint.

    Closed form of the planes compas_timber builds for a ``double`` step: both faces turn about the same
    axis, the heel face by 90 degrees, the middle face by a further angle set by the strut inclination,
    step depth, heel depth and the section depth seen from the reference side.

    Parameters
    ----------
    step_joint
        The StepJoint (``step_shape`` ``double``).
    section_depth : float
        The beam's depth (mm) measured from the StepJoint's reference side to the opposite side.
    """
    if step_joint.step_shape != "double":
        raise NotImplementedError(f"The heel angle is derived for 'double' step joints only, got '{step_joint.step_shape}'.")
    inclination = math.radians(step_joint.strut_inclination)
    heel_hypotenuse = step_joint.heel_depth / (math.sin(inclination) * abs(math.cos(inclination)))
    end_displacement = section_depth / math.sin(inclination)
    middle_rotation = (
        inclination
        - math.pi / 2
        + math.atan(step_joint.step_depth / (end_displacement - heel_hypotenuse - step_joint.step_depth / math.tan(inclination / 2)))
    )
    return 180.0 - abs(math.degrees(middle_rotation))
