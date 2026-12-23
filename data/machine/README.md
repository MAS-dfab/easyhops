# Machine geometry

Geometry of the CNC machine, its consoles, clamps and tools, for rendering (e.g. in the
HOPS editor). The files are copied from a Campus V8 install and are **not** in git
(`data/machine/*/` is ignored): rebuild them on each computer with

```
python scripts/copy_machine_assets.py "C:/Campus_V8/System" data/machine/7235C_219
```

## 7235C_219

| Folder | Source in `Campus_V8/System` | What |
|---|---|---|
| `definition/` | `MTManager/MDATA/7235C_219/` | `.mcd` component layout (consoles, clamps, fields), `.mac` machine parameters, `.too` the machine's tool file (UTF-16) |
| `components/` | `MTManager/DXF/Components/` | Machine frame (`Machine/7235K_495`), console (`Traverse/7235`), console labels, stops, clamp carriers and vacuum cups (`ClampCarrier/Konsole`, `Clamp/Konsole`); `*_MW_Simu_3D.dxf` are the 3D versions |
| `tools/` | `MTManager/DXF/Tools/` | The tool and tool holder side drawings the `.too` names, at the same place below `Tools/` (`_RFL/Tool/…`, `cutter_01.dxf`, …) |
| `simulation/` | `Moduls/BetterSIM/mwsimfiles/xml/7235C_219/WoC/` | Simulation model: kinematic tree (`7235C_219.xml`) and its meshes (head, housing, consoles) |

Layout facts from `definition/7235C_219.mcd`:

- Two fields: A spans X -200..2534 (consoles travel 61..2534), D spans X 2534..5007.
- Six consoles (`MCDef0`..`MCDef5`, geometry `Traverse/7235`), three per field, at Y 55, each moving along X only.
  Their positions are the `K1`..`K6` values easyhops writes to the job and to the `.jlx` layout.
- Clamps sit on the consoles: a carrier (`Carrier_114x140_180`) moving along Y and turning, carrying a vacuum cup
  (`Vacuum_114x140x125` and other sizes), cup height 125.
