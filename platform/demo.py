"""Serve the static mock-data interface without starting the real backend."""

from __future__ import annotations

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import webbrowser


ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
DEMO_PAGE = FRONTEND / "demo.html"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5174)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--check", action="store_true", help="只检查 Demo 文件，不启动服务")
    args = parser.parse_args(argv)
    if not FRONTEND.is_dir() or not DEMO_PAGE.is_file():
        print("Demo 文件不完整，需要 frontend/demo.html。")
        return 2
    if args.check:
        print(f"Demo 文件检查通过：{DEMO_PAGE}")
        return 0
    if not 1 <= args.port <= 65535:
        print("端口必须在 1 到 65535 之间")
        return 1
    handler = partial(SimpleHTTPRequestHandler, directory=str(FRONTEND))
    try:
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
            url = f"http://127.0.0.1:{args.port}/demo.html"
            print(f"Demo 地址：{url}", flush=True)
            print("这是模拟数据页面，不会启动后端或访问外部服务。按 Ctrl+C 关闭。", flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except OSError as error:
        print(f"Demo 启动失败：{error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
