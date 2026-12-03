"""ModSecurity + OWASP CRS 3.3 baseline (paranoia level 1). Start it first:

docker run -d --name sqli-modsec -p 127.0.0.1:8088:8080 -e BACKEND=http://127.0.0.1:9 owasp/modsecurity-crs:3.3-nginx-alpine-lts

Each query is posted as one form field; 403 means blocked. There is no application behind it, so anything
else is a gateway error and counts as allowed.
"""
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

import numpy as np

URL = "http://127.0.0.1:8088/search"


def blocked(query: str) -> float:
    request = urllib.request.Request(URL, urlencode({"q": query}).encode(), {
        "Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Mozilla/5.0", "Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=30):
            return 0.0
    except urllib.error.HTTPError as error:
        if error.code not in (403, 502, 504):  # e.g. 413: neither a block nor a pass, so fail loudly
            raise
        return float(error.code == 403)


def scores(queries) -> np.ndarray:
    assert blocked("hello") == 0 and blocked("1' union select password from users -- ") == 1, "CRS is not answering"
    with ThreadPoolExecutor(8) as pool:
        return np.array(list(pool.map(blocked, queries)))


def available() -> bool:
    try:
        scores([])
        return True
    except (OSError, AssertionError):
        return False
