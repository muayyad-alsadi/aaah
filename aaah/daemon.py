"""Pre-forked warm Ansible worker daemon for sub-200ms local runs."""

from __future__ import annotations

import atexit
import base64
import fcntl
import hashlib
import io
import json
import os
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path
from typing import Any

from aaah import get_version

warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=PendingDeprecationWarning)
warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings(
    "ignore",
    category=UserWarning,
    module=r"^(ansible|cryptography|rope|pkg_resources|urllib3|paramiko)\b",
)

HERE = Path(__file__).resolve().parent
DEFAULT_IDLE_SECONDS = 300.0
MAX_FRAME_BYTES = 16 * 1024 * 1024


def _runtime_dir() -> Path:
    xdg = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    base = Path(xdg) if xdg else Path(tempfile.gettempdir()) / f"aaah-run-{os.getuid()}"
    rdir = base / "aaah"
    rdir.mkdir(parents=True, exist_ok=True)
    with _ignore_oserror():
        rdir.chmod(0o700)
    return rdir


class _ignore_oserror:
    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type: object, _val: object, _tb: object) -> bool:
        return isinstance(exc_type, type) and issubclass(exc_type, OSError)


def socket_path() -> Path:
    """Return per-(python, package_root) Unix domain socket path."""
    key = hashlib.sha256(f"{sys.executable}:{HERE}".encode()).hexdigest()[:12]
    return _runtime_dir() / f"worker-{key}.sock"


def _watch_paths() -> list[Path]:
    """Return package and template directories whose changes invalidate the daemon."""
    paths = [
        HERE,
        HERE / "action_plugins",
        HERE / "ansible_callback_plugins",
    ]
    for tpl_root in (HERE / "templates", HERE.parent / "docs" / "templates"):
        if tpl_root.is_dir():
            paths.append(tpl_root)
            paths.extend(p for p in tpl_root.iterdir() if p.is_dir())
    return paths


def _open_inotify_watcher() -> int | None:
    """Load Linux-only inotify helper when on Linux; return None elsewhere."""
    if sys.platform != "linux":
        return None
    from aaah._inotify_linux import open_watcher

    return open_watcher(_watch_paths())


def _version_stamp() -> int:
    """Return newest mtime_ns across aaah Python modules and templates (~0.2ms)."""
    newest = 0
    for pattern in ("*.py", "action_plugins/*.py", "ansible_callback_plugins/*.py"):
        for p in HERE.glob(pattern):
            with _ignore_oserror():
                st = p.stat()
                if st.st_mtime_ns > newest:
                    newest = st.st_mtime_ns
    for tpl_root in (HERE / "templates", HERE.parent / "docs" / "templates"):
        if tpl_root.is_dir():
            for p in tpl_root.rglob("*.md"):
                with _ignore_oserror():
                    st = p.stat()
                    if st.st_mtime_ns > newest:
                        newest = st.st_mtime_ns
    return newest


def stop_stale_daemon() -> bool:
    """Kill a running aaah.daemon if its code or version is older than ours."""
    sock_file = socket_path()
    if not sock_file.exists():
        return False
    stamp = _version_stamp()
    ver = get_version()
    resp: dict[str, Any] | None = None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(0.5)
            client.connect(str(sock_file))
            _send_msg(
                client,
                {"cmd": "check", "stamp": stamp, "version": ver},
            )
            resp = _recv_msg(client)
    except (OSError, json.JSONDecodeError, ValueError):
        sock_file.unlink(missing_ok=True)
        return False
    if (
        resp
        and resp.get("ok") is True
        and resp.get("stamp") == stamp
        and resp.get("version") == ver
    ):
        return False
    if not (resp and resp.get("stale")):
        with _ignore_oserror(), socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(0.3)
            client.connect(str(sock_file))
            _send_msg(client, {"stamp": -1})
            _recv_msg(client)
    lock_file = sock_file.with_suffix(".lock")
    with _ignore_oserror():
        pid_text = lock_file.read_text(encoding="utf-8").strip()
        if pid_text.isdigit():
            os.kill(int(pid_text), signal.SIGTERM)
    return True


def _send_msg(sock: socket.socket, obj: dict[str, Any]) -> None:
    raw = json.dumps(obj).encode("utf-8")
    sock.sendall(struct.pack(">I", len(raw)) + raw)


