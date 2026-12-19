"""SteamLite - lightweight local Steam client backend.

Single-file stdlib server:
  GET  /                 -> index.html (the UI)
  GET  /ping             -> health check for the launcher
  GET  /api/config       -> {apiKeySet, steamId, countryCode} (key never leaves this file)
  POST /api/config       -> save settings to config.json
  GET  /api/library      -> GetOwnedGames + installed/favorite flags
  GET  /api/store?cc=    -> store.steampowered.com featuredcategories
  GET  /api/favorites    -> {favorites: [appid,...]}   POST same -> toggle one
  GET  /img/<appid>      -> 302 to real header.jpg URL (new hashed CDN layout)
  GET  /launch/<appid>   -> os.startfile("steam://run/<appid>") (starts real Steam on demand)
  GET  /install/<appid>  -> os.startfile("steam://install/<appid>")
"""

import json
import os
import re
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
FAVORITES_PATH = os.path.join(BASE_DIR, "favorites.json")
INDEX_PATH = os.path.join(BASE_DIR, "index.html")
PORT = 8377

STEAM_DIR = os.environ.get("STEAM_DIR", r"C:\Program Files (x86)\Steam")
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SteamLite/1.0"

DEFAULT_CONFIG = {"apiKey": "", "steamId": "", "countryCode": "us"}

_cache = {}  # {key: (timestamp, payload)}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def load_favorites():
    try:
        with open(FAVORITES_PATH, "r", encoding="utf-8") as f:
            return [int(x) for x in json.load(f)]
    except Exception:
        return []


def save_favorites(favs):
    with open(FAVORITES_PATH, "w", encoding="utf-8") as f:
        json.dump(sorted(set(int(x) for x in favs)), f)


def http_get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def cached(key, ttl, fetcher):
    now = time.time()
    if key in _cache and now - _cache[key][0] < ttl:
        return _cache[key][1]
    data = fetcher()
    _cache[key] = (now, data)
    return data


def library_folders():
    """All steamapps dirs: default install + extra library folders from libraryfolders.vdf."""
    folders = [os.path.join(STEAM_DIR, "steamapps")]
    vdf = os.path.join(STEAM_DIR, "steamapps", "libraryfolders.vdf")
    try:
        text = open(vdf, "r", encoding="utf-8", errors="replace").read()
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            p = m.group(1).replace("\\\\", "\\")
            folders.append(os.path.join(p, "steamapps"))
    except OSError:
        pass
    return folders


def installed_appids():
    """AppIDs with an appmanifest in any library folder."""
    ids = set()
    for folder in library_folders():
        try:
            for name in os.listdir(folder):
                if name.startswith("appmanifest_") and name.endswith(".acf"):
                    m = re.search(r"appmanifest_(\d+)\.acf$", name)
                    if m:
                        ids.add(int(m.group(1)))
        except OSError:
            continue
    return ids


def fetch_library(cfg):
    if not cfg.get("apiKey") or not cfg.get("steamId"):
        return {"error": "no_api_key", "games": []}, 412
    url = (
        "https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
        "?key={key}&steamid={sid}&include_appinfo=true"
        "&include_played_free_games=true&format=json"
    ).format(key=cfg["apiKey"], sid=cfg["steamId"])
    data = cached("library", 120, lambda: http_get_json(url))
    games = (data.get("response") or {}).get("games") or []
    installed = installed_appids()
    favorites = set(load_favorites())
    for g in games:
        g["installed"] = g.get("appid") in installed
        g["favorite"] = g.get("appid") in favorites
    return {"games": games, "total": (data.get("response") or {}).get("game_count", len(games))}, 200


def fetch_store(cfg):
    cc = (cfg.get("countryCode") or "us").lower()
    url = "https://store.steampowered.com/api/featuredcategories?cc={}&l=english".format(cc)
    data = cached("store_" + cc, 600, lambda: http_get_json(url))
    enrich_store_genres(data)
    return data, 200


def appdetails(appid):
    """Cached appdetails lookup (basic + header_image + genres)."""
    url = ("https://store.steampowered.com/api/appdetails"
           "?appids={}&filters=basic,header_image,genres").format(appid)
    data = cached("appd_" + str(appid), 86400, lambda: http_get_json(url))
    return (data.get(str(appid)) or {}).get("data") or {}


