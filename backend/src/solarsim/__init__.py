"""Compatibility alias: the simulator package was renamed to `gridbench`.

`import solarsim.x.y` resolves to the very same module object as `gridbench.x.y` (no second
copy, so classes and singletons stay identical). Kept for the main project's QA/bench code
that still imports `solarsim`; new code should import `gridbench`.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys

_OLD, _NEW = "solarsim", "gridbench"


class _AliasFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        if name.startswith(_OLD + "."):
            return importlib.util.spec_from_loader(name, self)
        return None

    def create_module(self, spec):
        return importlib.import_module(_NEW + spec.name[len(_OLD):])

    def exec_module(self, module):
        pass


if not any(isinstance(f, _AliasFinder) for f in sys.meta_path):
    sys.meta_path.insert(0, _AliasFinder())

sys.modules[__name__] = importlib.import_module(_NEW)
