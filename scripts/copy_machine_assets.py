"""Copy the 7235C_219 machine, console, clamp and tool geometry from a Campus V8 install.

Only the components the machine's component definition (.mcd) references are copied.
Usage: python copy_machine_assets.py <campus System folder> <destination folder>
"""

import re
import shutil
import sys
from pathlib import Path
from pathlib import PureWindowsPath

MACHINE = "7235C_219"

system, dest = Path(sys.argv[1]), Path(sys.argv[2])
mtm = system / "MTManager"
components = mtm / "DXF" / "Components"
copied = []


def copy(src: Path, rel: str) -> None:
    target = dest / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, target)
    copied.append(rel)


# machine definition: component layout, parameters, the machine's own tool file
for suffix in (".mcd", ".mac", ".too"):
    copy(mtm / "MDATA" / MACHINE / f"{MACHINE}{suffix}", f"definition/{MACHINE}{suffix}")

# components the layout references, each with its 3D simulation version when there is one
mcd = (mtm / "MDATA" / MACHINE / f"{MACHINE}.mcd").read_text(encoding="utf-16")
names = sorted({name.replace("\\", "/") for name in re.findall(r"^DXF=(.+\.dxf)\s*$", mcd, re.M | re.I)})
index = {}
for path in components.rglob("*.dxf"):
    index.setdefault(path.relative_to(components).as_posix().lower(), path)
    index.setdefault(path.name.lower(), path)
missing = []
for name in names:
    stem = name[:-4]
    found = False
    for candidate in (name, f"{stem}_MW_Simu_3D.dxf", f"{stem}_3D.dxf"):
        key = candidate.lower()
        hits = [p for k, p in index.items() if k == key or k.endswith("/" + key)]
        for hit in {h.resolve() for h in hits}:
            copy(hit, "components/" + hit.relative_to(components.resolve()).as_posix())
            found = True
    if not found:
        missing.append(name)

# the tool and tool holder drawings the machine's tool file names, at their place below DXF/Tools
# (Machine.tool_drawing finds them there); one the file names at a place it is not is looked up by name
tools = mtm / "DXF" / "Tools"
too = (mtm / "MDATA" / MACHINE / f"{MACHINE}.too").read_text(encoding="utf-16")
for reference in sorted({r.strip() for r in re.findall(r"^(?:DrawingSide|ToolHolderDrawingSide)=(.*)$", too, re.M)} - {""}):
    parts = PureWindowsPath(reference).parts
    parts = parts[1:] if parts[0].lower() == "tools" else parts
    source = tools.joinpath(*parts)
    if not source.is_file():
        hits = sorted(tools.rglob(parts[-1]))
        if not hits:
            missing.append(reference)
            continue
        source = hits[0]
    copy(source, "tools/" + "/".join(parts))

# the simulation model: kinematic tree (head, housing, consoles) and its meshes
sim = system / "Moduls" / "BetterSIM" / "mwsimfiles" / "xml" / MACHINE / "WoC"
for path in sim.iterdir():
    if path.suffix.lower() in (".xml", ".stl"):
        copy(path, f"simulation/{path.name}")

print(len(copied), "files copied to", dest)
print("referenced but not found:", missing)
