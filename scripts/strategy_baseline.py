"""Record what every strategy exports, and check later runs against it.

A safety net for changing strategy code: every processing of the given BTLx files is run through every
strategy of its kind, with each long side of its beam as ``machine_ref_side_index``, and the HOPS text
(or the error) is stored. ``check`` runs the same again and lists every case whose result changed.

    python scripts/strategy_baseline.py record path/to/a.btlx path/to/b.btlx
    python scripts/strategy_baseline.py check  path/to/a.btlx path/to/b.btlx

The baseline is written to ``data/baseline/strategies.json.gz`` (gitignored: it is made from the
files given, which live elsewhere).
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from pathlib import Path

BASELINE = Path(__file__).resolve().parent.parent / "data" / "baseline" / "strategies.json.gz"

# The strategy calls, by processing: (class, method, variant name, extra arguments). Variants cover
# the options that change the output; everything else stays at its default.
CALLS = {
    "BirdsMouth": [
        ("BirdsMouthStrategies", "milling", "first_cut", {"first_cut": True}),
        ("BirdsMouthStrategies", "milling", "second_cut", {"first_cut": False}),
    ],
    "DoubleCut": [
        ("DoubleCutStrategies", "milling", "step_depth_15", {"first_cut": True, "step_depth": 15.0}),
        ("DoubleCutStrategies", "pocketing", "default", {}),
    ],
    "JackRafterCut": [
        ("JackRafterCutStrategies", "sawing", "default", {}),
        ("JackRafterCutStrategies", "milling", "default", {}),
        ("JackRafterCutStrategies", "open_pocket", "default", {}),
        ("JackRafterCutStrategies", "contour_pocket", "default", {}),
    ],
    "Lap": [
        ("LapStrategies", "milling", "default", {}),
        ("LapStrategies", "pocketing", "default", {}),
    ],
    "LongitudinalCut": [("LongitudinalCutStrategies", "contouring", "default", {})],
    "Drilling": [
        ("DrillingStrategies", "drilling", "default", {}),
        ("DrillingStrategies", "pre_drilling", "default", {}),
        ("DrillingStrategies", "pocketing", "default", {}),
    ],
    "StepJoint": [("StepJointStrategies", "milling", "default", {})],
    "Pocket": [("PocketStrategies", "pocketing", "default", {})],
}


# Contours get a random name each run (KB ('f83d', ...), KonturFraesen ('f83d', ...)): numbered in order instead.
_CONTOUR_NAME = re.compile(r"(\b(?:KB|KonturFraesen) \(')([0-9a-f]{4})(')")


def _normalized(text: str) -> str:
    names = {}
    return _CONTOUR_NAME.sub(lambda m: m.group(1) + names.setdefault(m.group(2), f"contour{len(names) + 1}") + m.group(3), text)


def run(paths: list[str]) -> dict:
    """Every case's result: ``"file|beam|processing|class.method|variant|side" -> HOPS text or error``."""
    from compas_timber.btlx import BTLxReader

    import easyhops.strategies as strategies
    from easyhops.hop_core import HopsSystemVars
    from easyhops.hop_job import HOPSJob

    results = {}
    for path in paths:
        model = BTLxReader().read(path)
        for beam in model.beams:
            for side in range(4):
                beam.attributes["ref_side_index"] = side
                HopsSystemVars.reset_all()
                HOPSJob.from_element(beam)  # seeds the part's dimensions for this side up
                for index, processing in enumerate(beam.features):
                    for class_name, method, variant, kwargs in CALLS.get(processing.PROCESSING_NAME, []):
                        key = "|".join((Path(path).name, beam.name, f"{index}:{processing.PROCESSING_NAME}", f"{class_name}.{method}", variant, f"RS{side + 1} up"))
                        try:
                            call = getattr(getattr(strategies, class_name), method)
                            machinings = call(processing, machine_ref_side_index=side, **kwargs)
                            results[key] = _normalized("\n".join(str(m) for m in machinings))
                        except Exception as error:  # the baseline records refusals and failures too
                            results[key] = f"ERROR {type(error).__name__}: {error}"
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("record", "check"))
    parser.add_argument("btlx", nargs="+")
    args = parser.parse_args(argv)

    results = run(args.btlx)
    if args.mode == "record":
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(BASELINE, "wt", encoding="utf-8") as handle:
            json.dump(results, handle, indent=0, sort_keys=True)
        errors = sum(v.startswith("ERROR") for v in results.values())
        print(f"recorded {len(results)} cases ({len(results) - errors} exported, {errors} refused or failed) to {BASELINE}")
        return 0

    with gzip.open(BASELINE, "rt", encoding="utf-8") as handle:
        baseline = json.load(handle)
    differ = sorted(k for k in baseline.keys() & results.keys() if baseline[k] != results[k])
    # a refusal that only says it differently is expected while strategies move to declared work planes
    reworded = [k for k in differ if baseline[k].startswith("ERROR") and results[k].startswith("ERROR")]
    changed = [k for k in differ if k not in reworded]
    missing, new = sorted(baseline.keys() - results.keys()), sorted(results.keys() - baseline.keys())
    for key in changed:
        was, now = baseline[key], results[key]
        print(f"CHANGED {key}\n  was: {was.splitlines()[0][:150] if was else '(nothing)'}\n  now: {now.splitlines()[0][:150] if now else '(nothing)'}")
    for message in sorted({results[k] for k in reworded}):
        print(f"REFUSED {sum(results[k] == message for k in reworded)}x {message[:200]}")
    for key in missing:
        print(f"MISSING {key}")
    for key in new:
        print(f"NEW     {key}")
    print(f"{len(results)} cases: {len(changed)} changed, {len(reworded)} refusals reworded, {len(missing)} missing, {len(new)} new")
    return 1 if changed or missing else 0


if __name__ == "__main__":
    sys.exit(main())
