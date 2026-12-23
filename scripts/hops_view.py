"""Open a .hop in HOPS 8, report whether HOPS found errors, take screenshots, close HOPS again.

For checking exported files (golden files): what HOPS reads, draws and simulates is what the machine
will do. Needs Windows, an installed HOPS 8 and ``pywinauto`` (``pip install pywinauto``).

    python scripts/hops_view.py FILE.hop                  # 2D view
    python scripts/hops_view.py FILE.hop --3d             # and the 3D view
    python scripts/hops_view.py FILE.hop --export         # and BetterSim's cut part as FILE.stl
    python scripts/hops_view.py FILE.hop --keep           # leave HOPS open afterwards

Screenshots are written next to the file (``FILE_2d.png``, ``FILE_3d.png``, ``FILE_bettersim.png``).
``--export`` runs BetterSim, HOPS's material removal simulation, to its end and exports the part it cut
in HOPS's frame of the part (x along it, y from the front, z from the bottom). HOPS is closed without
saving. Its menus and lists are drawn by HOPS itself and cannot be read as text, so errors are detected
from the error window's presence; its text is in the screenshot. HOPS takes the mouse and the screen
while this runs.
"""

from __future__ import annotations

import argparse
import configparser
import shutil
import subprocess
import sys
import time
from pathlib import Path

LAUNCHER = Path(r"C:\Program Files\Hops8\System\Hops.exe")
SETTINGS = Path(r"C:\Campus_V8\System\Settings")
MAIN_WINDOW = "THOPSMainForm"
ERROR_WINDOW = "TListForm"  # "Errors occurred!"
BETTERSIM = "TBetterSimIntegratedFrame"
EXPORT = "TExportFrame"
CHECKBOX = -16  # a tree item's checkbox, left of its label
FAST_FORWARD = (222, 23)  # in BetterSim's toolbar, which HOPS draws itself


