"""Machine drawings made fit to be shaded, on a cube."""

import pytest

from compas.datastructures import Mesh
from compas.geometry import Box

from easyhops.machine.meshes import shadeable


def cube(change) -> Mesh:
    vertices, faces = Box(10, 10, 10).to_vertices_and_faces()
    return shadeable(Mesh.from_vertices_and_faces(vertices, change([list(f) for f in faces])))


@pytest.mark.parametrize(
    "change",
    [
        lambda faces: faces,
        lambda faces: [f[::-1] if i in (1, 4) else f for i, f in enumerate(faces)],  # some look inwards
        lambda faces: [f[::-1] for f in faces],  # all do
        lambda faces: faces + [faces[2][1:] + faces[2][:1]],  # one is drawn twice
    ],
)
def test_each_face_is_there_once_and_looks_outwards(change):
    mesh = cube(change)
    assert mesh.number_of_faces() == 6
    for face in mesh.faces():
        assert list(mesh.face_normal(face)) == pytest.approx([c / 5 for c in mesh.face_centroid(face)])


def test_sharp_edges_are_split_and_flat_ones_are_not():
    assert cube(lambda faces: faces).number_of_vertices() == 24
    flat = Mesh.from_vertices_and_faces([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], [[0, 1, 2], [2, 3, 0]])
    assert shadeable(flat).number_of_vertices() == 4
