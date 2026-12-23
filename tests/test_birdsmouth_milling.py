"""BirdsMouthStrategies.milling against compas_timber's BirdsMouth: each cut mills one face of the notch.

The tool mills a face with its end: the passes lie in the EBENEF, its normal the tool's axis, and the layers
before the last stand off the face by ``offset_z``. The planes are put in the part's frame as HOPS reads it,
with the faces from compas_timber's ``planes_from_params_and_element``.

The golden HOPS files in ``tests/golden/birdsmouth_milling`` hold two birdsmouths on RS1, both cuts each,
with the birdsmouths on FRONT (RS4 up) and on BACK (RS2 up). After a change, rewrite them with
``python tests/test_birdsmouth_milling.py``, simulate them in HOPS 8's BetterSim and export the part next to
them as ``.stl``.
"""

import math
from pathlib import Path

import pytest

from compas.geometry import Frame
from compas.geometry import Line
from compas.geometry import Plane
from compas.geometry import Point
from compas.geometry import distance_point_line
from compas.geometry import distance_point_plane_signed
from compas.geometry import intersection_plane_plane
from compas.geometry import intersection_plane_plane_plane
from compas_timber.elements import Beam
from compas_timber.fabrication import BirdsMouth
from test_lap_milling import _ebenef
from test_lap_milling import _in_part
from test_lap_milling import _part_frame
from test_lap_milling import _stl_vertices

from easyhops.hop_core import HopsSystemVars
from easyhops.hop_job import HOPSJob
from easyhops.machining_commands import CompensationMode
from easyhops.machining_commands import StartPoint
from easyhops.strategies import BirdsMouthStrategies
from easyhops.strategies._work_planes import WorkPlaneError
from easyhops.tool_library import CastorD61
from easyhops.work_planes import FreePlane

RADIUS = CastorD61().diameter / 2
UP = {"FRONT": 3, "BACK": 1}  # the side up that puts a birdsmouth on RS1 on that plane


def _beam(up):
    beam = Beam(Frame.worldXY(), length=1000, width=100, height=200)
    beam.attributes["ref_side_index"] = up
    HopsSystemVars.reset_all()
    HOPSJob.from_element(beam)  # seeds the part's dimensions for this side up
    return beam


def _birdsmouth(**params):
    params = {"orientation": "start", "start_x": 400.0, "depth": 15.0, "inclination_1": 75.0, "inclination_2": 165.0, **params}
    params.setdefault("start_depth", params["depth"])
    return BirdsMouth(ref_side_index=0, start_y=0.0, angle=90.0, width=100.0, **params)


def _faces(birdsmouth, beam, up):
    """The face each cut mills and the other one, the ridge, and the ref side, in the part's frame."""
    frame = _part_frame(beam, up)[0]
    face_2, face_1 = (_in_part(frame, p) for p in birdsmouth.planes_from_params_and_element(beam))  # plane 2 has inclination 1
    ridge = Line(*intersection_plane_plane(face_1, face_2))
    return face_1, face_2, ridge, _in_part(frame, Plane.from_frame(beam.ref_sides[0]))


def _layers(machinings, width, depth):
    """Each layer's plane, standing off by its offset, and the tool centres and axes of its passes."""
    layers = []
    for plane, starts in machinings:
        origin, x, y, normal = _ebenef(plane, width, depth)
        origin = origin + normal * plane.offset_z
        passes = []
        for sp in starts:
            side = (-y).cross(normal).unitized()  # the passes run -y; compensation RIGHT puts the tool on this side
            passes.append(origin + x * float(sp.x) + side * (RADIUS if sp.radius_compensation == CompensationMode.RIGHT else -RADIUS))
        layers.append((plane.offset_z, origin, normal, passes))
    return layers


def _assert_mills_the_face(birdsmouth, beam, up, first_cut, layers):
    """The last layer lies on the face; every layer's tool reaches from the ridge to the face's outer edge."""
    face_1, face_2, ridge, ref_side = _faces(birdsmouth, beam, up)
    face, other = (face_1, face_2) if first_cut else (face_2, face_1)
    offsets = [offset for offset, _, _, _ in layers]
    assert offsets == sorted(offsets, reverse=True) and offsets[-1] == 0.0
    _, origin, normal, passes = layers[-1]
    assert abs(abs(normal.dot(face.normal.unitized())) - 1.0) < 1e-6
    assert abs(distance_point_plane_signed(origin, face)) < 2e-3
    edge = Line(*intersection_plane_plane(face, ref_side))
    length = distance_point_line(edge.start, ridge)
    assert min(abs(distance_point_plane_signed(c, other)) for c in passes) == pytest.approx(RADIUS, abs=2e-3)  # the tool's edge on the ridge
    assert max(distance_point_line(c, ridge) for c in passes) + RADIUS >= length - 2e-3


def _milled(birdsmouth, up, first_cut):
    beam = _beam(up)
    machinings = BirdsMouthStrategies.milling(birdsmouth, machine_ref_side_index=up, first_cut=first_cut)
    width, depth = _part_frame(beam, up)[1:]
    return beam, _layers([(m.work_plane, [op.start_point for op in m.operations]) for m in machinings], width, depth)


CASES = {
    "as in the real parts": {},
    "end": {"orientation": "end"},
    "deep": {"depth": 40.0},
    "steep": {"inclination_1": 60.0, "inclination_2": 150.0, "depth": 30.0},
    "flat": {"inclination_1": 80.0, "inclination_2": 170.0},
}


