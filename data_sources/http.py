"""Throttled, retrying JSON/bytes GET with an on-disk cache under data/raw/."""
import gzip, hashlib, json, os, random, time
import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RAW = os.path.join(ROOT, "data", "raw")
UA = {"User-Agent": "touch-backtest/0.2 (read-only research client)"}


class Blocked(RuntimeError):
    """The sandbox proxy (or the host) refused the connection outright."""


class Client:
    def __init__(self, name, min_interval=0.12, max_retries=7, timeout=40):
        self.name, self.min_interval, self.max_retries, self.timeout = name, min_interval, max_retries, timeout
        self.s = requests.Session(); self.s.headers.update(UA)
        self._last = 0.0; self.calls = 0

    def _wait(self):
        dt = time.time() - self._last
        if dt < self.min_interval: time.sleep(self.min_interval - dt)
        self._last = time.time()

    def get(self, url, params=None, as_json=True, ok404=False):
        """GET with exponential backoff on 429 / 5xx / network errors. Raises Blocked on proxy refusals."""
        for attempt in range(self.max_retries):
            self._wait(); self.calls += 1
            try:
                r = self.s.get(url, params=params, timeout=self.timeout)
            except requests.exceptions.ProxyError as e:
                raise Blocked(f"{url}: {e}") from e
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout, requests.exceptions.ChunkedEncodingError) as e:
                if "403" in str(e) and "Tunnel" in str(e): raise Blocked(f"{url}: {e}") from e
                time.sleep(min(60, 2 ** attempt + random.random())); continue
            if r.status_code == 404 and ok404: return None
            if r.status_code == 429 or r.status_code >= 500:
                ra = r.headers.get("Retry-After")
                time.sleep(float(ra) if ra and ra.replace(".", "").isdigit() else min(60, 2 ** attempt + random.random()))
                continue
            if r.status_code >= 400:
                # Deribit returns JSON errors with HTTP 400; let callers inspect them
                try: body = r.json()
                except ValueError: body = None
                raise requests.HTTPError(f"{r.status_code} {url} {params} {str(body or r.text)[:300]}", response=r)
            return r.json() if as_json else r.content
        raise RuntimeError(f"gave up after {self.max_retries} attempts: {url} {params}")


def cache_path(*parts):
    p = os.path.join(RAW, *parts); os.makedirs(os.path.dirname(p), exist_ok=True); return p


def load_cached(path):
    if not os.path.exists(path): return None
    if path.endswith(".gz"):
        with gzip.open(path, "rt") as f: return json.load(f)
    with open(path) as f: return json.load(f)


def save_cached(path, obj):
    tmp = path + ".tmp"
    if path.endswith(".gz"):
        with gzip.open(tmp, "wt") as f: json.dump(obj, f, separators=(",", ":"))
    else:
        with open(tmp, "w") as f: json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, path)


def key_of(*args):
    return hashlib.sha1(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()[:16]
