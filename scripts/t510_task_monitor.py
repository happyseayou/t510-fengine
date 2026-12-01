#!/usr/bin/env python3
"""Serve registered task evidence on the lab LAN; never starts/stops tasks."""
import argparse
import json
import sys
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from python.t510_task_status import TaskStore, register


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, store, assets, **kwargs):
        self.store, self.assets = store, assets
        super().__init__(*args, **kwargs)

    def reply(self, status, payload, content_type="application/json; charset=utf-8"):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        path = urlsplit(self.path).path
        try:
            if path == "/api/tasks":
                return self.reply(200, self.store.snapshot_all())
            if path == "/health/ready":
                self.store.entries()
                return self.reply(200, {"ready": True, "read_only": True})
            parts = path.strip("/").split("/")
            if len(parts) == 5 and parts[:2] == ["api", "tasks"]:
                if parts[3] == "logs":
                    return self.reply(200, self.store.log(parts[2], parts[4]))
                if parts[3] == "evidence":
                    return self.reply(200, self.store.evidence(parts[2], parts[4]))
            static = {"/": ("index.html", "text/html; charset=utf-8"),
                      "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                      "/style.css": ("style.css", "text/css; charset=utf-8")}
            if path in static:
                filename, mime = static[path]
                return self.reply(200, (self.assets / filename).read_bytes(), mime)
            return self.reply(404, {"error": "未登记的任务、日志或页面"})
        except (KeyError, FileNotFoundError):
            self.reply(404, {"error": "未登记的任务或证据尚未生成"})
        except (ValueError, OSError, TypeError) as exc:
            self.reply(503, {"error": "状态文件暂不可读", "detail": str(exc)})

    def do_POST(self):
        self.reply(405, {"error": "只读面板，不接受任务控制操作"})

    do_PUT = do_DELETE = do_POST

    def log_message(self, format, *args):
        if str(args[1]) not in ("200", "304"):
            super().log_message(format, *args)


def server(root, host="0.0.0.0", port=8090):
    return ThreadingHTTPServer((host, port), partial(Handler, store=TaskStore(root), assets=ROOT / "web/task-monitor"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    sub = parser.add_subparsers(dest="action", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8090)
    add = sub.add_parser("register")
    add.add_argument("--directory", type=Path, required=True)
    add.add_argument("--title", required=True)
    add.add_argument("--kind", default="资格验证")
    add.add_argument("--scope", required=True)
    add.add_argument("--plan", type=Path, required=True, help="JSON list of {id,label,role} steps")
    args = parser.parse_args()
    if args.action == "register":
        value = register(args.root, args.directory, args.title, args.kind,
                         json.loads(args.plan.read_text()), args.scope)
        print(json.dumps(value, ensure_ascii=False))
    else:
        httpd = server(args.root, args.host, args.port)
        print(f"Read-only task monitor listening on {args.host}:{args.port}", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
