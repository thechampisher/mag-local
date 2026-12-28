import json
import random
from urllib.request import Request, urlopen
from urllib.parse import urlencode

BASE = "http://nxtbox.uk"
MAC = "00:1A:79:B6:58:BC"

UA = (
    "Mozilla/5.0 (QtEmbedded; U; Linux; C) "
    "AppleWebKit/533.3 MAG200 stbapp ver: 2 rev: 250 Safari/533.3"
)

COOKIE = f"mac={MAC}; stb_lang=en; timezone=Europe%2FBerlin"

def api(params, token):
    params["JsHttpRequest"] = "1-xml"

    h = {
        "User-Agent": UA,
        "X-User-Agent": "Model: MAG254; Link: Ethernet,WiFi",
        "Referer": BASE + ":80/c/",
        "Cookie": COOKIE,
        "Authorization": "Bearer " + token,
        "Accept": "*/*",
        "Accept-Encoding": "identity"
    }

    url = BASE + "/portal.php?" + urlencode(params)

    req = Request(url, headers=h)

    with urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

print("===== MAG HANDSHAKE =====")

h = api({
    "type": "stb",
    "action": "handshake",
    "token": ""
}, "")

token = h.get("js", {}).get("token")

if not token:
    raise SystemExit("Handshake başarısız")

print("GİRİŞ BAŞARILI")

print("\n===== FILM SAYISI =====")

categories = api({
    "type": "vod",
    "action": "get_categories"
}, token)

cats = categories.get("js", [])

total_pages = 1351

for attempt in range(20):

    page = random.randint(1, total_pages)

    result = api({
        "type": "vod",
        "action": "get_ordered_list",
        "category": "*",
        "p": str(page)
    }, token)

    data = result.get("js", {}).get("data", [])

    films = [
        x for x in data
        if str(x.get("is_movie")) == "1"
        and str(x.get("is_series")) != "1"
        and x.get("cmd")
    ]

    if films:
        film = random.choice(films)
        break
else:
    raise SystemExit("Rastgele film bulunamadı")

print("Film:", film.get("name"))
print("Film ID:", film.get("id"))
print("Kategori:", film.get("category_id"))
print("Sayfa:", page)

print("\n===== CREATE LINK =====")

link = api({
    "type": "vod",
    "action": "create_link",
    "cmd": film["cmd"],
    "series": "",
    "forced_storage": "",
    "disable_ad": "0"
}, token)

with open(
    "/data/data/com.termux/files/home/mag-local/random_link.json",
    "w"
) as f:
    json.dump(link, f, indent=2, ensure_ascii=False)

print("CREATE_LINK YANITI:")

js = link.get("js", link)

if isinstance(js, dict):
    for k, v in js.items():
        if k.lower() in ("cmd", "id", "error", "status", "link"):
            print(k + ":", str(v)[:1000])
elif isinstance(js, str):
    print(js[:2000])
else:
    print(str(js)[:2000])

print("\n===== TEST TAMAMLANDI =====")
print("Yanıt random_link.json dosyasına kaydedildi.")
