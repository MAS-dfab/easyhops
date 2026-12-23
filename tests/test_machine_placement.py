"""Console and clamp placement on a toy machine: two fields of three consoles."""

from pathlib import Path

from easyhops.machine import ClampType, Console, Field, Machine, ZeroPoint
from easyhops.machine.placement import MIN_CONSOLE_SPACING, check_supports, default_supports


def toy_machine():
    fields = [Field(0, -200, 2534, 61, 2534, 125), Field(1, 2534, 5007, 2534, 5007, 125)]
    xs = [350, 600, 900, 4100, 4400, 4700]
    consoles = [Console(i, 0 if x < 2534 else 1, x, 55, "Traverse/7235.dxf") for i, x in enumerate(xs)]
    clamp = ClampType("120x50x125_rot", "", "", 125, 180)
    return Machine("toy", Path("."), "frame.dxf", fields, consoles, {clamp.name: clamp}, {"AV": ZeroPoint("AV", 55.64, 38.22)})


def test_short_beam_uses_field_a_and_parks_the_rest():
    machine = toy_machine()
    consoles, clamps = default_supports(machine, 1200, 100, "120x50x125_rot")
    assert [c["console"] for c in clamps] == [0, 1]  # 900 mm between the end insets: two consoles
    assert consoles[0] == 150 and consoles[1] == 1050
    assert consoles[2] >= 1200  # parked past the beam's end
    assert consoles[3:] == [round(x - 55.64) for x in (4100, 4400, 4700)]  # field D untouched
    assert check_supports(machine, consoles, clamps, 1200, 100) == []


def test_long_beam_reaches_into_field_d():
    machine = toy_machine()
    consoles, clamps = default_supports(machine, 4000, 100, "120x50x125_rot")
    used = [c["console"] for c in clamps]
    assert 0 in used and 3 in used
    assert all(b - a >= MIN_CONSOLE_SPACING for a, b in zip(consoles, consoles[1:]))


def test_check_flags_travel_order_and_beam():
    machine = toy_machine()
    consoles, clamps = default_supports(machine, 1200, 100, "120x50x125_rot")
    consoles[1] = consoles[0] + 10
    clamps.append({"console": 5, "y": 50, "type": "120x50x125_rot"})
    problems = " ".join(check_supports(machine, consoles, clamps, 1200, 100))
    assert "K1 and K2" in problems and "K6 is not under the beam" in problems


def test_console_variables_and_flip_message():
    from easyhops.hop_core import VarsDefinition
    from easyhops.machine.job import set_console_variables
    from easyhops.machine.placement import flip_message

    consoles = [150.4, 1050, 1400, 4044.36, 4344.36, 4644.36]
    job = type("Job", (), {"vars": VarsDefinition(dx=1200, dy=100, dz=120)})()
    set_console_variables(job, consoles)
    assert job.vars.custom_vars["K1"]["value"] == 150 and job.vars.custom_vars["K6"]["value"] == 4644
    assert flip_message(consoles) == "flip beam 180deg, consoles K1=150 K2=1050 K3=1400 K4=4044 K5=4344 K6=4644"


def test_layout_places_workpiece_and_pads():
    import xml.etree.ElementTree as ET

    from easyhops.machine.jlx import layout_xml

    machine = toy_machine()
    consoles, clamps = default_supports(machine, 1200, 100, "120x50x125_rot")
    root = ET.fromstring(layout_xml(machine, "b.hop", "C:\\Campus_V8\\Data\\Hops\\Hop\\T2\\", (1200, 100, 120), consoles, clamps))
    fields = root.findall("Fields")
    assert [f.findtext("Used") for f in fields] == ["True", "False"]
    workpiece = fields[0].find("Workpiece")
    assert workpiece.findtext("RelPath") == "T2\\" and workpiece.findtext("Placement/X") == "55.64"
    pads = fields[0].findall("Scenes/Traverse/pad/PadData")
    assert len(pads) == 2 and all(p.findtext("Used") == "True" for p in pads)
    assert float(pads[0].findtext("Position/YPos")) == 38.22 + clamps[0]["y"]
    assert fields[1].find("Workpiece") is None and root.findtext("HeadInfo/FieldLink") == "0"


