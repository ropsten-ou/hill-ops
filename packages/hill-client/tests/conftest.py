import pytest


@pytest.fixture(autouse=True)
def not_behind_a_relay(monkeypatch):
    """Run inside hill-ops (a session in palace's Claude pane, say), the shell
    has HILL_RELAYED for its pane, which tells Hover to leave the asking to
    the relay; a test that wants that sets its own."""
    monkeypatch.delenv("HILL_RELAYED", raising=False)
