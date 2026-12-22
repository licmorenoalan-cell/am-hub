"""Local fake provider: accepts one POST, then drops the HTTP response."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
from threading import Event, Lock


class Handler(BaseHTTPRequestHandler):
    count = 0
    lock = Lock()
    release = Event()

    def log_message(self, *_):
        pass

    def do_POST(self):
        if self.path != "/draft":
            self.send_error(405)
            return
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size < 1024:
            self.send_error(400)
            return
        data = json.loads(self.rfile.read(size))
        if data.get("mode") != "draft" or data.get("toAddress") != "operator@example.com":
            self.send_error(403)
            return
        with self.lock:
            Handler.count += 1
        # The harness releases only after the competing worker exits.
        if not Handler.release.wait(timeout=30):
            self.send_error(504)
            return
        self.connection.shutdown(socket.SHUT_RDWR)
        self.connection.close()

    def do_GET(self):
        if self.path == "/release":
            Handler.release.set()
            self.send_response(200)
            self.end_headers()
            return
        if self.path != "/status":
            self.send_error(404)
            return
        self.send_response(200)
        self.end_headers()
        with self.lock:
            self.wfile.write(json.dumps({"accepted_posts": self.count}).encode())


ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
