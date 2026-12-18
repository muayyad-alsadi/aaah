set shell := ["bash", "-eu", "-o", "pipefail", "-c"]

# list the recipes
default:
    @just --list --unsorted

# type-check aaah and tests with ty
check:
    ty check --error-on-warning aaah/cli.py aaah/fast.py aaah/records.py aaah/match.py aaah/aider.py aaah/__init__.py tests

# lint Python source with ruff
lint:
    ruff check .

# list bundled roles and their variables
roles:
    python3 -m aaah.cli --roles

# run pure in-process fast unit tests (<1s)
test-fast:
    PYTHONPATH="${PWD}${PYTHONPATH:+:$PYTHONPATH}" python3 -m unittest tests/test_fast.py aaah/roles/ast_refactor/tests/test_rope_roles.py aaah/roles/ast_refactor/tests/test_go_roles.py aaah/roles/ast_refactor/tests/test_go_move.py aaah/roles/ast_refactor/tests/test_ts_refactor.py

# run Python unit tests and Ansible role integration tests in parallel
test:
    #!/usr/bin/env bash
    set -euo pipefail
    export PYTHONPATH="${PWD}${PYTHONPATH:+:$PYTHONPATH}"
    tmpdir=$(mktemp -d)
    trap 'rm -rf "$tmpdir"' EXIT
    labels=()
    pids=()
    logs=()
    launch() {
        local label="$1"
        local log
        log=$(mktemp "$tmpdir/job.XXXXXX")
        shift
        labels+=("$label")
        logs+=("$log")
        "$@" >"$log" 2>&1 &
        pids+=("$!")
    }
    for t in tests/test_*.py aaah/roles/*/tests/test_*.py; do
        [ -f "$t" ] || continue
        launch "$t" python3 "$t"
    done
    for t in aaah/roles/*/tests/test.yml; do
        [ -f "$t" ] || continue
        launch "$t" bash -c 'python3 -m aaah.cli --no-verify < "$1"' _ "$t"
    done
    rc=0
    for i in "${!pids[@]}"; do
        if wait "${pids[$i]}"; then
            echo "ok   ${labels[$i]}"
        else
            echo "FAIL ${labels[$i]}" >&2
            cat "${logs[$i]}" >&2
            rc=1
        fi
    done
    exit "$rc"

# build sdist and wheel and check metadata with twine
build:
    rm -rf dist build *.egg-info
    python3 -m build
    python3 -m twine check dist/*

# build and upload sdist and wheel to PyPI
publish: build
    python3 -m twine upload dist/*
