"""Test web server: static files plus /redirect?to=<url> (302), like a directory's /go/ links."""
import http.server
import sys
from urllib.parse import parse_qs, urlparse


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        p = urlparse(self.path)
        if p.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", parse_qs(p.query).get("to", ["/"])[0])
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