def test_layout_links_fields_for_a_long_beam():
    import xml.etree.ElementTree as ET

    from easyhops.machine.jlx import layout_xml

    machine = toy_machine()
    consoles, clamps = default_supports(machine, 4000, 100, "120x50x125_rot")
    root = ET.fromstring(layout_xml(machine, "b.hop", "", (4000, 100, 120), consoles, clamps))
    assert root.findtext("HeadInfo/FieldLink") == "3"
    assert [f.find("Workpiece") is not None for f in root.findall("Fields")] == [True, True]


# ---- which clamp fits the face --------------------------------------------------------------

import pytest  # noqa: E402

from easyhops.machine import placement  # noqa: E402

#: The two stock cups' face footprints around their clamp (x along, y across, mm), as the drawings give them.
CUPS = {"cup_wide": (-57.0, 57.0, -83.0, 57.0), "cup_rot": (-62.5, 62.5, -60.0, 15.0)}


@pytest.fixture
def stock_machine(monkeypatch):
    machine = toy_machine()
    machine.clamp_types = {
        "114x140x125": ClampType("114x140x125", "", "cup_wide", 125, 180),
        "125x75x125_rot": ClampType("125x75x125_rot", "", "cup_rot", 125, 180),
    }
    monkeypatch.setattr(placement, "_footprint", lambda m, component, face_only: CUPS.get(component, (0, 0, 0, 0)))
    return machine


def test_turned_box_quarter_turn():
    assert placement.turned_box((-57, 57, -83, 57), 90) == (-57, 83, -57, 57)
    assert placement.turned_box((-57, 57, -83, 57), 0) == (-57, 57, -83, 57)


@pytest.mark.parametrize(
    "width, expected",
    [(160, ("114x140x125", 0)), (130, ("125x75x125_rot", 90)), (100, ("125x75x125_rot", 0)), (75, ("125x75x125_rot", 0))],
)
def test_the_widest_cup_that_fits_the_face_turned_if_need_be(stock_machine, width, expected):
    assert placement.fitting_clamp(stock_machine, width) == expected


def test_no_cup_fits_a_narrow_face(stock_machine):
    with pytest.raises(placement.ClampError, match="No clamp fits the 60 mm wide face.*125x75x125_rot, is 75 mm across"):
        placement.fitting_clamp(stock_machine, 60)
    consoles, clamps = default_supports(stock_machine, 1200, 60)
    assert clamps == []
    assert any("No clamp fits the 60 mm" in p for p in check_supports(stock_machine, consoles, clamps, 1200, 60))


def test_a_chosen_clamp_must_fit_and_turn_as_it_can(stock_machine):
    with pytest.raises(placement.ClampError, match="140 mm across, wider than the 100 mm face"):
        placement.placed_clamp(stock_machine, 0, 100, "114x140x125")
    with pytest.raises(placement.ClampError, match="does not turn 45"):
        placement.placed_clamp(stock_machine, 0, 100, "125x75x125_rot", 45)
    turned = placement.placed_clamp(stock_machine, 0, 130, "125x75x125_rot")  # its widest turn that fits
    assert turned["rotation"] == 90 and turned["y"] == pytest.approx(130 / 2 - (-62.5 + 62.5) / 2)


def test_layout_writes_the_cups_turn(stock_machine):
    import xml.etree.ElementTree as ET

    from easyhops.machine.jlx import layout_xml

    consoles, clamps = default_supports(stock_machine, 1200, 130)
    assert {c["rotation"] for c in clamps} == {90}
    root = ET.fromstring(layout_xml(stock_machine, "b.hop", "", (1200, 130, 120), consoles, clamps))
    assert {e.text for e in root.iter("Rot")} == {"90"}


def test_a_console_moved_under_the_beam_gets_the_fitting_clamp_and_off_it_none(stock_machine):
    clamps = [{"console": 0, "y": 50, "type": "114x140x125", "rotation": 0}]
    under = placement.clamps_after_move(stock_machine, clamps, 3, 900, 1200, 100)
    assert [(c["console"], c["type"]) for c in under] == [(0, "114x140x125"), (3, "125x75x125_rot")]
    assert placement.clamps_after_move(stock_machine, under, 0, 150, 1200, 100)[0]["type"] == "114x140x125"  # kept
    assert [c["console"] for c in placement.clamps_after_move(stock_machine, under, 3, 1500, 1200, 100)] == [0]
