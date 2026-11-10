"""Discover only public KM price links tied to a verified page identity."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .parsers import km_identity


_PRICE_PATH = re.compile(r"/jiage/(?:history_price_\d{4}-\d{4}-\d{2}|month_price_\d{4}-\d{4})\.html")
_SETDATA = re.compile(
    r"setdata\(\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'\s*,"
    r"\s*\$\(this\)\s*,\s*'[^']*'\s*,\s*'(\d{4}-\d{4})'\s*\)"
)


def _official_price_path(href):
    if not href or any(c.isspace() for c in href) or "\\" in href:
        return None
    parsed = urlsplit(urljoin("https://www.kmzyw.com.cn/jiage/", href))
    if (parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != "www.kmzyw.com.cn"
            or parsed.query or parsed.fragment or not _PRICE_PATH.fullmatch(parsed.path)):
        return None
    return parsed.path


class _PriceAnchors(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.anchors = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "a":
            self.current = {"path": _official_price_path(attributes.get("href")), "setdata": []}
            self.anchors.append(self.current)
        if self.current is not None and attributes.get("onclick"):
            self.current["setdata"].extend(_SETDATA.findall(attributes["onclick"]))

    def handle_endtag(self, tag):
        if tag == "a":
            self.current = None


def km_price_links(text: str, herb: str) -> list[str]:
    """Return ordered unique relative daily/monthly URLs for this herb.

    The page variables validate name, specification, origin and unit. A public
    specification anchor's setdata arguments must agree with that identity and
    its URL before its four-digit variety prefix can authorize other links.
    Missing or conflicting prefix evidence fails closed.
    """
    frequency = "daily" if re.search(r"var\s+drug_site\s*=", text) else "monthly"
    identity = km_identity(text, herb, frequency)
    parser = _PriceAnchors()
    parser.feed(text)
    prefixes = set()
    for anchor in parser.anchors:
        path = anchor["path"]
        if path is None:
            continue
        for name, standard, origin, code in anchor["setdata"]:
            if ((name, standard, origin) == (herb, identity["specification"], identity["origin"])
                    and re.search(r"price_" + re.escape(code) + r"(?:-\d{2})?\.html$", path)):
                prefixes.add(code[:4])
    if len(prefixes) != 1:
        raise ValueError("KM page variety prefix identity missing or ambiguous")
    prefix = prefixes.pop()
    return list(dict.fromkeys(
        anchor["path"] for anchor in parser.anchors
        if anchor["path"] and re.search(r"price_" + prefix + "-", anchor["path"])
    ))