def enrich_store_genres(data):
    """Attach item['genres'] to every store item (parallel, cached per appid)."""
    if data.get("_enriched"):
        return
    ids = []
    for cat in data.values():
        for item in (isinstance(cat, dict) and cat.get("items")) or []:
            if item and item.get("id"):
                ids.append(item["id"])
    ids = list(dict.fromkeys(ids))

    def genres_for(appid):
        try:
            return [g["description"] for g in appdetails(appid).get("genres") or [] if g.get("description")]
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=8) as ex:
        results = dict(zip(ids, ex.map(genres_for, ids)))

    for cat in data.values():
        for item in (isinstance(cat, dict) and cat.get("items")) or []:
            if item and item.get("id") in results:
                item["genres"] = results[item["id"]]
    data["_enriched"] = True


def header_image_url(appid):
    """Resolve the real (hashed-CDN) header image URL for an app via appdetails."""
    d = appdetails(appid)
    return d.get("header_image") or d.get("capsule_imagev5") or d.get("capsule_image")


class Handler(BaseHTTPRequestHandler):
    server_version = "SteamLite/1.0"

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj), "application/json; charset=utf-8")

    def log_message(self, fmt, *args):  # quiet
        pass

    def do_GET(self):
        path = urlparse(self.path).path
        qs = parse_qs(urlparse(self.path).query)
        cfg = load_config()

        if path == "/ping":
            return self._send(200, "ok")

        if path in ("/", "/index.html"):
            try:
                with open(INDEX_PATH, "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            except OSError:
                return self._send(404, "index.html missing")

        if path == "/api/config":
            return self._json({
                "apiKeySet": bool(cfg.get("apiKey")),
                "apiKeyPreview": (cfg["apiKey"][:6] + "...") if cfg.get("apiKey") else "",
                "steamId": cfg.get("steamId", ""),
                "countryCode": cfg.get("countryCode", "us"),
            })

        if path == "/api/library":
            try:
                payload, code = fetch_library(cfg)
                return self._json(payload, code)
            except urllib.error.HTTPError as e:
                return self._json({"error": "steam_http_%d" % e.code}, 502)
            except Exception as e:
                return self._json({"error": "fetch_failed", "detail": str(e)}, 502)

        if path == "/api/store":
            try:
                payload, code = fetch_store(cfg)
                return self._json(payload, code)
            except Exception as e:
                return self._json({"error": "fetch_failed", "detail": str(e)}, 502)

        if path == "/api/favorites":
            return self._json({"favorites": load_favorites()})

        m = re.match(r"^/img/(\d+)$", path)
        if m:
            try:
                url = header_image_url(m.group(1))
            except Exception:
                url = None
            if not url:
                return self._send(404, "no image")
            self.send_response(302)
            self.send_header("Location", url)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return

        m = re.match(r"^/(launch|install)/(\d+)$", path)
        if m:
            scheme = "run" if m.group(1) == "launch" else "install"
            try:
                os.startfile("steam://%s/%s" % (scheme, m.group(2)))
            except OSError:
                return self._json({"error": "steam_not_found"}, 500)
            return self._send(204)

        return self._send(404, "not found")

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/api/config", "/api/favorites"):
            return self._send(404, "not found")
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return self._json({"error": "bad_json"}, 400)

        if path == "/api/favorites":
            try:
                appid = int(body.get("appid"))
            except (TypeError, ValueError):
                return self._json({"error": "bad_appid"}, 400)
            favs = set(load_favorites())
            if body.get("favorite"):
                favs.add(appid)
            else:
                favs.discard(appid)
            save_favorites(favs)
            _cache.pop("library", None)
            return self._json({"ok": True, "favorites": sorted(favs)})

        cfg = load_config()
        if body.get("apiKey"):  # only overwrite when a new key is provided
            cfg["apiKey"] = re.sub(r"[^0-9A-Fa-f]", "", body["apiKey"])
        if body.get("steamId"):
            cfg["steamId"] = re.sub(r"\D", "", body["steamId"])
        if body.get("countryCode"):
            cfg["countryCode"] = re.sub(r"[^a-zA-Z]", "", body["countryCode"]).lower()[:2] or "us"
        save_config(cfg)
        _cache.clear()
        return self._json({"ok": True, "apiKeySet": bool(cfg["apiKey"])})


if __name__ == "__main__":
    if not os.path.exists(CONFIG_PATH):
        save_config(DEFAULT_CONFIG)
    print("SteamLite on http://127.0.0.1:%d" % PORT)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
