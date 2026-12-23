"""The CNC machine's table (fields, consoles, clamps) and the meshes to draw it."""

from .layout import DEFAULT_CLAMP
from .layout import DEFAULT_MACHINE
from .layout import ClampType
from .layout import Console
from .layout import Field
from .layout import Machine
from .layout import ZeroPoint
from .layout import load_machine
from .meshes import component_mesh
from .meshes import drawing_polylines
from .meshes import revolved_mesh

__all__ = [
    "DEFAULT_CLAMP",
    "DEFAULT_MACHINE",
    "ClampType",
    "Console",
    "Field",
    "Machine",
    "ZeroPoint",
    "component_mesh",
    "drawing_polylines",
    "revolved_mesh",
    "load_machine",
]
