"""Meshes of machine components, from their 3D DXF drawings, and the lines of 2D drawings (tools).

The 3D bodies in these drawings are 3DFACE entities and polyface POLYLINEs; their LWPOLYLINEs are flat
drawing lines and are skipped. A converted mesh is cached next to its drawing (``<name>.v2.mesh.json``)
so the drawing is read once.

In the machine's drawings neighbouring faces may look opposite ways, and some faces are drawn twice. A
viewer shades a corner by the mean of its faces' normals: opposite ones cancel out, and what is left
flickers as the view turns. So a converted mesh is put right first (`shadeable`).

Reading DXF needs the optional ``ezdxf`` package.
"""

from __future__ import annotations

import math
import os
from collections import defaultdict
from math import cos
from math import pi
from math import sin
from pathlib import Path

from compas.data import json_dump
from compas.data import json_load
from compas.datastructures import Mesh
from compas.geometry import Polyline
from compas.geometry import cross_vectors
from compas.geometry import dot_vectors

#: v2: the faces put right; meshes cached before are not used any more.
CACHE_SUFFIX = ".v2.mesh.json"

#: Faces meeting at more than this are shaded apart, as an edge (degrees); a turned body's facets
#: meet at less.
SHARP = 35.0


def _normal(points: list) -> list[float]:
    """The face's normal, as long as twice its area."""
    total = [0.0, 0.0, 0.0]
    a = points[0]
    for b, c in zip(points[1:], points[2:]):
        n = cross_vectors([q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)])
        total = [s + t for s, t in zip(total, n)]
    return total


def _turned_alike(faces: list[list[int]], points: list) -> list[list[int]]:
    """``faces``, turned so that neighbours look the same way, and each body's outwards."""
    by_edge = defaultdict(list)
    for i, face in enumerate(faces):
        for a, b in zip(face, face[1:] + face[:1]):
            by_edge[min(a, b), max(a, b)].append((i, a < b))
    turned: dict[int, bool] = {}
    out = [list(face) for face in faces]
    for first in range(len(faces)):
        if first in turned:
            continue
        turned[first] = False
        body = [first]
        for i in body:  # grows as it goes
            face = faces[i]
            for a, b in zip(face, face[1:] + face[:1]):
                sharing = by_edge[min(a, b), max(a, b)]
                if len(sharing) != 2:  # an open edge, or where bodies touch
                    continue
                other, forward = sharing[0] if sharing[1][0] == i else sharing[1]
                if other not in turned:
                    # neighbours that look the same way run along their edge in opposite directions
                    turned[other] = turned[i] != (forward == (a < b))
                    body.append(other)
        for i in body:
            if turned[i]:
                out[i].reverse()
        middle = points[out[first][0]]
        volume = sum(
            dot_vectors([p - q for p, q in zip(points[out[i][0]], middle)], _normal([points[v] for v in out[i]]))
            for i in body
        )
        if volume < 0:
            for i in body:
                out[i].reverse()
    return out


def shadeable(mesh: Mesh) -> Mesh:
    """``mesh`` with each face once, all looking outwards, and its corners split at sharp edges."""
    points = {v: mesh.vertex_coordinates(v) for v in mesh.vertices()}
    once = {}
    for f in mesh.faces():
        face = mesh.face_vertices(f)
        once.setdefault(tuple(sorted(tuple(round(c, 2) for c in points[v]) for v in face)), face)
    faces = _turned_alike(list(once.values()), points)

    normals = []
    for face in faces:
        n = _normal([points[v] for v in face])
        length = math.sqrt(dot_vectors(n, n))
        normals.append([c / length for c in n] if length > 1e-9 else [0.0, 0.0, 0.0])
    corners: dict[int, list[tuple[list, int]]] = defaultdict(list)  # vertex -> (normal, its copy for faces like that)
    new_points: list = []
    new_faces = []
    alike = math.cos(math.radians(SHARP))
    for face, normal in zip(faces, normals):
        new = []
        for v in face:
            copy = next((i for n, i in corners[v] if dot_vectors(n, normal) >= alike), None)
            if copy is None:
                copy = len(new_points)
                new_points.append(points[v])
                corners[v].append((normal, copy))
            new.append(copy)
        new_faces.append(new)
    return Mesh.from_vertices_and_faces(new_points, new_faces)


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
    mesh = shadeable(_mesh_from_dxf(path))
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
