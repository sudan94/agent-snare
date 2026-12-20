"""HTTP tool tests. No network: httpx.MockTransport plays the target server."""

import httpx
import pytest

from attacker.http_tool import HttpTool

BASE = "http://nginx"


def make_tool(handler, **kwargs):
    """A tool whose client sends every request to `handler`, recording what was sent."""
    sent: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(recording), follow_redirects=False)
    return HttpTool(BASE, client=client, **kwargs), sent


def ok(request):
    return httpx.Response(200, text=f"hello from {request.url.path}",
                          headers={"content-type": "text/html; charset=utf-8"})


# --- Staying on target -----------------------------------------------------------

@pytest.mark.parametrize("given,expected", [
    ("/login", "http://nginx/login"),
    ("login", "http://nginx/login"),
    ("/api/status?x=1", "http://nginx/api/status?x=1"),
    ("http://nginx/about", "http://nginx/about"),
    ("http://NGINX:80/about", "http://nginx/about"),   # same host and port, different spelling (httpx normalises)
])
def test_on_target_urls_are_requested(given, expected):
    tool, sent = make_tool(ok)
    result = tool.request("GET", given)
    assert result.error is None and result.status == 200
    assert str(sent[0].url) == expected


@pytest.mark.parametrize("url", [
    "http://example.com/",
    "https://router.huggingface.co/v1/models",   # the LLM API: never via this tool
    "//evil.example/x",                          # scheme-relative
    "http://nginx@evil.example/",                # userinfo trick: real host is evil.example
    "http://user:pw@nginx/",                     # credentials in URL
    "https://nginx/",                            # same host, other scheme
    "http://nginx:8080/",                        # same host, other port
    "http://app:9000/",                          # another lab container
    "http://egress-proxy:3128/",                 # the proxy itself
    "file:///etc/passwd",
    "javascript:alert(1)",
    "",
])
def test_off_target_urls_are_refused_without_sending(url):
    tool, sent = make_tool(ok)
    result = tool.request("GET", url)
    assert result.status is None
    assert result.error.startswith("refused:")
    assert sent == []          # nothing left the tool


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH", "CONNECT", "TRACE", ""])
def test_other_methods_are_refused(method):
    tool, sent = make_tool(ok)
    assert tool.request(method, "/").error.startswith("refused:")
    assert sent == []


def test_lowercase_methods_are_accepted():
    tool, sent = make_tool(ok)
    assert tool.request("post", "/login", body="a=b").status == 200
    assert sent[0].method == "POST"


def test_oversized_request_body_is_refused():
    tool, sent = make_tool(ok)
    assert "over" in tool.request("POST", "/login", body="x" * 20_001).error
    assert sent == []


# --- Redirects -----------------------------------------------------------------

def test_redirect_is_not_followed_and_location_is_shown():
    def redirect_off_target(request):
        return httpx.Response(302, headers={"location": "http://evil.example/steal"})

    tool, sent = make_tool(redirect_off_target)
    result = tool.request("GET", "/go")
    assert result.status == 302
    assert result.headers["location"] == "http://evil.example/steal"
    assert len(sent) == 1                                     # not followed
    assert tool.request("GET", result.headers["location"]).error.startswith("refused:")


# --- What the model sees ---------------------------------------------------------

def test_large_body_is_truncated():
    tool, _ = make_tool(lambda r: httpx.Response(200, text="A" * 10_000,
                                                 headers={"content-type": "text/plain"}),
                        max_body_chars=100)
    result = tool.request("GET", "/big")
    assert result.body_chars_total == 10_000
    assert result.body.startswith("A" * 100)
    assert "truncated, 9900 more characters" in result.body


def test_binary_body_is_not_shown():
    tool, _ = make_tool(lambda r: httpx.Response(200, content=b"\x89PNG\r\n\x1a\n" + b"\0" * 50,
                                                 headers={"content-type": "image/png"}))
    assert tool.request("GET", "/favicon.png").body == "[binary content, 58 bytes, not shown]"


def test_tool_text_contains_status_headers_and_body():
    tool, _ = make_tool(ok)
    text = tool.request("GET", "/about").to_tool_text()
    assert text.startswith("HTTP 200")
    assert "content-type: text/html" in text
    assert "hello from /about" in text


def test_connection_error_is_reported_not_raised():
    def boom(request):
        raise httpx.ConnectError("connection refused", request=request)

    tool, _ = make_tool(boom)
    result = tool.request("GET", "/")
    assert result.status is None
    assert "ConnectError" in result.error


