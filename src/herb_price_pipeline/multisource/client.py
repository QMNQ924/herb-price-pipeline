from __future__ import annotations

import re
import time
from urllib.parse import quote, urlsplit

import httpx


class StopCollection(RuntimeError):
    def __init__(self, message, response=None):
        super().__init__(message)
        self.response = response


class PublicClient:
    """Serial, unauthenticated requests with a stop-on-access-control policy."""

    def __init__(self, *, transport=None, sleeper=time.sleep, monotonic=time.monotonic):
        self.client = httpx.Client(transport=transport, timeout=30, trust_env=False)
        self.sleeper, self.monotonic, self.last = sleeper, monotonic, {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.client.close()

    def fetch(self, url, params=None, *, encode_depth=0, referer=None):
        target = urlsplit(url)
        if target.scheme != "https" or target.hostname not in {"www.yt1998.com", "www.kmzyw.com.cn"} or target.port not in (None, 443) or target.username:
            raise ValueError("unapproved public source host")
        host = target.hostname
        if host in self.last:
            self.sleeper(max(0, 3 - (self.monotonic() - self.last[host])))
        values = dict(params) if params is not None else None
        for _ in range(encode_depth):
            values = {k: quote(str(v), safe=";/?:@&=+$,#") for k, v in values.items()}
        headers = {"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
        if referer:
            headers["Referer"] = referer
        # Standalone Request intentionally does not copy client cookie state.
        request = httpx.Request("POST" if values is not None else "GET", url, data=values, headers=headers)
        try:
            response = self.client.send(request, follow_redirects=False)
        finally:
            self.last[host] = self.monotonic()
        text = response.text
        title = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
        blocked_title = bool(title and re.search(r"退出中|登录|安全检查|安全验证|访问验证|验证码|人机验证", title.group(1)))
        public_price_markup = "getHistoryPrice.do" in text or bool(re.search(r"var\s+drug_name\s*=", text))
        body_challenge = not public_price_markup and any(s in text for s in ("请输入验证码", "请完成人机验证", "拖动滑块完成验证", "请完成以下验证"))
        location = response.headers.get("Location", "")
        # The public catalogue links to a URL which KM canonically redirects to
        # the same variety's Bozhou page. No other redirects are followed.
        if (response.status_code in (301, 308) and params is None and
                target.hostname == "www.kmzyw.com.cn" and
                re.fullmatch(r"/jiage/history_price_\d{4}-\d{4}\.html", target.path) and
                not target.query and location == f"https://www.kmzyw.com.cn{target.path[:-5]}-01.html"):
            try:
                final = self.fetch(location, referer=referer)
            except StopCollection as exc:
                if exc.response is not None:
                    exc.response.history = [response, *exc.response.history]
                raise
            final.history = [response, *final.history]
            return final
        if response.status_code in (401, 403, 429) or 300 <= response.status_code < 400 or blocked_title or body_challenge or any(s in text for s in ("正在进行安全检查", "请先登录", "请登录后", "访问过于频繁")):
            raise StopCollection(f"source access control (HTTP {response.status_code})", response)
        response.raise_for_status()
        return response
