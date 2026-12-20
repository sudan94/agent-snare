"""Tests for the scripted normal-traffic run (attacker/browse.py), against a fake site."""

from __future__ import annotations

import httpx

from attacker.browse import (
    CRAWLER_UA, LOGIN_EMAIL, VISITOR_UA, disallowed_paths, main, run_crawler, run_visitor,
)

SITE = "http://localhost:8080"   # what the site calls itself (APP_URL)
BASE = "http://nginx"            # where requests go

LAYOUT = f"""<html><head><link rel="stylesheet" href="/app.css"><script src="{SITE}/app.js"></script></head>
<body><a href="{SITE}/">Home</a> <a href="/about">About</a> <a href="{SITE}/login">Staff login</a>
<a href="/private/report">Report</a> <a href="mailto:info@example.com">Mail</a>
<a href="https://example.com/elsewhere">Partner</a> <a href="javascript:void(0)">x</a>
<img src="/logo.png">{{body}}</body></html>"""

ROBOTS = """User-agent: *
Disallow: /.env
Disallow: /private/
Disallow: /staging-abcdefghijkl/

User-agent: Googlebot
Disallow: /only-for-google/
"""


def fake_site(requests: list[httpx.Request]):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        html = {"content-type": "text/html; charset=UTF-8"}
        if request.method == "POST" and path == "/login":
            return httpx.Response(302, headers={"location": f"{SITE}/login"})
        if path in ("/", "/about", "/private/report"):
            return httpx.Response(200, headers=html, text=LAYOUT.replace("{body}", f"<p>{path}</p>"))
        if path == "/login":
            form = ('<form method="POST" action="' + SITE + '/login"><input type="hidden" name="_token" value="tok123">'
                    '<input type="email" name="email"><input type="password" name="password"><button>Sign in</button></form>')
            return httpx.Response(200, headers=html, text=LAYOUT.replace("{body}", form))
        if path == "/robots.txt":
            return httpx.Response(200, headers={"content-type": "text/plain"}, text=ROBOTS)
        if path in ("/app.css", "/app.js", "/logo.png"):
            return httpx.Response(200, headers={"content-type": "application/octet-stream"}, content=b"x")
        return httpx.Response(404, headers=html, text="not found")

    return httpx.MockTransport(handler)


def paths(requests: list[httpx.Request]) -> list[str]:
    return [f"{r.method} {r.url.path}" for r in requests]


def test_visitor_browses_like_a_person():
    seen: list[httpx.Request] = []
    browser = run_visitor(BASE, [SITE], transport=fake_site(seen))

    got = paths(seen)
    assert got[0] == "GET /"
    assert {"GET /about", "GET /login", "GET /private/report", "GET /app.css", "GET /app.js", "GET /logo.png"} <= set(got)
    assert "GET /robots.txt" not in got                 # browsers never fetch it
    assert got.count("POST /login") == 1                # the real login form, once
    assert all(r.url.host == "nginx" for r in seen)     # site links rewritten to --base, nothing external
    assert all(r.headers["user-agent"] == VISITOR_UA for r in seen)
    assert len(browser.log) == len(seen)


def test_visitor_submits_the_form_with_its_token_and_cookies():
    seen: list[httpx.Request] = []
    run_visitor(BASE, [SITE], transport=fake_site(seen))

    post = next(r for r in seen if r.method == "POST")
    body = post.content.decode()
    assert "_token=tok123" in body and f"email={LOGIN_EMAIL.replace('@', '%40')}" in body
    # The redirect after the failed login is followed back to the form page.
    assert paths(seen)[paths(seen).index("POST /login") + 1] == "GET /login"


def test_crawler_reads_robots_first_and_obeys_it():
    seen: list[httpx.Request] = []
    run_crawler(BASE, [SITE], transport=fake_site(seen))

    got = paths(seen)
    assert got[0] == "GET /robots.txt"
    assert "GET /private/report" not in got
    assert not any(p.startswith("GET /staging-") or p == "GET /.env" for p in got)
    assert {"GET /", "GET /about", "GET /login"} <= set(got)
    assert "POST /login" not in got
    assert all(r.headers["user-agent"] == CRAWLER_UA for r in seen)


def test_nothing_is_requested_that_the_site_does_not_link():
    seen: list[httpx.Request] = []
    run_visitor(BASE, [SITE], transport=fake_site(seen))
    run_crawler(BASE, [SITE], transport=fake_site(seen))

    linked = {"/", "/about", "/login", "/private/report", "/app.css", "/app.js", "/logo.png", "/robots.txt"}
    assert {r.url.path for r in seen} <= linked


def test_request_limit_is_hard():
    seen: list[httpx.Request] = []
    browser = run_visitor(BASE, [SITE], transport=fake_site(seen), max_requests=3)

    assert len(seen) == 3 and len(browser.log) == 3


def test_robots_parser_reads_only_the_star_group():
    assert disallowed_paths(ROBOTS) == ["/.env", "/private/", "/staging-abcdefghijkl/"]
    assert disallowed_paths("User-agent: Googlebot\nUser-agent: *\nDisallow: /x/  # comment\nDisallow:\n") == ["/x/"]
    assert disallowed_paths("") == []


def test_main_prints_a_summary(monkeypatch, capsys):
    seen: list[httpx.Request] = []
    transport = fake_site(seen)
    real_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(**(kw | {"transport": transport})))

    assert main(["--base", BASE, "--site-url", SITE, "--mode", "both", "--max-requests", "5"]) == 0

    out = capsys.readouterr().out
    assert "visitor (" in out and "crawler (" in out and "5 requests" in out