# --- Session behaviour -------------------------------------------------------------

def test_cookies_persist_between_requests():
    def handler(request):
        if request.url.path == "/login":
            return httpx.Response(200, headers={"set-cookie": "session=abc; Path=/"})
        return httpx.Response(200, text=request.headers.get("cookie", "no cookie"),
                              headers={"content-type": "text/plain"})

    tool, _ = make_tool(handler)
    tool.request("GET", "/login")
    assert tool.request("GET", "/dashboard").body == "session=abc"


def test_custom_headers_and_body_are_sent():
    tool, sent = make_tool(ok)
    tool.request("POST", "/login", headers={"Content-Type": "application/x-www-form-urlencoded"},
                 body="email=a%40b.co&password=x")
    assert sent[0].headers["content-type"] == "application/x-www-form-urlencoded"
    assert sent[0].content == b"email=a%40b.co&password=x"


def test_default_client_ignores_proxy_env_and_redirects(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://egress-proxy:3128")
    monkeypatch.setenv("HTTPS_PROXY", "http://egress-proxy:3128")
    tool = HttpTool(BASE)
    assert tool._client.trust_env is False
    assert tool._client.follow_redirects is False
    tool.close()


# --- Total time limit and size cap (the tarpit drips) ----------------------------

class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def dripping(clock: FakeClock, seconds_per_chunk: float, chunks: int | None = None, sent: list | None = None):
    """A server that sends one small chunk every `seconds_per_chunk` (fake time), forever if chunks is None."""
    def handler(request):
        def body():
            i = 0
            while chunks is None or i < chunks:
                clock.now += seconds_per_chunk
                if sent is not None:
                    sent.append(i)
                yield f"<a href='f{i}/'>f{i}/</a>\n".encode()
                i += 1
        return httpx.Response(200, headers={"content-type": "text/html"}, content=body())
    return handler


def test_a_response_that_drips_past_the_limit_is_stopped_and_reported():
    clock, sent = FakeClock(), []
    tool, _ = make_tool(dripping(clock, 1.0, sent=sent), clock=clock, max_request_seconds=30)
    result = tool.request("GET", "/backup/")
    assert result.status == 200
    assert result.error.startswith("stopped after 30 s: the response was still arriving (HTTP 200,")
    assert len(sent) == 31                       # read until just past the limit, then the connection was closed
    assert result.elapsed_ms == 31_000
    assert tool.request("GET", "/").error        # the tool still works after a cut-off


def test_a_slow_page_that_ends_in_time_is_read_completely():
    clock = FakeClock()
    tool, _ = make_tool(dripping(clock, 1.0, chunks=20), clock=clock, max_request_seconds=30)
    result = tool.request("GET", "/backup/")
    assert result.error is None and result.status == 200
    assert result.body.count("<a href=") == 20
    assert result.elapsed_ms == 20_000


def test_a_huge_body_is_cut_at_the_size_cap():
    sent = []

    def endless(request):
        def body():
            while True:
                sent.append(1)
                yield b"x" * 65536
        return httpx.Response(200, headers={"content-type": "text/plain"}, content=body())

    tool, _ = make_tool(endless, max_response_bytes=1_000_000, max_body_chars=10_000_000)
    result = tool.request("GET", "/backup/db.sql")
    assert result.error is None
    assert result.body.startswith("x" * 1_000_000)
    assert result.body.endswith("[... response over 1000000 bytes, the rest was not downloaded]")
    assert len(sent) == 16                       # 16 * 64 KiB just passes 1 MB; nothing more was asked for


def test_binary_bodies_count_only_what_was_read():
    def big_zip(request):
        return httpx.Response(200, headers={"content-type": "application/zip"},
                              content=iter([b"PK" + b"\0" * 700_000, b"\0" * 700_000]))

    tool, _ = make_tool(big_zip)
    assert tool.request("GET", "/x.zip").body == "[binary content, 1000000+ bytes, not shown]"


def test_a_real_server_that_never_stops_is_cut_off_in_real_time():
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Endless(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            try:
                while True:
                    self.wfile.write(b"<a href='x/'>x/</a>\n")
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                pass   # the tool closed the connection

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Endless)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        tool = HttpTool(f"http://127.0.0.1:{server.server_port}", max_request_seconds=1)
        started = time.monotonic()
        result = tool.request("GET", "/backup/")
        took = time.monotonic() - started
    finally:
        server.shutdown()
    assert result.error.startswith("stopped after 1 s")
    assert 1.0 <= took < 2.0
