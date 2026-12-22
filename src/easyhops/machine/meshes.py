"""Meshes of machine components, from their 3D DXF drawings.

The 3D bodies in these drawings are 3DFACE entities and polyface POLYLINEs; their LWPOLYLINEs are flat
drawing lines and are skipped. A converted mesh is cached next to its drawing (``<name>.mesh.json``)
so the drawing is read once. Reading DXF needs the optional ``ezdxf`` package.
"""

from __future__ import annotations

import os
from pathlib import Path

from compas.data import json_dump
from compas.data import json_load
from compas.datastructures import Mesh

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
