"""Private per-window HTTP bridge. The desktop parent's lifetime bounds this server."""
import argparse
import ctypes
import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path


def _process_alive(pid: int) -> bool:
    if not pid:
        return False
    if sys.platform == 'win32':
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _watch_parent(pid: int, stop: threading.Event):
    """Wait until the desktop host process exits, then stop the bridge.

    Note: never read stdin here. On Windows a thread blocked in a stdin read
    keeps multiprocessing spawn workers (scan / keyword pools) from starting,
    which freezes report generation in the desktop app.
    """
    if sys.platform == 'win32' and pid:
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if handle:
            try:
                k32.WaitForSingleObject(handle, 0xFFFFFFFF)
            finally:
                k32.CloseHandle(handle)
            stop.set()
            return
    while not stop.is_set():
        if not _process_alive(pid):
            stop.set()
            return
        stop.wait(1.0)


def _warm_pools():
    """Warm self-id cache and the scan / keyword process pools so the first report is not delayed."""
    try:
        time.sleep(3)
        from core.config import config
        from analyzers.duo_report_generator import warmup_self_sender_ids
        warmup_self_sender_ids(config.get('database.path', 'chat_analyzer.db'))
        from utils.message_scan import warmup_scan_pool
        warmup_scan_pool()
        from analyzers.keyword_utils import warmup_keyword_pool
        warmup_keyword_pool()
    except Exception:
        pass


def make_bridge(app):
    from flask import request, abort
    from werkzeug.serving import make_server
    from core.config import config

    token = secrets.token_urlsafe(32)

    @app.before_request
    def authorize():
        if not secrets.compare_digest(request.headers.get('X-Chat-Session', '').encode(), token.encode()):
            abort(403)

        if request.path not in {"/favicon.ico", "/cdn.js"} and not request.path.startswith(("/static/", "/api/", "/report-view/")):
            abort(404)

    @app.get("/api/desktop/paths")
    def paths():
        return {k: v for k, v in config.get('paths').items() if k != 'qce_token'}

    server = make_server("127.0.0.1", 0, app, threaded=True)
    return server, {"url": f"http://127.0.0.1:{server.server_port}/", "token": token}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path)
    parser.add_argument("--parent-pid", type=int, default=0,
                        help="desktop host process id; exit when it exits")
    args = parser.parse_args()
    output, sys.stdout = sys.stdout, sys.stderr
    from cli import initialize
    server, info = make_bridge(initialize(args.db))
    stop = threading.Event()
    threading.Thread(target=_watch_parent, args=(args.parent_pid or os.getppid(), stop),
                     name="parent-watch", daemon=True).start()
    with server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        print(json.dumps(info), file=output, flush=True)
        threading.Thread(target=_warm_pools, name="pool-warm", daemon=True).start()
        stop.wait()
        server.shutdown()
        worker.join()


if __name__ == "__main__":
    main()