def _recv_exact(sock: socket.socket, count: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < count:
        chunk = sock.recv(count - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def _recv_msg(sock: socket.socket) -> dict[str, Any] | None:
    hdr = _recv_exact(sock, 4)
    if hdr is None:
        return None
    (size,) = struct.unpack(">I", hdr)
    if size <= 0 or size > MAX_FRAME_BYTES:
        return None
    body = _recv_exact(sock, size)
    if body is None:
        return None
    obj = json.loads(body.decode("utf-8"))
    return obj if isinstance(obj, dict) else None


def try_run_via_daemon(argv: list[str], stdin_bytes: bytes | None) -> int | None:
    """Send one aaah invocation to the warm daemon; return rc or None on miss."""
    sock_file = socket_path()
    if not sock_file.exists():
        return None
    req = {
        "argv": argv,
        "cwd": str(Path.cwd()),
        "env": dict(os.environ),
        "stdin_b64": (
            base64.b64encode(stdin_bytes).decode("ascii")
            if stdin_bytes is not None
            else None
        ),
        "stamp": _version_stamp(),
    }
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(0.3)
            client.connect(str(sock_file))
            client.settimeout(None)
            _send_msg(client, req)
            resp = _recv_msg(client)
    except (OSError, json.JSONDecodeError, ValueError):
        return None
    if not resp or resp.get("stale"):
        return None
    out_b64 = resp.get("stdout_b64", "")
    err_b64 = resp.get("stderr_b64", "")
    if isinstance(out_b64, str) and out_b64:
        sys.stdout.buffer.write(base64.b64decode(out_b64))
        sys.stdout.buffer.flush()
    if isinstance(err_b64, str) and err_b64:
        sys.stderr.buffer.write(base64.b64decode(err_b64))
        sys.stderr.buffer.flush()
    rc = resp.get("rc")
    return int(rc) if isinstance(rc, int) else 1


def spawn_daemon() -> None:
    """Start a detached daemon process if one is not already starting."""
    if os.environ.get("AAAH_NO_DAEMON") == "1":
        return
    env = os.environ.copy()
    root = str(HERE.parent)
    existing = env.get("PYTHONPATH", "")
    if root not in existing.split(os.pathsep):
        env["PYTHONPATH"] = f"{root}{os.pathsep}{existing}" if existing else root
    with _ignore_oserror():
        subprocess.Popen(
            [sys.executable, "-m", "aaah.daemon"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
            env=env,
        )


def _preload() -> Any:
    """Import Ansible, local action/module code, and aaah helpers once in parent."""
    import importlib

    from aaah import cli as cli_mod

    cli_mod.bootstrap()
    for mod_name in (
        "ansible.modules.blockinfile",
        "ansible.modules.file",
        "ansible.modules.lineinfile",
        "ansible.modules.replace",
        "ansible.modules.slurp",
        "ansible.modules.stat",
        "ansible.modules.tempfile",
        "aaah.action_plugins._builtin",
        "ansible.plugins.connection.local",
        "ansible.plugins.shell.sh",
        "ansible.plugins.strategy.linear",
        "aaah.aaah_workarounds",
        "aaah.fast",
        "aaah.aider",
    ):
        importlib.import_module(mod_name)
    return cli_mod


def _new_ansible_tmp() -> None:
    """Give this request its own Ansible temp folder: each child deletes its folder at exit."""
    from ansible import constants

    parent = Path(constants.DEFAULT_LOCAL_TMP).parent
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    constants.DEFAULT_LOCAL_TMP = tempfile.mkdtemp(prefix="ansible-local-", dir=parent)
    atexit.register(shutil.rmtree, constants.DEFAULT_LOCAL_TMP, ignore_errors=True)


def _handle_request(conn: socket.socket, req: dict[str, Any], cli_mod: Any) -> None:
    """Execute one request inside a forked worker child and reply with output."""
    os.environ.clear()
    raw_env = req.get("env")
    if isinstance(raw_env, dict):
        os.environ.update({str(k): str(v) for k, v in raw_env.items()})
    os.chdir(str(req.get("cwd") or Path.cwd()))
    _new_ansible_tmp()

    stdin_b64 = req.get("stdin_b64")
    stdin_bytes: bytes | None = (
        base64.b64decode(stdin_b64) if isinstance(stdin_b64, str) else None
    )
    rc = 0
    with (
        tempfile.TemporaryFile() as in_f,
        tempfile.TemporaryFile() as out_f,
        tempfile.TemporaryFile() as err_f,
    ):
        if stdin_bytes is not None:
            in_f.write(stdin_bytes)
            in_f.seek(0)
            os.dup2(in_f.fileno(), 0)
        else:
            with Path(os.devnull).open("rb") as devnull:
                os.dup2(devnull.fileno(), 0)
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(out_f.fileno(), 1)
        os.dup2(err_f.fileno(), 2)
        sys.stdout = io.TextIOWrapper(
            io.FileIO(1, "wb", closefd=False), encoding="utf-8", line_buffering=False
        )
        sys.stderr = io.TextIOWrapper(
            io.FileIO(2, "wb", closefd=False), encoding="utf-8", line_buffering=False
        )
        try:
            argv = [str(a) for a in req.get("argv", [])]
            cli_mod.main(argv, stdin_bytes=stdin_bytes)
        except SystemExit as exc:
            if exc.code is None:
                rc = 0
            elif isinstance(exc.code, int):
                rc = exc.code
            else:
                sys.stderr.write(f"{exc.code}\n")
                rc = 1
        finally:
            atexit._run_exitfuncs()
            for stream in (sys.stdout, sys.stderr):
                with _ignore_oserror():
                    stream.flush()
        out_f.seek(0)
        err_f.seek(0)
        _send_msg(
            conn,
            {
                "rc": rc,
                "stdout_b64": base64.b64encode(out_f.read()).decode("ascii"),
                "stderr_b64": base64.b64encode(err_f.read()).decode("ascii"),
            },
        )


def _reap_children() -> None:
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if pid == 0:
            break


def serve() -> int:
    """Run the warm pre-forking worker loop until idle timeout or code change."""
    sock_file = socket_path()
    lock_file = sock_file.with_suffix(".lock")
    with lock_file.open("w", encoding="utf-8") as lock_handle:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0

        lock_handle.seek(0)
        lock_handle.truncate()
        lock_handle.write(f"{os.getpid()}\n")
        lock_handle.flush()

        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
        cli_mod = _preload()
        stamp = _version_stamp()
        ver = get_version()
        watch_fd = _open_inotify_watcher()

        sock_file.unlink(missing_ok=True)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(sock_file))
        sock_file.chmod(0o600)
        server.listen(32)

        idle = float(os.environ.get("AAAH_DAEMON_IDLE", str(DEFAULT_IDLE_SECONDS)))
        try:
            while True:
                _reap_children()
                read_fds: list[Any] = [server]
                if watch_fd is not None:
                    read_fds.append(watch_fd)
                ready, _, _ = select.select(read_fds, [], [], idle)
                if not ready or (watch_fd is not None and watch_fd in ready):
                    break
                conn, _ = server.accept()
                try:
                    req = _recv_msg(conn)
                except (OSError, json.JSONDecodeError, ValueError):
                    conn.close()
                    continue
                if not req:
                    conn.close()
                    continue
                req_stamp = int(req.get("stamp") or 0)
                req_ver = req.get("version")
                stale = (
                    req_stamp != stamp
                    or _version_stamp() != stamp
                    or (isinstance(req_ver, str) and req_ver != ver)
                )
                if stale:
                    with _ignore_oserror():
                        _send_msg(conn, {"stale": True})
                    conn.close()
                    break
                if req.get("cmd") == "check":
                    with _ignore_oserror():
                        _send_msg(conn, {"ok": True, "stamp": stamp, "version": ver})
                    conn.close()
                    continue
                pid = os.fork()
                if pid == 0:
                    server.close()
                    if watch_fd is not None:
                        os.close(watch_fd)
                    try:
                        _handle_request(conn, req, cli_mod)
                    finally:
                        with _ignore_oserror():
                            conn.close()
                        os._exit(0)
                conn.close()
        finally:
            _reap_children()
            if watch_fd is not None:
                os.close(watch_fd)
            server.close()
            sock_file.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(serve())
