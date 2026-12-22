"""Copy the 7235C_219 machine, console, clamp and tool geometry from a Campus V8 install.

Only the components the machine's component definition (.mcd) references are copied.
Usage: python copy_machine_assets.py <campus System folder> <destination folder>
"""

import re
import shutil
import sys
from pathlib import Path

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

# tool and tool holder drawings
for path in (mtm / "DXF" / "Tools" / "_RFL").rglob("*.dxf"):
    copy(path, "tools/" + path.relative_to(mtm / "DXF" / "Tools" / "_RFL").as_posix())

# the simulation model: kinematic tree (head, housing, consoles) and its meshes
sim = system / "Moduls" / "BetterSIM" / "mwsimfiles" / "xml" / MACHINE / "WoC"
for path in sim.iterdir():
    if path.suffix.lower() in (".xml", ".stl"):
        copy(path, f"simulation/{path.name}")

print(len(copied), "files copied to", dest)
print("referenced but not found:", missing)
