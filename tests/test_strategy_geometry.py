"""Derived processing geometry, checked against values the T2 project stored in its BTLx files."""

from types import SimpleNamespace

import pytest

from easyhops.strategies.geometry import birdsmouth_face_lengths
from easyhops.strategies.geometry import double_cut_face_lengths
from easyhops.strategies.geometry import step_joint_heel_angle


def test_birdsmouth_face_lengths():
    # stored: riser_length 0.019294279, tread_length 0.033081187 (m)
    birdsmouth = SimpleNamespace(depth=16.667, inclination_1=59.748, inclination_2=149.748)
    assert birdsmouth_face_lengths(birdsmouth) == pytest.approx((19.2943, 33.0812), abs=1e-2)  # BTLx rounds to 3 decimals


def test_double_cut_face_lengths():
    # stored: riser_length 18.247, tread_length 40.941 (mm) for a 16.667 deep step
    double_cut = SimpleNamespace(angle_1=24.022, angle_2=114.022)
    assert double_cut_face_lengths(double_cut, 16.667) == pytest.approx((18.247, 40.941), abs=1e-2)


def test_double_cut_face_across_the_beam_needs_lengths():
    with pytest.raises(ValueError, match="face 2 runs across the beam"):
        double_cut_face_lengths(SimpleNamespace(angle_1=0.1, angle_2=90.0), 15.0)


def test_step_joint_heel_angle():
    # stored: heel_angle 106.665 for a 100 x 100 section
    step_joint = SimpleNamespace(step_shape="double", strut_inclination=159.099, step_depth=15.0, heel_depth=25.0)
    assert step_joint_heel_angle(step_joint, 100.0) == pytest.approx(106.665, abs=1e-3)
