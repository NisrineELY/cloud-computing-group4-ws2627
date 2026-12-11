from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import urlopen
from urllib.parse import urlencode, urlparse

UPSTREAM = "http://monitoring_backend_prometheus:9090"

FEDERATION_URL = UPSTREAM + "/federate?" + urlencode({
    "match[]": '{job="drone-backend"}'
})

class FederationHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        path = urlparse(self.path).path

        if path != "/federate":
            self.send_error(404)
            return

        try:
            with urlopen(FEDERATION_URL, timeout=15) as response:
                body = response.read()

                self.send_response(200)

                self.send_header(
                    "Content-Type",
                    response.headers.get(
                        "Content-Type",
                        "text/plain; version=0.0.4"
                    )
                )

                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        except Exception as error:
            print("Federation request failed:", str(error), flush=True)
            self.send_error(502, "Backend Prometheus unavailable")

    def log_message(self, format, *args):
        return

server = ThreadingHTTPServer(
    ("0.0.0.0", 9091),
    FederationHandler
)

print("Federation proxy listening on port 9091", flush=True)

server.serve_forever()
