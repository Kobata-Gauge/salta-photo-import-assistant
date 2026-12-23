"""Local browser interface for the Salta photo import assistant."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import webbrowser
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
local_app = HERE.parent / "app"
STAGE = HERE.parent / "tmp" / "photo-import-0.0.6"
app = local_app if local_app.is_dir() else STAGE / "app"
if not app.is_dir():
    app = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "SaltaPhotoImport" / "app"
sys.path.insert(0, str(app))

from gauge_viewer_bridge import GaugeAnalyzer
from photo_import_ui import Photo, WEIGHTS

TOKEN = secrets.token_urlsafe()
STATIC = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/app.js": ("app.js", "text/javascript")}
LICENSES = {"/license/notice": "NOTICE-photo-import.txt", "/license/agpl": "LICENSE-photo-import.txt",
            "/license/mit": "analog-gauge-reader/LICENSE", "/license/ocr": "ocr-models/LICENSE"}
analyzer = None


def analyze(content):
    global analyzer
    with tempfile.TemporaryDirectory(prefix="salta_preview_") as folder:
        path = Path(folder) / "photo"
        path.write_bytes(content)
        if analyzer is None:
            analyzer = GaugeAnalyzer(WEIGHTS, quick=True)
        photo = Photo(path)
        result = analyzer.analyze(path)
        photo.apply_result(result)
        if photo.error:
            raise ValueError(photo.error)
        return {"values": photo.values, "geometry": photo.geometry,
                "box": result["box"], "image_size": result["image_size"]}


def archive(content):
    records = json.loads(content)
    if not isinstance(records, list) or not records:
        raise ValueError("保存する写真がありません。")
    buffer = BytesIO()
    used = set()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as output:
        for record in records:
            source = record["source_image"]
            stem = Path(source.replace("\\", "/")).stem.strip(". ") or "photo"
            name = f"{stem}.json"
            counter = 2
            while name.casefold() in used:
                name = f"{stem}-{counter}.json"
                counter += 1
            used.add(name.casefold())
            output.writestr(name, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    return buffer.getvalue()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, content, kind):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.path in LICENSES:
            self.reply(200, (app / LICENSES[self.path]).read_bytes(), "text/plain; charset=utf-8")
            return
        if self.path not in STATIC:
            self.send_error(404)
            return
        name, kind = STATIC[self.path]
        content = (HERE / name).read_bytes()
        if name == "index.html":
            content = content.replace(b"__SALTA_TOKEN__", TOKEN.encode())
        self.reply(200, content, kind + "; charset=utf-8")

    def do_POST(self):
        if self.path not in {"/analyze", "/archive"} or self.headers.get("X-Salta-Token") != TOKEN:
            self.send_error(403)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 30 * 1024 * 1024:
                raise ValueError("30 MB以下の写真を選んでください。")
            if self.path == "/archive":
                if size > 2 * 1024 * 1024:
                    raise ValueError("保存するデータが大きすぎます。")
                self.reply(200, archive(self.rfile.read(size)), "application/zip")
                return
            result = worker.submit(analyze, self.rfile.read(size)).result()
            status = 200
        except (OSError, ValueError) as exc:
            result = {"error": str(exc)}
            status = 422
        except Exception:
            import traceback
            traceback.print_exc()
            result = {"error": "解析できませんでした。写真または解析環境を確認してください。"}
            status = 500
        self.reply(status, json.dumps(result, ensure_ascii=False).encode(), "application/json; charset=utf-8")


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=1) as worker, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(url, flush=True)
        print("Salta 写真取込アシスタントを終了するには、このウィンドウを閉じてください。", flush=True)
        if "--no-browser" not in sys.argv:
            webbrowser.open(url)
        server.serve_forever()
