"""Load Ansible's own action plugins by file path.

Ansible loads our ``copy.py`` and ``normal.py`` under the module names
``ansible.plugins.action.copy`` and ``.normal``. A normal import of those
names would find our own file. Load the stock files by path instead.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import ansible.plugins.action as _action_pkg

# In a loop, Ansible gives the full name from the second item on.
LOCAL_CONNECTIONS = ("local", "ansible.builtin.local")


def load_builtin_action(name: str) -> ModuleType:
    """Return Ansible's stock action plugin module ``name`` (for example ``copy``)."""
    alias = f"_aaah_builtin_action_{name}"
    mod = sys.modules.get(alias)
    if mod is not None:
        return mod
    path = Path(_action_pkg.__file__ or "").resolve().parent / f"{name}.py"
    spec = importlib.util.spec_from_file_location(alias, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load builtin action plugin {name}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return mod
