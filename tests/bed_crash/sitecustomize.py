"""A crash on demand in the bed's strip (work/054), from outside hill-ops's
code: on PYTHONPATH, this wraps the import of hill_ops.panel so that a
Panel, once mounted, raises a TypeError from a Textual timer when the file
$BED_CRASH_FILE appears, as a click handler's bug does (hill 142). The
file is removed first, so the Panel that comes back runs on."""

import importlib.abc
import importlib.machinery
import os
import sys
from pathlib import Path

TRIGGER = os.environ.get("BED_CRASH_FILE")


def _patch(module):
    panel = module.Panel
    mounted = panel.on_mount

    async def on_mount(self):
        await mounted(self)

        def poll():
            trigger = Path(TRIGGER)
            if trigger.exists():
                trigger.unlink()
                raise TypeError("the bed's crash on demand (work/054)")

        self.set_interval(0.1, poll)

    panel.on_mount = on_mount


class _Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name != "hill_ops.panel":
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is None or spec.loader is None:
            return spec
        execute = spec.loader.exec_module

        def exec_module(module):
            execute(module)
            _patch(module)

        spec.loader.exec_module = exec_module
        return spec


if TRIGGER:
    sys.meta_path.insert(0, _Finder())
