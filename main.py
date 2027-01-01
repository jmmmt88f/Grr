"""RA7 CONTROL entry point for hosted deployments."""
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"RA7 CONTROL is running")

    def log_message(self, format, *args):
        return

def start_health_server():
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    threading.Thread(target=server.serve_forever, name="ra7-health", daemon=True).start()
    print(f"[Health] HTTP server listening on 0.0.0.0:{port}")

if __name__ == "__main__":
    start_health_server()
    import app
    app.main()