def _wait(condition, timeout: float, step: float = 0.5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = condition()
        if result:
            return result
        time.sleep(step)
    return None


def _main_window(path: Path):
    from pywinauto import Desktop

    for window in Desktop(backend="uia").windows():
        if window.class_name() == MAIN_WINDOW and str(path).lower() in window.window_text().lower():
            return window
    return None


def _running(pid: int) -> bool:
    tasks = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in tasks


def _child(window, class_name: str):
    return next((d for d in window.descendants() if d.class_name() == class_name), None)


def _setting(file: str, section: str, key: str) -> str:
    settings = configparser.ConfigParser(interpolation=None, strict=False)
    settings.read(SETTINGS / file, encoding="latin-1")
    return settings[section][key]


def _bettersim_key() -> str:
    """BetterSim's key as HOPS is set up (a Windows key code: 112 is F1), whatever its menu says."""
    return "{F%d}" % (int(_setting("Hops.ini", "HOPS", "KeyBetterSim")) - 111)


def _run_bettersim(window):
    """Start BetterSim and run it to its end; returns its frame."""
    from pywinauto.keyboard import send_keys

    window.set_focus()
    send_keys(_bettersim_key())
    frame = _wait(lambda: _child(window, BETTERSIM), timeout=60)
    if frame is None:
        raise TimeoutError("HOPS did not open BetterSim within 60 s.")
    from PIL import ImageChops

    # BetterSim's timer, next to "Refinement OK", runs while it simulates and stops at the end
    toolbar, refine = _child(frame, "TToolbar8"), _child(frame, "TRefineFrame")
    window.set_focus()
    toolbar.click_input(coords=FAST_FORWARD)
    last, steady, started = None, 0, False
    deadline = time.time() + 600
    while time.time() < deadline and not (started and steady >= 3):
        time.sleep(1)
        timer = refine.capture_as_image().crop((0, 0, 400, refine.rectangle().height()))
        if last is not None:
            moved = ImageChops.difference(timer, last).getbbox() is not None
            started, steady = started or moved, 0 if moved else steady + 1
        last = timer
    if not started:
        raise TimeoutError("BetterSim did not start.")
    if steady < 3:
        raise TimeoutError("BetterSim did not finish within 10 minutes.")
    return frame


def _export(window, frame, target: Path) -> Path:
    """Export the part BetterSim cut to ``target`` (an .stl)."""
    tab = next(d for d in frame.descendants() if d.element_info.control_type == "TabItem" and d.window_text().strip() == "Export")
    window.set_focus()
    tab.click_input()
    export = _wait(lambda: _child(frame, EXPORT), timeout=10)  # made when the tab is first shown
    if export is None:
        raise TimeoutError("BetterSim's export did not open.")
    time.sleep(1)
    button = _child(export, "TButton")
    # the tree lists the workpiece and the pieces it was cut into; ticking the workpiece ticks them all
    workpiece = next(d for d in export.descendants() if d.element_info.control_type == "TreeItem")
    for _ in range(3):
        workpiece.click_input(coords=(CHECKBOX, workpiece.rectangle().height() // 2))
        if _wait(button.is_enabled, timeout=2):
            break
    else:
        raise RuntimeError("Could not tick the workpiece in BetterSim's export.")
    _child(export, "TFolderEdit8").set_edit_text(str(target.parent) + "\\")

    folders = {target.parent, Path(_setting("BetterSimIntegrated.ini", "BetterSimIntegrated", "ExportPfad"))}
    before = {f: f.stat().st_mtime for folder in folders for f in folder.glob("*.STL")}
    button.invoke()
    # HOPS falls back to its own export folder at times; each file holds the whole part and its offcuts
    written = _wait(lambda: sorted(f for folder in folders for f in folder.glob("*.STL") if before.get(f) != f.stat().st_mtime), timeout=20)
    if not written:
        raise TimeoutError("BetterSim wrote no STL.")
    time.sleep(1)  # let HOPS finish writing
    source = written[0]
    if source.name.lower() == target.name.lower() and source.parent == target.parent:
        source.rename(target)  # HOPS wrote it under the target's name, in other letter case
    else:
        shutil.copyfile(source, target)
    for f in written[1:] if source.parent == target.parent and source.name.lower() == target.name.lower() else written:
        f.unlink()
    return target


def _shot(window, path: Path) -> Path:
    window.set_focus()
    time.sleep(0.5)
    window.capture_as_image().save(path)
    return path


def view(path: Path, three_d: bool = False, export: bool = False, keep: bool = False) -> dict:
    """Open ``path`` in HOPS and return ``{"errors": bool, "shots": [paths], "stl": path or None}``."""
    from pywinauto.keyboard import send_keys

    if _main_window(path):
        raise RuntimeError(f"{path.name} is already open in HOPS: close it first.")
    subprocess.Popen([str(LAUNCHER), str(path)], cwd=str(LAUNCHER.parent))
    window = _wait(lambda: _main_window(path), timeout=120)
    if window is None:
        raise TimeoutError(f"HOPS did not open {path} within 120 s.")

    try:
        # HOPS computes the drawing after the window appears, and shows errors at the end of that
        error = _wait(lambda: _child(window, ERROR_WINDOW), timeout=5)
        result = {"errors": error is not None, "shots": [], "stl": None}
        stem = path.with_suffix("")
        result["shots"].append(_shot(window, Path(f"{stem}_2d.png")))
        if error is not None:
            next(d for d in error.descendants() if d.window_text() == "OK").click_input()

        if three_d:
            window.set_focus()
            send_keys("{F6}")
            time.sleep(2)
            result["shots"].append(_shot(window, Path(f"{stem}_3d.png")))
        if export:
            frame = _run_bettersim(window)
            result["shots"].append(_shot(window, Path(f"{stem}_bettersim.png")))
            result["stl"] = _export(window, frame, path.with_suffix(".stl"))
    finally:
        if not keep:
            pid = window.process_id()
            window.close()
            # the window goes before the process does; a launch meanwhile would be handed to the closing HOPS
            if _wait(lambda: not _running(pid), timeout=20) is None:
                print("HOPS is still open: it may be asking something; please check it.", file=sys.stderr)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("hop")
    parser.add_argument("--3d", dest="three_d", action="store_true", help="also screenshot the 3D view")
    parser.add_argument("--export", action="store_true", help="run BetterSim to its end and export the part it cut as FILE.stl")
    parser.add_argument("--keep", action="store_true", help="leave HOPS open")
    args = parser.parse_args(argv)

    result = view(Path(args.hop).resolve(), three_d=args.three_d, export=args.export, keep=args.keep)
    print("errors:", "yes (see the 2D screenshot)" if result["errors"] else "none")
    for shot in result["shots"]:
        print("screenshot:", shot)
    if result["stl"]:
        print("part:", result["stl"])
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
