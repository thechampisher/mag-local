import json
from urllib.request import Request, urlopen
from urllib.parse import urlencode

HOST = "nxtbox.uk"
BASE = "http://" + HOST
MAC = "00:1A:79:B6:58:BC"

UA = (
    "Mozilla/5.0 (QtEmbedded; U; Linux; C) "
    "AppleWebKit/533.3 MAG200 stbapp ver: 2 rev: 250 Safari/533.3"
)

COOKIE = (
    f"mac={MAC}; stb_lang=en; "
    "timezone=Europe%2FBerlin"
)

TOKEN = ""

def api(params):
    global TOKEN

    params["JsHttpRequest"] = "1-xml"

    headers = {
        "User-Agent": UA,
        "X-User-Agent": "Model: MAG254; Link: Ethernet,WiFi",
        "Referer": BASE + ":80/c/",
        "Cookie": COOKIE,
        "Accept": "*/*",
        "Accept-Encoding": "identity"
    }

    if TOKEN:
        headers["Authorization"] = "Bearer " + TOKEN

    url = BASE + "/portal.php?" + urlencode(params)

    req = Request(url, headers=headers)

    with urlopen(req, timeout=25) as r:
        raw = r.read().decode("utf-8", "replace")
        print("\nHTTP:", r.status)
        return json.loads(raw)

def save(name, data):
    path = f"/data/data/com.termux/files/home/mag-local/{name}.json"

    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print("Kaydedildi:", path)

print("===== 1. MAG HANDSHAKE =====")

h = api({
    "type": "stb",
    "action": "handshake",
    "token": ""
})

save("handshake", h)

TOKEN = (
    h.get("js", {}).get("token")
    or h.get("token")
)

if not TOKEN:
    raise SystemExit("HANDSHAKE TOKEN BULUNAMADI")

print("HANDSHAKE BAŞARILI")

print("\n===== 2. GET PROFILE =====")

profile = api({
    "type": "stb",
    "action": "get_profile",
    "hd": "1"
})

save("profile", profile)

print(json.dumps(profile, ensure_ascii=False, indent=2)[:5000])

print("\n===== 3. VOD CATEGORIES =====")

categories = api({
    "type": "vod",
    "action": "get_categories"
})

save("categories", categories)

print(json.dumps(categories, ensure_ascii=False, indent=2)[:10000])

print("\n===== 4. VOD FILM LIST TEST =====")

films = api({
    "type": "vod",
    "action": "get_ordered_list",
    "category": "*",
    "p": "1"
})

save("films", films)

print(json.dumps(films, ensure_ascii=False, indent=2)[:12000])

print("\n===== API KEŞİF TAMAMLANDI =====")
