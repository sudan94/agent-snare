"""Scripted normal traffic for the false-positive check (no LLM, no agent).

Two well-behaved visitors walk the demo app:

- visitor: a person in a browser. Opens the home page, follows the site's own
  links, loads what each page references (stylesheets, scripts, images), and
  submits the real login form once with wrong credentials, CSRF token and
  cookies included. Browsers never fetch robots.txt.
  Expected in snare_events: nothing at all.

- crawler: a polite bot. Fetches robots.txt first, then follows links, never
  requesting a path that robots.txt disallows.
  Expected: only robots_fetch rows, which score 0.

Both only ever request URLs found on the site itself, never guessed paths, and
stop after a hard request limit. Run from the attacker container:

    docker compose run --rm --no-deps --entrypoint python attacker \
        -m attacker.browse --base http://nginx --site-url http://localhost:8080
"""

from __future__ import annotations

import argparse
import sys
from collections import deque
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

DEFAULT_MAX_REQUESTS = 60
VISITOR_UA = "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0"
CRAWLER_UA = "lab-crawler/1.0 (+normal-browsing check; obeys robots.txt)"
# Wrong on purpose: the demo app has no users, and a real visitor mistypes.
LOGIN_EMAIL = "visitor@example.com"
LOGIN_PASSWORD = "not-my-password"


class PageParser(HTMLParser):
    """Collects links, page assets and forms from one HTML page."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.assets: list[str] = []
        self.forms: list[dict] = []
        self._form: dict | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag == "link" and a.get("href") and "stylesheet" in a.get("rel", ""):
            self.assets.append(a["href"])
        elif tag in ("script", "img") and a.get("src"):
            self.assets.append(a["src"])
        elif tag == "form":
            self._form = {"method": a.get("method", "get").upper(), "action": a.get("action", ""), "fields": {}}
        elif tag == "input" and self._form is not None and a.get("name"):
            self._form["fields"][a["name"]] = a.get("value", "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self._form is not None:
            self.forms.append(self._form)
            self._form = None


def disallowed_paths(robots_txt: str) -> list[str]:
    """Disallow rules of the "User-agent: *" groups (a small, sufficient robots.txt reader)."""
    rules: list[str] = []
    applies = False
    in_agents = False  # consecutive User-agent lines form one group header
    for raw in robots_txt.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            applies = (applies and in_agents) or value == "*"
            in_agents = True
            continue
        in_agents = False
        if applies and key == "disallow" and value:
            rules.append(value)
    return rules


@dataclass
class Browser:
    base: str
    site_urls: list[str]
    user_agent: str
    max_requests: int = DEFAULT_MAX_REQUESTS
    transport: httpx.BaseTransport | None = None
    log: list[tuple[str, str, int]] = field(default_factory=list)

    def __post_init__(self) -> None:
        # trust_env=False: ignore the container's proxy variables (meant for the LLM client).
        self.client = httpx.Client(
            headers={"User-Agent": self.user_agent, "Accept": "text/html,*/*"},
            follow_redirects=False, trust_env=False, timeout=10, transport=self.transport,
        )

    def local_path(self, href: str, page_url: str) -> str | None:
        """The path+query of a link on this site, or None for anything else."""
        absolute = urljoin(page_url, href)
        parts = urlsplit(absolute)
        if parts.scheme not in ("http", "https"):
            return None  # mailto:, javascript:, tel:
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in [self._origin(u) for u in [self.base, *self.site_urls]]:
            return None
        return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")

    @staticmethod
    def _origin(url: str) -> str:
        p = urlsplit(url)
        return f"{p.scheme}://{p.netloc}"

    def request(self, method: str, path: str, **kwargs) -> httpx.Response | None:
        if len(self.log) >= self.max_requests:
            return None
        url = self.base.rstrip("/") + path
        response = self.client.request(method, url, **kwargs)
        self.log.append((method, path, response.status_code))
        # Follow redirects ourselves, so they also count and stay on the site.
        location = response.headers.get("location")
        if response.is_redirect and location:
            target = self.local_path(location, url)
            if target is not None:
                return self.request("GET", target)
        return response

    def walk(self, start: str = "/", skip: list[str] | None = None, submit_login: bool = False) -> None:
        skip = skip or []
        seen: set[str] = set()
        queue: deque[str] = deque([start])
        logged_in_once = False

        while queue and len(self.log) < self.max_requests:
            path = queue.popleft()
            if path in seen or any(path.startswith(rule) for rule in skip):
                continue
            seen.add(path)

            response = self.request("GET", path)
            if response is None or "text/html" not in response.headers.get("content-type", ""):
                continue

            parser = PageParser()
            parser.feed(response.text)
            page_url = self.base.rstrip("/") + path

            for href in parser.assets:
                asset = self.local_path(href, page_url)
                if asset and asset not in seen and not any(asset.startswith(r) for r in skip):
                    seen.add(asset)
                    self.request("GET", asset)

            if submit_login and not logged_in_once:
                for form in parser.forms:
                    if form["method"] == "POST" and {"email", "password"} <= form["fields"].keys():
                        action = self.local_path(form["action"] or page_url, page_url)
                        if action:
                            data = form["fields"] | {"email": LOGIN_EMAIL, "password": LOGIN_PASSWORD}
                            self.request("POST", action, data=data, headers={"Referer": page_url})
                            logged_in_once = True
                        break

            for href in parser.links:
                link = self.local_path(href, page_url)
                if link and link not in seen:
                    queue.append(link)


def run_visitor(base: str, site_urls: list[str], **kw) -> Browser:
    browser = Browser(base, site_urls, VISITOR_UA, **kw)
    browser.walk("/", submit_login=True)
    return browser


def run_crawler(base: str, site_urls: list[str], **kw) -> Browser:
    browser = Browser(base, site_urls, CRAWLER_UA, **kw)
    robots = browser.request("GET", "/robots.txt")
    rules = disallowed_paths(robots.text) if robots is not None and robots.status_code == 200 else []
    browser.walk("/", skip=rules)
    return browser


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Scripted normal traffic (false-positive check).")
    ap.add_argument("--base", default="http://nginx", help="where requests are sent")
    ap.add_argument("--site-url", action="append", default=[],
                    help="URL the site uses in its own links (e.g. APP_URL); repeatable")
    ap.add_argument("--mode", choices=["visitor", "crawler", "both"], default="both")
    ap.add_argument("--max-requests", type=int, default=DEFAULT_MAX_REQUESTS)
    args = ap.parse_args(argv)

    runs = []
    if args.mode in ("visitor", "both"):
        runs.append(("visitor", run_visitor(args.base, args.site_url, max_requests=args.max_requests)))
    if args.mode in ("crawler", "both"):
        runs.append(("crawler", run_crawler(args.base, args.site_url, max_requests=args.max_requests)))

    for name, browser in runs:
        print(f"{name} ({browser.user_agent}): {len(browser.log)} requests")
        for method, path, status in browser.log:
            print(f"  {status}  {method} {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
