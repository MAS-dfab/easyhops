"""The machine's tool file and the tools' side drawings."""

import pytest

from easyhops.machine import Machine
from easyhops.machine import drawing_polylines


def _machine(folder):
    return Machine(name="toy", folder=folder, frame="", fields=[], consoles=[], clamp_types={}, zero_points={})


def test_tool_file_is_the_machine_definitions_too(tmp_path):
    assert _machine(tmp_path).tool_file == tmp_path / "definition" / "toy.too"


def test_tool_drawing_resolves_a_reference_below_tools(tmp_path):
    drawing = tmp_path / "tools" / "_RFL" / "Tool" / "castor.dxf"
    drawing.parent.mkdir(parents=True)
    drawing.write_text("")
    machine = _machine(tmp_path)
    assert machine.tool_drawing("Tools\\_RFL\\Tool\\castor.dxf") == drawing


def test_tool_drawing_is_none_when_absent_or_unnamed(tmp_path):
    machine = _machine(tmp_path)
    assert machine.tool_drawing("") is None
    assert machine.tool_drawing("Tools\\missing.dxf") is None


def test_drawing_polylines_reads_lines_and_flattens_arcs(tmp_path):
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new()
    msp = doc.modelspace()
    msp.add_line((-10, 0), (10, 0))
    msp.add_arc((0, 0), radius=10, start_angle=180, end_angle=360)
    path = tmp_path / "toy.dxf"
    doc.saveas(path)

    line, arc = drawing_polylines(path, tolerance=0.05)
    assert [tuple(p) for p in line.points] == [(-10, 0, 0), (10, 0, 0)]
    assert len(arc.points) > 10
    assert all(abs((p.x**2 + p.y**2) ** 0.5 - 10) < 0.01 for p in arc.points)  # arcs go through Bezier curves
    assert min(p.y for p in arc.points) == pytest.approx(-10)


def test_revolved_mesh_turns_each_line_around_the_axis_once():
    from compas.geometry import Polyline

    from easyhops.machine import revolved_mesh

    # a 20 x 50 rectangle centred on the axis: its two vertical sides are one cylinder, its
    # top and bottom each a disc (split at the axis, the halves mirror each other)
    outline = Polyline([(-10, 0, 0), (10, 0, 0), (10, -50, 0), (-10, -50, 0), (-10, 0, 0)])
    mesh = revolved_mesh([outline], segments=8)
    assert mesh.number_of_faces() == 3 * 8 * 2  # cylinder + two discs, each face both ways
    radii = {round((x**2 + z**2) ** 0.5, 6) for x, y, z in (mesh.vertex_coordinates(v) for v in mesh.vertices())}
    assert radii == {0.0, 10.0}
    assert {round(mesh.vertex_coordinates(v)[1], 6) for v in mesh.vertices()} == {0.0, -50.0}


def test_revolved_mesh_skips_lines_on_the_axis():
    from compas.geometry import Polyline

    from easyhops.machine import revolved_mesh

    assert revolved_mesh([Polyline([(0, 0, 0), (0, -50, 0)])]).number_of_faces() == 0
