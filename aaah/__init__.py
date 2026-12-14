"""aaah: Ansible as a Harness for AI coding agents."""

from __future__ import annotations


# The version lives in pyproject.toml. Never duplicate it here.
def get_version() -> str:
    """Return the package version lazily without eager importlib.metadata cost."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("aaah")
    except PackageNotFoundError:  # running from a source tree without install
        return "0.0.0"


def __getattr__(name: str) -> str:
    if name == "__version__":
        val = get_version()
        globals()["__version__"] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
