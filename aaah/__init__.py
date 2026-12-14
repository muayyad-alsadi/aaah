"""aaah: Ansible as a Harness for AI coding agents."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

# The version lives in pyproject.toml. Never duplicate it here.
try:
    __version__ = version("aaah")
except PackageNotFoundError:  # running from a source tree without install
    __version__ = "0.0.0"
