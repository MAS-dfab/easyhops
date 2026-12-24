"""The machine's table: fields, consoles and clamp types, read from its component definition (.mcd).

Coordinates are the machine's, in mm: X along the table, Y from front to back, Z up from the console tops.
Consoles move along X only; clamps sit on a console at a Y and carry the workpiece on their cups.
See ``data/machine/README.md`` for where the files come from.
"""

from __future__ import annotations

import configparser
import os
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from pathlib import PureWindowsPath
from typing import Dict
from typing import List
from typing import Optional

from .. import DATA

DEFAULT_MACHINE = "7235C_219"
DEFAULT_CLAMP = "114x140x125"
MACHINE_DATA = Path(DATA) / "machine"


@dataclass(frozen=True)
class Field:
    """A table field: the X range its consoles travel in."""

    index: int
    min_x: float
    max_x: float
    travel_min_x: float
    travel_max_x: float
    workpiece_z: float  # height of the cup tops, where a workpiece rests


@dataclass(frozen=True)
class Console:
    """A console (traverse): moves along X within its field; ``x`` is its position in the definition."""

    index: int  # 0..5, written as K1..K6
    field: int
    x: float
    y: float
    component: str  # path of its geometry, relative to the components folder
    stops: tuple = ()  # its workpiece stops, (component, machine Y), moving with it


@dataclass(frozen=True)
class ClampType:
    """A clamp: a carrier riding on a console and the vacuum cup on it."""

    name: str
    carrier: str
    cup: str
    height: float  # cup top above the console top
    angle: float  # DAngle: the step Campus lets it be turned by; layouts place it unturned
    cup_offset_y: float = 0.0


@dataclass(frozen=True)
class ZeroPoint:
    """A workpiece reference position on the table (e.g. AV: field A, front stop)."""

    name: str
    x: float
    y: float


@dataclass
class Machine:
    """The table of one machine: what consoles and clamps it has, where they may go, what they look like."""

    name: str
    folder: Path
    frame: str
    fields: List[Field]
    consoles: List[Console]
    clamp_types: Dict[str, ClampType]
    zero_points: Dict[str, ZeroPoint]
    stops: List[str] = field(default_factory=list)

    @property
    def components(self) -> Path:
        return self.folder / "components"

    def component_path(self, name: str, three_d: bool = True) -> Path:
        """The file of component ``name``; its 3D simulation version when there is one and ``three_d``."""
        path = self.components / name
        if three_d:
            for suffix in ("_MW_Simu_3D.dxf", "_3D.dxf"):
                candidate = path.with_name(path.stem + suffix)
                if candidate.exists():
                    return candidate
        return path

    @property
    def tool_file(self) -> Path:
        """The machine's tool file (.too), copied with its definition; read it with `easyhops.tool_library.ToolLibrary`."""
        return self.folder / "definition" / f"{self.name}.too"

    def tool_drawing(self, reference: str) -> Optional[Path]:
        """The copied drawing a tool file names (``Tools\\_RFL\\Tool\\x.dxf``, relative to Campus's
        ``MTManager/DXF``), or None when it names none or the drawing was not found in Campus."""
        if not reference:
            return None
        parts = PureWindowsPath(reference).parts
        if parts and parts[0].lower() == "tools":
            parts = parts[1:]
        path = self.folder.joinpath("tools", *parts)
        return path if path.is_file() else None

    def console_travel(self, console: Console) -> tuple:
        """The X range console ``console`` can be moved in: the whole table, across the fields (the
        consoles share one rail; `placement.check_supports` keeps them in order and apart)."""
        return self.fields[0].travel_min_x, self.fields[-1].travel_max_x

    @property
    def workpiece_z(self) -> float:
        return self.fields[0].workpiece_z

    def default_console_positions(self) -> List[float]:
        return [c.x for c in self.consoles]


def _float(section, key: str, default: float = 0.0) -> float:
    value = section.get(key)
    return float(value) if value not in (None, "") else default


def _path(value: str) -> str:
    return value.replace("\\", "/").lstrip("/")


def _find(components: Path, name: str) -> str:
    """``name`` as written in the definition, resolved to its path below ``components``."""
    name = _path(name)
    if (components / name).exists():
        return name
    for path in components.rglob(Path(name).name):
        if path.as_posix().lower().endswith(name.lower()):
            return path.relative_to(components).as_posix()
    return name


def load_machine(name: str = DEFAULT_MACHINE, folder: Optional[os.PathLike] = None) -> Machine:
    """Read machine ``name`` from its copied files (``data/machine/<name>`` unless ``folder`` is given).

    Raises
    ------
    FileNotFoundError
        When the machine's files have not been copied; see ``scripts/copy_machine_assets.py``.
    """
    folder = Path(folder) if folder else MACHINE_DATA / name
    mcd_path = folder / "definition" / f"{name}.mcd"
    if not mcd_path.exists():
        raise FileNotFoundError(f"No machine definition at {mcd_path}: copy the machine files with scripts/copy_machine_assets.py.")
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # keep key case
    parser.read_string(mcd_path.read_text(encoding="utf-16"))
    components = folder / "components"

    fields = []
    for index in range(int(parser["MachineFields"].get("FieldsCount", "0"))):
        s = parser[f"MachineField{index}"]
        fields.append(
            Field(
                index=index,
                min_x=_float(s, "FMode0_MinX"),
                max_x=_float(s, "FMode0_MaxX"),
                travel_min_x=_float(s, "FMode0_TravMinX"),
                travel_max_x=_float(s, "FMode0_TravMaxX"),
                workpiece_z=_float(s, "FMode0_ZOffset"),
            )
        )

    def field_of(x: float) -> int:
        return next((f.index for f in fields if f.min_x <= x < f.max_x), len(fields) - 1)

    consoles, clamp_types, stops = [], {}, set()
    count = int(parser["MachineComponents"].get("Count", "0"))
    for index in range(count):
        key = f"MCDef{index}"
        if key not in parser:
            continue
        s = parser[key]
        kind = s.get("Kind", "0")
        if kind == "2":  # console
            x = _float(s, "PosX")
            children = [parser[f"{key}MCDef{i}"] for i in range(int(s.get("Count", "0"))) if f"{key}MCDef{i}" in parser]
            own_stops = tuple((_find(components, c["DXF"]), _float(c, "PosY")) for c in children if c.get("Kind") == "5")
            stops.update(name for name, _ in own_stops)
            consoles.append(Console(len(consoles), field_of(x), x, _float(s, "PosY"), _find(components, s["DXF"]), own_stops))
        elif kind == "0" and s.get("Name"):  # clamp: carrier plus cup
            cup = parser[f"{key}MCDef0"] if f"{key}MCDef0" in parser else {}
            clamp_types[s["Name"]] = ClampType(
                name=s["Name"],
                carrier=_find(components, s["DXF"]),
                cup=_find(components, cup.get("DXF", "")) if cup else "",
                height=_float(s, "MCHeight", 125.0),
                angle=_float(s, "DAngle"),
                cup_offset_y=_float(cup, "PosY") if cup else 0.0,
            )

    zero_points = {}
    for index in range(1, int(parser["ZeroPoints"].get("ZeroPointsCount", "0")) + 1):
        s = parser[f"ZeroPoint{index}"]
        zero_points[s["Name"]] = ZeroPoint(s["Name"], _float(s, "X"), _float(s, "Y"))

    return Machine(
        name=name,
        folder=folder,
        frame=_find(components, parser["MachineComponents"]["DXF"]),
        fields=fields,
        consoles=consoles,
        clamp_types=clamp_types,
        zero_points=zero_points,
        stops=sorted(stops),
    )
