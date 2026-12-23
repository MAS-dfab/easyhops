"""The machine layout file (.jlx) for one beam: where its consoles stand, the clamps on them and
where the workpiece lies, for Campus to set up the table from.

Written as Campus itself saves a layout (a ``T2-Prototype`` layout saved by Campus is the
reference): every console of a field as a ``Traverse`` at its machine X, a ``pad`` on each console
that carries a clamp, giving its type, machine Y and the footprints of its carrier and cup, and
the workpiece with its reference corner on the zero point ``AV``, on top of the cups.

A beam longer than the first field reaches into the second: then both fields are used and linked,
each holding the workpiece, as the production layouts written by `easyhops.generate_jlx` were.
"""

from __future__ import annotations

import ntpath
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import List
from typing import Sequence
from typing import Tuple

from . import placement
from .layout import Machine

#: The traverse's extent around its X in Campus layouts (mm), and across the table.
TRAVERSE_LEFT, TRAVERSE_RIGHT = 75.5, 102.0
TRAVERSE_TOP, TRAVERSE_BOTTOM = 1580.0, -45.0
#: Campus shows a pad's Y counted from here (mm): ``Display Y = PAD_DISPLAY_FROM - Y``.
PAD_DISPLAY_FROM = 1551.42
#: The zero point's stop id in Campus layouts.
STOP_ID = 3


def _text(parent: ET.Element, tag: str, value=None) -> ET.Element:
    element = ET.SubElement(parent, tag)
    if value is not None:
        element.text = value if isinstance(value, str) else _number(value)
    return element


def _number(value) -> str:
    if isinstance(value, bool):
        return str(value)
    value = round(float(value), 6)
    return str(int(value)) if value == int(value) else repr(value)


def _xyz(parent: ET.Element, tag: str, x, y, z) -> None:
    element = _text(parent, tag)
    for name, value in (("XPos", x), ("YPos", y), ("ZPos", z)):
        _text(element, name, value)


def _bounds(parent: ET.Element, top, bottom, left, right) -> None:
    element = _text(parent, "Bounds")
    for name, value in (("Top", top), ("Bottom", bottom), ("Left", left), ("Right", right)):
        _text(element, name, value)


def _excel_time(moment: datetime) -> float:
    """Campus's time stamp: days since 30 December 1899."""
    return (moment - datetime(1899, 12, 30)).total_seconds() / 86400.0


