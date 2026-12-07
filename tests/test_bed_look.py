"""work/059: a red run, the bed on older palace or hill-ops code (BED_HILL or
BED_HILL_OPS naming another folder than this checkout's own), saves its look as
`<name>-before.ans`, beside the green run's `<name>.ans`; any other run as
`<name>.ans`. Without tmux: a Bed not built (no fixture ~/projects), its panes
and tmux stood in for."""

import pytest

import bed as bedmod
from bed import Bed

KNOBS = ("BED_HILL", "BED_HILL_OPS", "BED_LOOKS")


def bare(tmp_path):
    """A Bed with one pane of one line, nothing started."""
    found = Bed.__new__(Bed)
    found.root, found.home = tmp_path, tmp_path / "h"
    found.env = {"HILL_RUNTIME_DIR": str(tmp_path / "run")}
    found.panes = lambda count=None: {"%1": (0, 0, 10, 1, 1)}
    found.tmux = lambda *args: "\x1b[31mred\x1b[0m"
    return found


@pytest.fixture
def looks(tmp_path, monkeypatch):
    for knob in KNOBS:
        monkeypatch.delenv(knob, raising=False)
    folder = tmp_path / "looks"
    folder.mkdir()
    monkeypatch.setenv("BED_LOOKS", str(folder))
    return folder


def test_a_run_on_this_checkouts_code_saves_the_plain_name(tmp_path, looks):
    assert bare(tmp_path).look("look-x") == looks / "look-x.ans"
    assert [p.name for p in looks.iterdir()] == ["look-x.ans"]


@pytest.mark.parametrize("knob", ["BED_HILL", "BED_HILL_OPS"])
def test_a_run_on_other_code_saves_the_before_name(tmp_path, looks, monkeypatch, knob):
    older = tmp_path / "older" / "src"
    older.mkdir(parents=True)
    monkeypatch.setenv(knob, str(older))
    assert bare(tmp_path).look("look-x") == looks / "look-x-before.ans"
    assert [p.name for p in looks.iterdir()] == ["look-x-before.ans"]
    assert "red" in (looks / "look-x-before.ans").read_text()


def test_the_before_run_leaves_the_after_capture_alone(tmp_path, looks, monkeypatch):
    (looks / "look-x.ans").write_text("after\n")
    monkeypatch.setenv("BED_HILL", str(tmp_path))
    bare(tmp_path).look("look-x")
    assert (looks / "look-x.ans").read_text() == "after\n"


@pytest.mark.parametrize("knob,own", [("BED_HILL", bedmod.HILL / "src"), ("BED_HILL_OPS", bedmod.HILL_OPS / "src")])
def test_a_knob_naming_the_checkouts_own_src_is_no_before_run(tmp_path, looks, monkeypatch, knob, own):
    """Written another way too: a trailing slash, or through a symlink."""
    link = tmp_path / "link"
    link.symlink_to(own)
    for written in (str(own), f"{own}/", str(link)):
        monkeypatch.setenv(knob, written)
        assert bare(tmp_path).look("look-x") == looks / "look-x.ans", written


def test_an_empty_knob_is_no_before_run(tmp_path, looks, monkeypatch):
    monkeypatch.setenv("BED_HILL", "")
    assert bare(tmp_path).look("look-x") == looks / "look-x.ans"
