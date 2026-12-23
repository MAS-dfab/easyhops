import pytest

from compas.geometry import Frame
from compas.geometry import Plane
from compas.geometry import Vector
from compas_timber.elements import Beam
from compas_timber.fabrication import DoubleCut

from easyhops.strategies.double_cut import _referenced_on

BEAM = Beam(Frame.worldXY(), length=1000, width=100, height=200)


def _unit(*v):
    return Vector(*v).unitized()


# Each pair meets in a ridge through the beam's section, so the cut can be referenced on several sides.
CUTS = {
    "end, compound": (Plane([900, 30, 0], _unit(1, 0.4, 0.3)), Plane([900, 30, 0], _unit(0.5, -1, 0.2))),
    "start, compound": (Plane([150, -20, 10], _unit(-1, 0.3, -0.25)), Plane([150, -20, 10], _unit(-0.4, -1, 0.3))),
    "corner, adjacent sides": (Plane([850, 40, 90], _unit(1, -0.1, 0.1)), Plane([850, 40, 90], _unit(0.5, 0.4, 0.5))),
}


def _cut(name, own):
    try:
        double_cut = DoubleCut.from_planes_and_beam(CUTS[name], BEAM, ref_side_index=own)
    except ValueError:
        pytest.skip(f"compas_timber cannot reference {name} on RS{own + 1}")
    if double_cut.ref_side_index != own:  # compas_timber reads ref_side_index 0 as "the first side hit"
        pytest.skip(f"compas_timber referenced {name} on RS{double_cut.ref_side_index + 1}, not RS{own + 1}")
    return double_cut


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("own", range(4))
@pytest.mark.parametrize("side", range(4))
def test_referenced_on_keeps_compas_timbers_planes(cut, own, side):
    """compas_timber's own planes for the re-referenced cut are the cut's planes, numbered angle_1 < angle_2."""
    double_cut = _cut(cut, own)
    planes = double_cut.planes_from_params_and_beam(BEAM)
    try:
        moved = _referenced_on(double_cut, side, *BEAM.get_dimensions_relative_to_side(own))
    except ValueError as error:
        assert "does not meet that side" in str(error)
        if side:  # compas_timber reads ref_side_index 0 as "the first side hit"
            with pytest.raises(ValueError, match="do not intersect"):
                DoubleCut.from_planes_and_beam(planes, BEAM, ref_side_index=side)
        return

    assert moved.ref_side_index == side
    assert moved.orientation == double_cut.orientation
    assert moved.angle_1 <= moved.angle_2
    moved_planes = moved.planes_from_params_and_beam(BEAM)
    if moved_planes[1].normal.dot(planes[0].normal) > moved_planes[0].normal.dot(planes[0].normal):  # the faces swapped numbers
        moved_planes = moved_planes[::-1]
    for was, now in zip(planes, moved_planes):
        assert now.normal.unitized().dot(was.normal.unitized()) == pytest.approx(1.0, abs=1e-9)
        assert Vector.from_start_end(was.point, now.point).dot(was.normal.unitized()) == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("own", range(4))
@pytest.mark.parametrize("side", range(1, 4))  # compas_timber reads ref_side_index 0 as "the first side hit"
def test_referenced_on_matches_compas_timber(cut, own, side):
    """The quarter-turn formula against compas_timber's geometric referencing of the same planes."""
    double_cut = _cut(cut, own)
    planes = double_cut.planes_from_params_and_beam(BEAM)
    try:
        expected = DoubleCut.from_planes_and_beam(planes, BEAM, ref_side_index=side)
    except ValueError:
        with pytest.raises(ValueError, match="does not meet that side"):
            _referenced_on(double_cut, side, *BEAM.get_dimensions_relative_to_side(own))
        return

    moved = _referenced_on(double_cut, side, *BEAM.get_dimensions_relative_to_side(own))

    assert moved.orientation == expected.orientation
    assert (moved.start_x, moved.start_y) == pytest.approx((expected.start_x, expected.start_y), abs=1e-6)
    # compas_timber orders the faces by two points that both lie on the ridge here, so its order is noise:
    # the faces are compared as a pair
    faces = sorted([(moved.angle_1, moved.inclination_1), (moved.angle_2, moved.inclination_2)])
    expected_faces = sorted([(expected.angle_1, expected.inclination_1), (expected.angle_2, expected.inclination_2)])
    assert [v for face in faces for v in face] == pytest.approx([v for face in expected_faces for v in face], abs=1e-6)


def test_referenced_on_own_side_changes_nothing():
    double_cut = _cut("end, compound", 0)
    moved = _referenced_on(double_cut, 0, *BEAM.get_dimensions_relative_to_side(0))
    for name in ("start_x", "start_y", "angle_1", "inclination_1", "angle_2", "inclination_2"):
        assert getattr(moved, name) == pytest.approx(getattr(double_cut, name), abs=1e-9)