def layout_xml(
    machine: Machine,
    hop_name: str,
    hop_dir: str,
    dimensions: Tuple[float, float, float],
    consoles: Sequence[float],
    clamps: List[dict],
    moment: datetime = None,
) -> str:
    """The .jlx for one beam, as text.

    Parameters
    ----------
    machine : Machine
    hop_name : str
        The job's file name, e.g. ``"M0L1_67.hop"``.
    hop_dir : str
        The folder Campus finds it in, e.g. ``"C:\\Campus_V8\\Data\\Hops\\Hop\\T2\\"``.
    dimensions : tuple
        The workpiece's DX, DY, DZ (mm).
    consoles : list
        The six K values (workpiece X, mm), as the job's VARS hold them.
    clamps : list
        ``{"console", "y", "type", "rotation"}`` per clamp, y in workpiece coordinates; ``rotation``
        (degrees, 0 when missing) is the cup's ``Rot``.
    """
    dx, dy, dz = dimensions
    x0, y0 = placement.workpiece_origin(machine)
    xs = [placement.console_machine_x(machine, k) for k in placement.console_variables(consoles).values()]
    clamp_on = {c["console"]: c for c in clamps}
    fields_used = [f.index for f in machine.fields if f.min_x < x0 + dx and x0 < f.max_x] or [0]
    linked = len(fields_used) > 1

    root = ET.Element("Data")
    head = _text(root, "HeadInfo")
    _text(head, "ActiveMachine", machine.name)
    _text(head, "TableConfig", "")
    _text(head, "TimeStamp", _excel_time(moment or datetime.now()))
    _text(head, "Checksume", 2)
    _text(head, "ActiveFields", 0)
    _text(head, "Activated", -3 if linked else 0)
    _text(head, "FieldLink", 3 if linked else 0)
    _text(head, "Info", "")
    _text(head, "Version", 2)
    _text(head, "Mode", 0)
    _text(head, "AutoStart", 0)

    for f in machine.fields:
        used = f.index in fields_used
        workpiece_id = f.index
        field = _text(root, "Fields")
        _text(field, "FieldID", f.index)
        _text(field, "type", 0)
        _text(field, "Used", used)
        scenes = _text(field, "Scenes")
        scene = _text(scenes, "SceneData")
        _text(scene, "Mode", 0)
        _text(scene, "Checksume", 0)
        _text(scene, "Name", "")
        for console in (c for c in machine.consoles if c.field == f.index):
            x = xs[console.index]
            clamp = clamp_on.get(console.index)
            under = used and x0 <= x <= x0 + dx
            traverse = _text(scenes, "Traverse")
            data = _text(traverse, "TraverseData")
            _text(data, "TraverseID", console.index)
            _text(data, "type", 0)
            _text(data, "FieldID", f.index)
            _xyz(data, "Position", x, console.y, 0)
            _text(data, "Used", bool(under and clamp))
            _xyz(data, "Display", x - x0, 0, 0)
            _bounds(data, TRAVERSE_TOP, TRAVERSE_BOTTOM, x - TRAVERSE_LEFT, x + TRAVERSE_RIGHT)
            _text(data, "Height", 0)
            if clamp is None or clamp["type"] not in machine.clamp_types:
                continue
            kind = machine.clamp_types[clamp["type"]]
            y = y0 + clamp["y"]
            pad = _text(traverse, "pad")
            pad_data = _text(pad, "PadData")
            _text(pad_data, "PadID", 1)
            _text(pad_data, "PadType", kind.name)
            _text(pad_data, "BaseRot", 0)
            _xyz(pad_data, "Position", x, y, 0)
            _text(pad_data, "Used", under)
            _text(pad_data, "WorkpieceID", workpiece_id if under else -1)
            _xyz(pad_data, "Display", 0, PAD_DISPLAY_FROM - y, 0)
            left, right, bottom, top = placement.carrier_box(machine, kind.name)
            _bounds(pad_data, y + top, y + bottom, x + left, x + right)
            _text(pad_data, "Height", kind.height)
            cup = _text(pad, "Clamps")
            _text(cup, "ID", 0)
            _xyz(cup, "Position", 0, 0, 0)
            _text(cup, "ClampType", kind.name)
            rotation = clamp.get("rotation", 0)
            _text(cup, "Rot", rotation)
            left, right, bottom, top = placement.cup_box(machine, kind.name, rotation)
            _bounds(cup, y + top, y + bottom, x + left, x + right)
            _text(cup, "Height", 0)
        if used:
            _workpiece(field, workpiece_id, f.index, hop_name, hop_dir, dimensions, (x0, y0, machine.workpiece_z))

    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def _workpiece(parent, workpiece_id, field_index, hop_name, hop_dir, dimensions, origin) -> None:
    hop_dir = hop_dir if not hop_dir or hop_dir.endswith(("\\", "/")) else hop_dir + "\\"
    workpiece = _text(parent, "Workpiece")
    _text(workpiece, "ID", workpiece_id)
    _text(workpiece, "Field", field_index)
    _text(workpiece, "Name", hop_name)
    _text(workpiece, "Path", hop_dir)
    _text(workpiece, "RelPath", _relative(hop_dir))
    _text(workpiece, "JobRelPath", "")
    _text(workpiece, "Info", "")
    _text(workpiece, "RotCode", 0)
    _text(workpiece, "StopID", STOP_ID)
    _text(workpiece, "StopName", placement.REFERENCE_ZERO_POINT)
    offset = _text(workpiece, "Offset")
    for name in ("XOff", "YOff", "ZOff"):
        _text(offset, name, 0)
    mirror = _text(workpiece, "Mirror")
    _text(mirror, "XMirr", False)
    _text(mirror, "YMirr", False)
    _text(workpiece, "Count", 0)
    for name, value in zip(("DX", "DY", "DZ"), dimensions):
        variable = _text(workpiece, "Variable")
        _text(variable, "VarName", name)
        _text(variable, "VarValue", value)
    where = _text(workpiece, "Placement")
    for name, value in zip("XYZ", origin):
        _text(where, name, value)
    size = _text(workpiece, "Dimensions")
    for name, value in zip("XYZ", dimensions):
        _text(size, name, value)


def _relative(hop_dir: str) -> str:
    """The folder relative to Campus's HOPS folder (``...\\Data\\Hops\\Hop\\``), as Campus stores it."""
    marker = "\\data\\hops\\hop\\"
    lowered = hop_dir.lower()
    return hop_dir[lowered.index(marker) + len(marker) :] if marker in lowered else ntpath.basename(hop_dir.rstrip("\\/"))


def write_layout(path, machine: Machine, hop_name: str, hop_dir: str, dimensions, consoles, clamps) -> None:
    """Write `layout_xml` to ``path``, UTF-8 with a byte order mark and CRLF lines, as Campus saves it."""
    text = layout_xml(machine, hop_name, hop_dir, dimensions, consoles, clamps)
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as handle:
        handle.write(text)
