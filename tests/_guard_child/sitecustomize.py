"""Passes the real-data-folder guard into a child Python process (DATA-DIR fix round, 22 Nov 2026).

`tests/_real_data_dir_guard.py` puts THIS folder on the ``PYTHONPATH`` of the test's environment and sets
``TBOT_GUARD_CHILD_ROOTS`` (the protected folders), ``TBOT_GUARD_CHILD_LOG`` (where a refusal is recorded) and
``TBOT_GUARD_CHILD_MODULE`` (the path of ``tests/_real_data_dir_guard_core.py``). A child Python that inherits that
environment imports this file at start, loads the core by path (it needs nothing but the standard library) and installs
the same interposers. A child started with its own environment, with ``-I``, ``-S`` or ``-E``, or one that is not Python,
does not load it: the guard does not see those. It must never break a child: every step is wrapped, and the
``sitecustomize`` that this file hides (a virtual environment's, or the system's) is imported after it.
"""
import contextlib
import importlib.util
import os
import sys


def _install_guard() -> None:
    module_path = os.environ.get("TBOT_GUARD_CHILD_MODULE")
    if not module_path or not os.environ.get("TBOT_GUARD_CHILD_ROOTS"):
        return
    spec = importlib.util.spec_from_file_location("_tbot_real_data_dir_guard_core", module_path)
    if spec is None or spec.loader is None:
        return
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.install_in_child()


def _chain_to_the_next_sitecustomize() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    for entry in sys.path:
        try:
            if os.path.abspath(entry or ".") == here:
                continue
            candidate = os.path.join(entry or ".", "sitecustomize.py")
            if not os.path.exists(candidate):
                continue
            spec = importlib.util.spec_from_file_location("_chained_sitecustomize", candidate)
            if spec is not None and spec.loader is not None:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            return
        except Exception:
            return


with contextlib.suppress(Exception):
    _install_guard()
with contextlib.suppress(Exception):
    _chain_to_the_next_sitecustomize()