@pytest.mark.parametrize("first_cut", [True, False])
@pytest.mark.parametrize("plane_name", UP)
@pytest.mark.parametrize("case", CASES)
def test_each_cut_mills_its_face(case, plane_name, first_cut):
    birdsmouth = _birdsmouth(**CASES[case])
    beam, layers = _milled(birdsmouth, UP[plane_name], first_cut)
    _assert_mills_the_face(birdsmouth, beam, UP[plane_name], first_cut, layers)


@pytest.mark.parametrize(
    "params, message",
    [({"angle": 70.0}, "angle 90\\) only; this one's angle is 70"), ({"start_depth": 10.0, "depth": 20.0}, "10 mm deep at its start and 20 mm at its end")],
)
def test_refusals(params, message):
    angle = params.pop("angle", 90.0)
    birdsmouth = _birdsmouth(**params)
    birdsmouth.angle = angle
    _beam(3)
    with pytest.raises(ValueError, match=message):
        BirdsMouthStrategies.milling(birdsmouth, machine_ref_side_index=3)


@pytest.mark.parametrize("up, where", [(0, "is on TOP"), (2, "faces the consoles")])
def test_a_birdsmouth_on_top_or_facing_the_consoles_is_refused(up, where):
    _beam(up)
    with pytest.raises(WorkPlaneError, match=where):
        BirdsMouthStrategies.milling(_birdsmouth(), machine_ref_side_index=up)


GOLDEN = Path(__file__).parent / "golden" / "birdsmouth_milling"
GOLDEN_BIRDSMOUTHS = (
    {"start_x": 300.0, "depth": 30.0, "inclination_1": 70.0, "inclination_2": 160.0},
    {"start_x": 700.0, "orientation": "end", "depth": 20.0, "inclination_1": 75.0, "inclination_2": 165.0},
)


def _golden_file(plane_name):
    return GOLDEN / f"RS{UP[plane_name] + 1}_up.hop"


def _golden_hop(plane_name):
    up = UP[plane_name]
    beam = _beam(up)
    beam.name = f"RS{up + 1}_up"
    job = HOPSJob.from_element(beam)
    for params in GOLDEN_BIRDSMOUTHS:
        for first_cut in (True, False):
            job.add(BirdsMouthStrategies.milling(_birdsmouth(**params), machine_ref_side_index=up, first_cut=first_cut))
    return str(job)


@pytest.mark.parametrize("plane_name", UP)
def test_golden(plane_name):
    assert _golden_hop(plane_name) == _golden_file(plane_name).read_text(encoding="utf-8")


@pytest.mark.parametrize("plane_name", UP)
def test_golden_mills_both_birdsmouths(plane_name):
    """Intended result: two birdsmouths on RS1, notched through the part's thickness, with the RS1 face on the
    plane named. The first at x 300, 30 mm deep, its faces at 70 and 160 degrees, opening to the start; the
    second at x 700, 20 mm deep, at 75 and 165 degrees, opening to the end. Each is cut twice, face 1 and then
    face 2, the long face in two passes. The file is read back, and each cut checked against compas_timber's faces.
    """
    up = UP[plane_name]
    beam = _beam(up)
    cuts, start = [], None
    for line in _golden_file(plane_name).read_text(encoding="utf-8").splitlines():
        if line.startswith(";BirdsMouth_Milling") and ("Pass 1/" in line or "Pass" not in line):
            cuts.append([])
        if line.startswith("EBENEF("):
            cuts[-1].append([FreePlane.from_hop_line(line), []])
        elif line.startswith("SP(") and cuts:
            start = StartPoint.from_hop_line(line)
            cuts[-1][-1][1].append(start)
    assert len(cuts) == 2 * len(GOLDEN_BIRDSMOUTHS)
    width, depth = _part_frame(beam, up)[1:]
    for index, cut in enumerate(cuts):
        params, first_cut = GOLDEN_BIRDSMOUTHS[index // 2], index % 2 == 0
        _assert_mills_the_face(_birdsmouth(**params), beam, up, first_cut, _layers(cut, width, depth))


def _notch_corners(birdsmouth, beam, up):
    """The notch's corners: the ridge and each face's outer edge, where they meet the part's long faces."""
    face_1, face_2, _, ref_side = _faces(birdsmouth, beam, up)
    frame = _part_frame(beam, up)[0]
    sides = [_in_part(frame, Plane.from_frame(beam.ref_sides[i])) for i in (1, 3)]
    corners = []
    for side in sides:
        corners.append(Point(*intersection_plane_plane_plane(face_1, face_2, side)))
        corners += [Point(*intersection_plane_plane_plane(face, ref_side, side)) for face in (face_1, face_2)]
    return corners


@pytest.mark.parametrize("plane_name", UP)
def test_golden_bettersim_notches_both_birdsmouths(plane_name):
    """BetterSim's part has a vertex at each notch corner, to 2 mm (BetterSim's grid is about 1.25 mm)."""
    up = UP[plane_name]
    beam = _beam(up)
    vertices = _stl_vertices(_golden_file(plane_name).with_suffix(".stl"))
    for params in GOLDEN_BIRDSMOUTHS:
        for corner in _notch_corners(_birdsmouth(**params), beam, up):
            assert min(math.dist(corner, vertex) for vertex in vertices) < 2.0


if __name__ == "__main__":
    GOLDEN.mkdir(parents=True, exist_ok=True)
    for name in UP:
        _golden_file(name).write_text(_golden_hop(name), encoding="utf-8", newline="")
