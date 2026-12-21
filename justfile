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

# install the latest ty and ruff from GitHub into ~/.local/bin, if not there yet
update-tools:
    #!/usr/bin/env bash
    set -euo pipefail
    case "$(uname -s)" in
        Linux) os=unknown-linux-gnu ;;
        Darwin) os=apple-darwin ;;
        *) echo "update-tools: $(uname -s) is not supported. Install ty and ruff by hand" >&2; exit 1 ;;
    esac
    arch=$(uname -m)
    [ "$arch" = arm64 ] && arch=aarch64
    sum=sha256sum
    command -v sha256sum >/dev/null || sum="shasum -a 256"
    bin="$HOME/.local/bin"
    mkdir -p "$bin"
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    for tool in ty ruff; do
        tag=$(curl -fsSL "https://api.github.com/repos/astral-sh/$tool/releases/latest" |
            python3 -c 'import json, sys; print(json.load(sys.stdin)["tag_name"])')
        have=$({ "$bin/$tool" --version 2>/dev/null || true; } | awk '{print $2}')
        if [ "$have" = "$tag" ]; then
            echo "$tool $have is the latest"
            continue
        fi
        name="$tool-$arch-$os"
        url="https://github.com/astral-sh/$tool/releases/download/$tag/$name.tar.gz"
        curl -fsSL -o "$tmp/$name.tar.gz" "$url"
        curl -fsSL -o "$tmp/$name.tar.gz.sha256" "$url.sha256"
        (cd "$tmp" && $sum -c "$name.tar.gz.sha256" >/dev/null)
        tar -xzf "$tmp/$name.tar.gz" -C "$tmp" "$name/$tool"
        install -m 755 "$tmp/$name/$tool" "$bin/$tool"
        echo "$tool ${have:-none} -> $tag"
    done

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
