"""Private per-window HTTP bridge. The WPF parent owns stdin for its lifetime."""
import argparse
import json
import secrets
import sys
import threading
from pathlib import Path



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
    args = parser.parse_args()
    output, sys.stdout = sys.stdout, sys.stderr
    from cli import initialize
    server, info = make_bridge(initialize(args.db))
    with server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        print(json.dumps(info), file=output, flush=True)
        sys.stdin.readline()
        server.shutdown()
        worker.join()


if __name__ == "__main__":
    main()
