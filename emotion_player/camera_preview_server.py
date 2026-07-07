#!/usr/bin/env python3
from __future__ import annotations

import argparse
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2


def parse_args():
    parser = argparse.ArgumentParser(description="Temporary RDK camera preview server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--fps", type=float, default=8.0)
    parser.add_argument("--duration", type=float, default=900.0)
    return parser.parse_args()


class PreviewServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, address, handler, args):
        super().__init__(address, handler)
        self.args = args
        self.deadline = time.time() + args.duration if args.duration > 0 else None
        self.capture = cv2.VideoCapture(args.camera)
        self.capture.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
        self.capture.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
        if not self.capture.isOpened():
            raise RuntimeError(f"cannot open camera: {args.camera}")

    def expired(self) -> bool:
        return self.deadline is not None and time.time() >= self.deadline

    def close(self):
        self.capture.release()
        self.server_close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, _format, *args):
        return

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = (
                b"<!doctype html><html><head><meta charset='utf-8'>"
                b"<meta name='viewport' content='width=device-width,initial-scale=1'>"
                b"<title>RDK Camera Preview</title>"
                b"<style>body{margin:0;background:#111;color:#eee;font-family:sans-serif;}"
                b"main{min-height:100vh;display:grid;place-items:center;}"
                b"img{max-width:100vw;max-height:100vh;object-fit:contain;}</style>"
                b"</head><body><main><img src='/stream.mjpg'></main></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path != "/stream.mjpg":
            self.send_error(404)
            return

        self.send_response(200)
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()

        delay = 1.0 / max(1.0, self.server.args.fps)
        try:
            while not self.server.expired():
                ok, frame = self.server.capture.read()
                if not ok:
                    time.sleep(0.05)
                    continue
                ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
                if not ok:
                    continue
                jpeg = buf.tobytes()
                self.wfile.write(b"--frame\r\n")
                self.wfile.write(b"Content-Type: image/jpeg\r\n")
                self.wfile.write(f"Content-Length: {len(jpeg)}\r\n\r\n".encode("ascii"))
                self.wfile.write(jpeg)
                self.wfile.write(b"\r\n")
                time.sleep(delay)
        except (BrokenPipeError, ConnectionResetError):
            return


def main():
    args = parse_args()
    server = PreviewServer((args.host, args.port), Handler, args)
    server.timeout = 1.0
    try:
        print(f"camera preview ready: http://{args.host}:{args.port}/", flush=True)
        while not server.expired():
            server.handle_request()
    finally:
        server.close()


if __name__ == "__main__":
    main()
