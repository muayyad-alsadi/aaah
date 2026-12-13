set shell := ["bash", "-eu", "-o", "pipefail", "-c"]

# list the recipes
default:
    @just --list --unsorted

# type-check aaah and tests with ty
check:
    ty check --error-on-warning aaah/cli.py aaah/fast.py aaah/__init__.py tests

# lint Python source with ruff
lint:
    ruff check .

# list bundled roles and their variables
roles:
    python3 -m aaah.cli --roles

# run Python unit tests and Ansible role integration tests
test:
    #!/usr/bin/env bash
    set -euo pipefail
    for t in tests/test_*.py aaah/roles/*/tests/test_*.py; do
        [ -f "$t" ] || continue
        echo "run  $t"
        python3 "$t"
    done
    for t in aaah/roles/*/tests/test.yml; do
        out=$(python3 -m aaah.cli --no-verify < "$t" 2>&1) || { printf '%s\n' "$out"; echo "FAIL $t" >&2; exit 1; }
        echo "ok   $t"
    done

# build sdist and wheel and check metadata with twine
build:
    rm -rf dist build *.egg-info
    python3 -m build
    python3 -m twine check dist/*

# build and upload sdist and wheel to PyPI
publish: build
    python3 -m twine upload dist/*
