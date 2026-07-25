import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


class AgentStatus:
    def __init__(self):
        self.state = "starting"
        self.site_name: str | None = None
        self.organisation_name: str | None = None
        self.last_success_at: str | None = None
        self.last_error: str | None = None

    def payload(self) -> dict:
        return {
            "state": self.state,
            "organisation_name": self.organisation_name,
            "site_name": self.site_name,
            "last_success_at": self.last_success_at,
            "last_error": self.last_error,
        }


def start_status_server(status: AgentStatus, port: int = 8099) -> Thread:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            payload = status.payload()
            if self.path.rstrip("/") == "/health":
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
            else:
                body = (
                    "<!doctype html><html><head><meta charset='utf-8'>"
                    "<meta name='viewport' content='width=device-width'>"
                    "<title>ParkPower Edge</title></head>"
                    "<body style='font:16px system-ui;padding:2rem;max-width:42rem'>"
                    "<h1>ParkPower Edge</h1>"
                    f"<p><b>Status:</b> {html.escape(payload['state'])}</p>"
                    f"<p><b>Organisation:</b> {html.escape(payload['organisation_name'] or 'Not paired')}</p>"
                    f"<p><b>Site:</b> {html.escape(payload['site_name'] or 'Not paired')}</p>"
                    f"<p><b>Last contact:</b> {html.escape(payload['last_success_at'] or 'Never')}</p>"
                    f"<p><b>Last error:</b> {html.escape(payload['last_error'] or 'None')}</p>"
                    "</body></html>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread
