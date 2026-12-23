"""Meshes of machine components, from their 3D DXF drawings, and the lines of 2D drawings (tools).

The 3D bodies in these drawings are 3DFACE entities and polyface POLYLINEs; their LWPOLYLINEs are flat
drawing lines and are skipped. A converted mesh is cached next to its drawing (``<name>.mesh.json``)
so the drawing is read once. Reading DXF needs the optional ``ezdxf`` package.
"""

from __future__ import annotations

import os
from math import cos
from math import pi
from math import sin
from pathlib import Path

from compas.data import json_dump
from compas.data import json_load
from compas.datastructures import Mesh
from compas.geometry import Polyline

CACHE_SUFFIX = ".mesh.json"


def _mesh_from_dxf(path: Path) -> Mesh:
    try:
        import ezdxf
        from ezdxf.render import MeshVertexMerger
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ImportError("Reading machine drawings needs the 'ezdxf' package.") from exc

    merger = MeshVertexMerger()
    for entity in ezdxf.readfile(str(path)).modelspace():
        kind = entity.dxftype()
        if kind == "3DFACE":
            points = [entity.dxf.vtx0, entity.dxf.vtx1, entity.dxf.vtx2, entity.dxf.vtx3]
            if points[3].isclose(points[2]):
                points = points[:3]
            if len({p.round(6) for p in points}) >= 3:
                merger.add_face(points)
        elif kind == "POLYLINE" and entity.is_poly_face_mesh:
            for face in entity.faces():
                vertices = [v.dxf.location for v in face if v.dxftype() == "VERTEX" and not v.is_face_record]
                if len(vertices) >= 3:
                    merger.add_face(vertices)
    vertices = [tuple(v) for v in merger.vertices]
    faces = [list(f) for f in merger.faces if len(set(f)) >= 3]
    return Mesh.from_vertices_and_faces(vertices, faces)


def component_mesh(path: os.PathLike, use_cache: bool = True) -> Mesh:
    """The mesh of the component drawn in DXF file ``path``, in the drawing's coordinates (mm)."""
    path = Path(path)
    cache = path.with_name(path.name + CACHE_SUFFIX)
    if use_cache and cache.exists() and cache.stat().st_mtime >= path.stat().st_mtime:
        return json_load(str(cache))
    mesh = _mesh_from_dxf(path)
    if use_cache:
        json_dump(mesh, str(cache))
    return mesh


def drawing_polylines(path: os.PathLike, tolerance: float = 0.1) -> list:
    """The lines of the 2D drawing in DXF file ``path`` as polylines in its XY plane (mm), arcs and
    circles flattened to within ``tolerance``. For the tools' side drawings: x across the tool, y along
    its axis, the spindle nose at y = 0 and the tool below it."""
    try:
        import ezdxf
        from ezdxf import path as dxf_path
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ImportError("Reading machine drawings needs the 'ezdxf' package.") from exc

    polylines = []
    for entity in ezdxf.readfile(str(path)).modelspace():
        if entity.dxftype() not in ("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "ELLIPSE", "SPLINE"):
            continue
        if entity.dxftype() == "POLYLINE" and (entity.is_poly_face_mesh or entity.is_polygon_mesh):
            continue
        points = [(p.x, p.y, 0.0) for p in dxf_path.make_path(entity).flattening(tolerance)]
        if len(points) >= 2:
            polylines.append(Polyline(points))
    return polylines


def revolved_mesh(polylines: list, segments: int = 48) -> Mesh:
    """The body a tool's side drawing describes: every line of ``polylines`` (in the drawing's XY
    plane, the tool's axis along y) turned once around that axis, as the tool turns on the spindle.

    A line on the drawing's left half is the mirror of one on its right, so both halves give the
    same surface and each is turned once. Every face is added both ways round, each way on vertices
    of its own (shared ones would average the two normals to nothing and shade black), so the body
    shows from inside and out whatever direction its lines were drawn in.
    """
    rings = set()
    for polyline in polylines:
        points = polyline.points
        for a, b in zip(points, points[1:]):
            (x1, y1), (x2, y2) = (a.x, a.y), (b.x, b.y)
            pieces = [((x1, y1), (x2, y2))]
            if x1 * x2 < 0:  # crosses the axis: split it there
                y0 = y1 + (y2 - y1) * (-x1) / (x2 - x1)
                pieces = [((x1, y1), (0.0, y0)), ((0.0, y0), (x2, y2))]
            for (u1, v1), (u2, v2) in pieces:
                ring = tuple(sorted(((round(abs(u1), 4), round(v1, 4)), (round(abs(u2), 4), round(v2, 4)))))
                if ring[0] != ring[1] and (ring[0][0] > 0 or ring[1][0] > 0):
                    rings.add(ring)

    angles = [2 * pi * i / segments for i in range(segments)]
    vertices, faces = [], []
    for (r1, y1), (r2, y2) in sorted(rings):
        for outward in (True, False):
            start = len(vertices)
            for r, y in ((r1, y1), (r2, y2)):
                vertices.extend((r * cos(t), y, r * sin(t)) for t in angles)
            for i in range(segments):
                j = (i + 1) % segments
                quad = [start + i, start + j, start + segments + j, start + segments + i]
                faces.append(quad if outward else quad[::-1])
    return Mesh.from_vertices_and_faces(vertices, faces)
