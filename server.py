import json
import re
import uuid
import time
import threading
import urllib.request
import urllib.error
import urllib.parse

from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler


# =========================================================
# AYARLAR
# =========================================================

HOST = "127.0.0.1"
PORT = 18766

MAG_HOST = "http://nxtbox.uk"
MAG_MAC = "00:1A:79:B6:58:BC"

MAG_UA = (
    "Mozilla/5.0 (QtEmbedded; U; Linux; C) "
    "AppleWebKit/533.3 MAG200 stbapp ver: 2 rev: 250 Safari/533.3"
)

MAG_XUA = "Model: MAG254; Link: Ethernet,WiFi"

MAG_REFERER = "http://nxtbox.uk:80/c/"

MAG_COOKIE = (
    "mac=00:1A:79:B6:58:BC; "
    "stb_lang=en; timezone=Europe%2FBerlin"
)

CHUNK_SIZE = 256 * 1024

# SINIRSIZ YENİDEN DENEME
MAX_RETRIES = None

# BÜTÜN BEKLEMELER SABİT 5 SANİYE
RETRY_DELAY = 5

# 3 ARDIŞIK 462 SONRASI CREATE_LINK YENİLE
REFRESH_AFTER_462 = 3


# =========================================================
# GLOBAL DURUM
# =========================================================

TOKEN = None

TOKEN_LOCK = threading.Lock()

SESSIONS = {}

SESSION_LOCK = threading.Lock()


# =========================================================
# LOG
# =========================================================

def log(message):
    print(
        "[" + time.strftime("%H:%M:%S") + "] " + str(message),
        flush=True
    )


# =========================================================
# MAG HEADERS
# =========================================================

def mag_headers(token=None):

    headers = {
        "User-Agent": MAG_UA,
        "X-User-Agent": MAG_XUA,
        "Referer": MAG_REFERER,
        "Cookie": MAG_COOKIE,
        "Accept": "*/*",
        "Connection": "keep-alive",
    }

    if token:
        headers["Authorization"] = "Bearer " + token

    return headers


# =========================================================
# MAG REQUEST
# =========================================================

def mag_request(params, use_token=True):

    params = dict(params)

    params["JsHttpRequest"] = "1-xml"

    url = (
        MAG_HOST
        + "/portal.php?"
        + urllib.parse.urlencode(params)
    )

    request = urllib.request.Request(
        url,
        headers=mag_headers(TOKEN if use_token else None)
    )

    with urllib.request.urlopen(request, timeout=30) as response:

        return json.loads(
            response.read().decode("utf-8", "replace")
        )


# =========================================================
# HANDSHAKE
# =========================================================

def handshake(force=False):

    global TOKEN

    with TOKEN_LOCK:

        if TOKEN and not force:
            return TOKEN

        result = mag_request(
            {
                "type": "stb",
                "action": "handshake",
                "token": "",
            },
            use_token=False
        )

        token = result.get("js", {}).get("token")

        if not token:
            raise RuntimeError("MAG handshake başarısız")

        TOKEN = token

        log("MAG HANDSHAKE BAŞARILI")

        return TOKEN


def ensure_handshake():

    if not TOKEN:
        handshake()


# =========================================================
# KATEGORİLER
# =========================================================

def get_categories():

    ensure_handshake()

    result = mag_request({
        "type": "vod",
        "action": "get_categories",
    })

    js = result.get("js", {})

    if isinstance(js, dict):
        return js.get("data", [])

    return js if isinstance(js, list) else []


# =========================================================
# FİLMLER
# =========================================================

def get_movies(category="*", page=1):

    ensure_handshake()

    result = mag_request({
        "type": "vod",
        "action": "get_ordered_list",
        "category": category,
        "p": page,
    })

    js = result.get("js", {})

    if not isinstance(js, dict):

        return {
            "data": [],
            "total_items": 0,
            "max_page_items": 14,
        }

    return {
        "data": js.get("data", []),
        "total_items": js.get("total_items", 0),
        "max_page_items": js.get("max_page_items", 14),
    }


# =========================================================
# DİNAMİK CREATE LINK
# =========================================================

def create_play_link(cmd):

    ensure_handshake()

    result = mag_request({
        "type": "vod",
        "action": "create_link",
        "cmd": cmd,
        "series": "",
        "forced_storage": "",
        "disable_ad": "0",
    })

    js = result.get("js", {})

    if not isinstance(js, dict):
        raise RuntimeError("create_link geçersiz yanıt")

    if js.get("error"):
        raise RuntimeError(str(js["error"]))

    match = re.search(
        r"https?://[^\s]+",
        js.get("cmd", "")
    )

    if not match:
        raise RuntimeError("Dinamik yayın URL'si bulunamadı")

    return match.group(0).strip()


# =========================================================
# OTURUM BAĞLANTISI YENİLEME
# =========================================================

def refresh_session_link(sid):

    with SESSION_LOCK:

        session = SESSIONS.get(sid)

        if not session:
            raise RuntimeError("Oturum bulunamadı")

        cmd = session["cmd"]

    new_url = create_play_link(cmd)

    with SESSION_LOCK:

        if sid not in SESSIONS:
            raise RuntimeError("Oynatma oturumu kapandı")

        SESSIONS[sid]["url"] = new_url

    log("YENİ DİNAMİK CREATE_LINK ALINDI")

    return new_url


# =========================================================
# CONTENT RANGE
# =========================================================

def parse_content_range(value):

    if not value:
        return None

    match = re.match(
        r"bytes\s+(\d+)-(\d+)/(\d+|\*)",
        value.strip(),
        re.I
    )

    if not match:
        return None

    return (
        int(match.group(1)),
        int(match.group(2)),
        None if match.group(3) == "*" else int(match.group(3))
    )


# =========================================================
# UPSTREAM BAĞLANTISI
# =========================================================

def open_upstream(url, start, end=None):

    headers = mag_headers()

    if end is None:
        headers["Range"] = f"bytes={start}-"
    else:
        headers["Range"] = f"bytes={start}-{end}"

    request = urllib.request.Request(
        url,
        headers=headers,
        method="GET"
    )

    try:

        return urllib.request.urlopen(
            request,
            timeout=45
        )

    except urllib.error.HTTPError as error:

        return error


# =========================================================
# HTML PORTAL
# =========================================================

HTML = r"""
<!DOCTYPE html>
<html lang="tr">

<head>

<meta charset="UTF-8">

<meta name="viewport"
content="width=device-width,initial-scale=1">

<title>Nxtbox Film Portalı</title>

<style>

*{
box-sizing:border-box
}

body{
margin:0;
background:#10131b;
color:white;
font-family:Arial
}

header{
padding:16px;
background:#191f2c;
position:sticky;
top:0;
z-index:10
}

h2{
margin:0 0 12px
}

.controls{
display:flex;
gap:8px;
flex-wrap:wrap
}

select,input,button{
padding:12px;
border:0;
border-radius:8px;
font-size:15px
}

select,input{
background:#252d3d;
color:white
}

button{
background:#e50914;
color:white;
font-weight:bold
}

select{
flex:1;
min-width:160px
}

input{
flex:2;
min-width:150px
}

#status{
padding:12px;
color:#b7c4da
}

#movies{
display:grid;
grid-template-columns:repeat(auto-fill,minmax(155px,1fr));
gap:10px;
padding:12px
}

.movie{
background:#202838;
border-radius:9px;
padding:14px;
min-height:80px;
overflow-wrap:anywhere;
cursor:pointer
}

.movie:hover{
background:#35445e
}

#pagination{
display:flex;
justify-content:center;
gap:15px;
padding:20px
}

#playerbox{
display:none;
padding:12px;
background:#080a0e
}

video{
width:100%;
max-height:75vh;
background:black
}

</style>

</head>

<body>

<header>

<h2>Nxtbox Film Portalı</h2>

<div class="controls">

<select id="category"></select>

<input
id="search"
placeholder="Film ara..."
>

<button onclick="loadMovies(1)">
Yenile
</button>

</div>

</header>

<div id="status">
Yükleniyor...
</div>

<div id="movies"></div>

<div id="pagination">

<button onclick="changePage(-1)">
Önceki
</button>

<span id="page">1</span>

<button onclick="changePage(1)">
Sonraki
</button>

</div>

<div id="playerbox">

<video id="video" controls playsinline></video>

<button onclick="closePlayer()">
Oynatıcıyı kapat
</button>

</div>

<script>

let currentPage=1;
let allMovies=[];

const category=document.getElementById("category");
const movies=document.getElementById("movies");
const statusBox=document.getElementById("status");
const video=document.getElementById("video");


async function api(url,options){

    const response=await fetch(url,options);

    const data=await response.json();

    if(!response.ok){
        throw new Error(data.error||"İstek başarısız");
    }

    return data;
}


async function loadCategories(){

    try{

        const result=await api("/api/categories");

        category.innerHTML="";

        const all=document.createElement("option");

        all.value="*";
        all.textContent="Bütün Kategoriler";

        category.appendChild(all);

        for(const item of result){

            const option=document.createElement("option");

            option.value=item.id;

            option.textContent=
                item.title||
                item.name||
                ("Kategori "+item.id);

            category.appendChild(option);
        }

        category.onchange=()=>loadMovies(1);

        await loadMovies(1);

    }catch(e){

        statusBox.textContent="Kategori hatası: "+e.message;
    }
}


async function loadMovies(page){

    currentPage=page;

    statusBox.textContent="Filmler yükleniyor...";

    movies.innerHTML="";

    try{

        const result=await api(
            "/api/movies?category="+
            encodeURIComponent(category.value||"*")+
            "&page="+page
        );

        allMovies=result.data||[];

        renderMovies();

        document.getElementById("page").textContent=page;

        statusBox.textContent=
            "Toplam film: "+(result.total_items||0)+
            " | Bu sayfada: "+allMovies.length;

    }catch(e){

        statusBox.textContent="Film listesi hatası: "+e.message;
    }
}


function renderMovies(){

    const query=document
        .getElementById("search")
        .value
        .toLocaleLowerCase("tr");

    movies.innerHTML="";

    for(const movie of allMovies){

        if(
            !(movie.name||"")
            .toLocaleLowerCase("tr")
            .includes(query)
        ){
            continue;
        }

        const card=document.createElement("div");

        card.className="movie";

        card.textContent=movie.name||"İsimsiz film";

        card.onclick=()=>playMovie(movie);

        movies.appendChild(card);
    }
}


document
.getElementById("search")
.addEventListener("input",renderMovies);


async function playMovie(movie){

    if(!movie.cmd){
        return alert("Film cmd bilgisi bulunamadı");
    }

    closePlayer();

    statusBox.textContent="Dinamik yayın bağlantısı alınıyor...";

    try{

        const result=await api("/api/play",{

            method:"POST",

            headers:{
                "Content-Type":"application/json"
            },

            body:JSON.stringify({
                cmd:movie.cmd,
                name:movie.name
            })
        });

        video.src=result.url;

        document.getElementById("playerbox").style.display="block";

        statusBox.textContent="Oynatılıyor: "+movie.name;

        await video.play();

    }catch(e){

        statusBox.textContent="Oynatma hatası: "+e.message;
    }
}


function closePlayer(){

    video.pause();

    video.removeAttribute("src");

    video.load();

    document.getElementById("playerbox").style.display="none";
}


function changePage(direction){

    const next=currentPage+direction;

    if(next>0){
        loadMovies(next);
    }
}


loadCategories();

</script>

</body>
</html>
"""


# =========================================================
# HTTP HANDLER
# =========================================================

class Handler(BaseHTTPRequestHandler):

    protocol_version = "HTTP/1.1"


    def log_message(self, fmt, *args):

        log(fmt % args)


    # -----------------------------------------------------
    # JSON RESPONSE
    # -----------------------------------------------------

    def send_json(self, data, status=200):

        raw=json.dumps(
            data,
            ensure_ascii=False
        ).encode("utf-8")

        self.send_response(status)

        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )

        self.send_header(
            "Content-Length",
            str(len(raw))
        )

        self.send_header(
            "Cache-Control",
            "no-store"
        )

        self.end_headers()

        self.wfile.write(raw)


    # -----------------------------------------------------
    # GET
    # -----------------------------------------------------

    def do_GET(self):

        parsed=urllib.parse.urlparse(self.path)

        path=parsed.path


        if path=="/":

            raw=HTML.encode("utf-8")

            self.send_response(200)

            self.send_header(
                "Content-Type",
                "text/html; charset=utf-8"
            )

            self.send_header(
                "Content-Length",
                str(len(raw))
            )

            self.end_headers()

            self.wfile.write(raw)

            return


        if path=="/api/categories":

            try:

                self.send_json(get_categories())

            except Exception as e:

                self.send_json(
                    {"error":str(e)},
                    500
                )

            return


        if path=="/api/movies":

            params=urllib.parse.parse_qs(parsed.query)

            cat=params.get("category",["*"])[0]

            try:

                page=int(params.get("page",["1"])[0])

                if page < 1:
                    raise ValueError("Sayfa numarası geçersiz")

                self.send_json(
                    get_movies(cat,page)
                )

            except Exception as e:

                self.send_json(
                    {"error":str(e)},
                    500
                )

            return


        if path.startswith("/stream/"):

            self.proxy_stream(path.split("/",2)[2])

            return


        self.send_json(
            {"error":"Bulunamadı"},
            404
        )


    # -----------------------------------------------------
    # POST
    # -----------------------------------------------------

    def do_POST(self):

        if self.path!="/api/play":

            self.send_json(
                {"error":"Bulunamadı"},
                404
            )

            return


        try:

            length=int(
                self.headers.get("Content-Length","0")
            )

            if length <= 0 or length > 1024 * 1024:
                self.send_json(
                    {"error":"Geçersiz istek boyutu"},
                    400
                )
                return

            payload=json.loads(
                self.rfile.read(length).decode("utf-8")
            )

            cmd=payload.get("cmd")

            name=payload.get(
                "name",
                "Bilinmeyen film"
            )

            if not cmd:

                self.send_json(
                    {"error":"cmd eksik"},
                    400
                )

                return


            log("FILM SEÇİLDİ: "+str(name))

            url=create_play_link(cmd)

            sid=uuid.uuid4().hex


            with SESSION_LOCK:

                SESSIONS[sid]={

                    "url":url,

                    "cmd":cmd,

                    "name":name,

                    "created":time.time(),

                }


            log("YENİ OYNATMA OTURUMU: "+sid[:8])

            self.send_json({

                "url":"/stream/"+sid,

                "session":sid

            })


        except Exception as e:

            log("PLAY HATASI: "+str(e))

            self.send_json(
                {"error":str(e)},
                500
            )


    # -----------------------------------------------------
    # BYTE STREAM PROXY
    # -----------------------------------------------------

    def proxy_stream(self,sid):

        with SESSION_LOCK:

            session=SESSIONS.get(sid)


        if not session:

            self.send_json(
                {"error":"Oturum bulunamadı"},
                404
            )

            return


        range_header=self.headers.get("Range")

        start=0

        requested_end=None


        if range_header:

            match=re.fullmatch(
                r"bytes=(\d+)-(\d*)",
                range_header.strip()
            )

            if not match:

                self.send_json(
                    {"error":"Geçersiz Range"},
                    416
                )

                return


            start=int(match.group(1))

            if match.group(2):
                requested_end=int(match.group(2))


        log(
            "CHROME RANGE: "+
            (range_header or "Range yok")
        )


        current=start

        total=None

        end=requested_end

        transferred=0

        retries=0

        consecutive_462=0

        response_started=False

        upstream=None

        response_status=None

        outgoing_length=None


        try:

            while True:

                # OTURUM HALA VAR MI?

                with SESSION_LOCK:

                    if sid not in SESSIONS:
                        raise RuntimeError("Oynatma oturumu kapandı")

                    current_url=SESSIONS[sid]["url"]


                # UPSTREAM BAĞLANTISI

                try:

                    upstream=open_upstream(
                        current_url,
                        current,
                        end
                    )

                except Exception as e:

                    retries+=1

                    log(
                        "BAĞLANTI HATASI: "+
                        str(e)+
                        " | DENEME: "+
                        str(retries)
                    )

                    time.sleep(RETRY_DELAY)

                    continue


                status=upstream.getcode()

                headers=upstream.headers


                log("UPSTREAM HTTP: "+str(status))


                # =========================================
                # HTTP 462
                # =========================================

                if status==462:

                    try:

                        error_body=upstream.read(2048)

                        log(
                            "462 YANITI: "+
                            error_body.decode(
                                "utf-8",
                                "replace"
                            )[:1000]
                        )

                    except Exception:
                        pass


                    upstream.close()

                    upstream=None

                    retries+=1

                    consecutive_462+=1


                    if consecutive_462>=REFRESH_AFTER_462:

                        log(
                            "462 TEKRARLANDI: "
                            "YENİ CREATE_LINK ALINIYOR"
                        )

                        try:

                            refresh_session_link(sid)

                            log("CREATE_LINK YENİLEME BAŞARILI")

                        except Exception as e:

                            log(
                                "CREATE_LINK YENİLEME HATASI: "+
                                str(e)
                            )

                        consecutive_462=0


                    log(
                        "5 SANİYE BEKLEME | BYTE: "+
                        str(current)+
                        " | DENEME: "+
                        str(retries)
                    )

                    time.sleep(RETRY_DELAY)

                    continue


                # =========================================
                # DİĞER HTTP HATALARI
                # =========================================

                if status not in (200,206):

                    try:

                        body=upstream.read(1024)

                    except Exception:

                        body=b""


                    log(
                        "UPSTREAM HATASI HTTP "+
                        str(status)+
                        ": "+
                        body.decode(
                            "utf-8",
                            "replace"
                        )[:500]
                    )


                    upstream.close()

                    upstream=None

                    retries+=1

                    log("5 SANİYE SONRA YENİDEN DENENECEK")

                    time.sleep(RETRY_DELAY)

                    continue


                # =========================================
                # CONTENT RANGE
                # =========================================

                cr=parse_content_range(
                    headers.get("Content-Range")
                )


                if status==206:

                    if not cr:

                        raise RuntimeError(
                            "206 yanıtında Content-Range yok"
                        )


                    upstream_start,upstream_end,upstream_total=cr


                    if upstream_start!=current:

                        raise RuntimeError(
                            "Yanlış byte başlangıcı: "+
                            str(upstream_start)+
                            " beklenen "+
                            str(current)
                        )


                    if upstream_total is not None:

                        total=upstream_total


                    if end is None and total is not None:

                        end=total-1


                else:

                    if current!=0:

                        raise RuntimeError(
                            "Sunucu Range isteğini yok saydı"
                        )


                    content_length=headers.get(
                        "Content-Length"
                    )

                    if content_length:

                        total=int(content_length)

                        end=total-1


                # =========================================
                # CONTENT LENGTH
                # =========================================

                content_length=headers.get(
                    "Content-Length"
                )

                expected_part=(
                    int(content_length)
                    if content_length
                    else None
                )


                # =========================================
                # İLK HTTP RESPONSE
                # =========================================

                if not response_started:

                    response_status=status

                    if status==206:

                        if total is not None:

                            client_end=(
                                min(requested_end,total-1)
                                if requested_end is not None
                                else total-1
                            )

                            outgoing_length=client_end-start+1

                        else:

                            client_end=upstream_end

                            outgoing_length=None


                    else:

                        client_end=end

                        outgoing_length=(
                            total-start
                            if total is not None
                            else expected_part
                        )


                    self.send_response(status)

                    self.send_header(
                        "Content-Type",
                        headers.get(
                            "Content-Type",
                            "application/octet-stream"
                        )
                    )

                    self.send_header(
                        "Accept-Ranges",
                        "bytes"
                    )

                    self.send_header(
                        "Cache-Control",
                        "no-store"
                    )


                    if status==206:

                        self.send_header(
                            "Content-Range",
                            (
                                f"bytes {start}-{client_end}/{total}"
                                if total is not None
                                else f"bytes {start}-{client_end}/*"
                            )
                        )


                    if outgoing_length is not None:

                        self.send_header(
                            "Content-Length",
                            str(outgoing_length)
                        )

                    else:

                        self.send_header(
                            "Connection",
                            "close"
                        )


                    self.end_headers()

                    response_started=True


                # =========================================
                # BYTE AKTARIMI
                # =========================================

                part_bytes=0

                consecutive_462=0


                while True:

                    chunk=upstream.read(CHUNK_SIZE)

                    if not chunk:
                        break


                    self.wfile.write(chunk)

                    self.wfile.flush()


                    count=len(chunk)

                    current+=count

                    transferred+=count

                    part_bytes+=count


                upstream.close()

                upstream=None


                log(
                    "BYTE DURUMU: "+
                    str(current)+
                    " | BU BAĞLANTIDA: "+
                    str(part_bytes)+
                    " | TOPLAM AKTARILAN: "+
                    str(transferred)
                )


                # =========================================
                # İSTENEN RANGE TAMAMLANDI
                # =========================================

                if end is not None and current>end:

                    log("İSTENEN RANGE TAMAMLANDI")

                    break


                # =========================================
                # DOSYA TAMAMLANDI
                # =========================================

                if total is not None and current>=total:

                    log("DOSYA TAMAMLANDI")

                    break


                # =========================================
                # ERKEN KESİLME KONTROLÜ
                # =========================================

                if (
                    expected_part is not None
                    and part_bytes<expected_part
                ):

                    retries+=1

                    log(
                        "ERKEN KESİLME: "+
                        str(current)+
                        " BYTE KONUMUNDAN DEVAM"
                    )

                    time.sleep(RETRY_DELAY)

                    continue


                # =========================================
                # BİLİNMEYEN TOPLAM BOYUT
                # =========================================

                if total is None:

                    log("UPSTREAM AKTARIMI SONA ERDİ")

                    break


                if current>=total:

                    break


                # =========================================
                # DEVAM ET
                # =========================================

                retries+=1

                log(
                    "AKTARIM TAMAMLANMADI: "+
                    str(current)+
                    " BYTE KONUMUNDAN DEVAM"
                )

                time.sleep(RETRY_DELAY)


        except (BrokenPipeError,ConnectionResetError):

            log("CHROME BAĞLANTISI KAPANDI")


        except Exception as e:

            log("PROXY HATASI: "+str(e))


        finally:

            if upstream:

                try:
                    upstream.close()
                except Exception:
                    pass


            log(
                "İSTEK SONU | "+
                str(transferred)+
                " BYTE AKTARILDI"
            )


# =========================================================
# SUNUCU BAŞLAT
# =========================================================

def main():

    try:

        handshake()

    except Exception as e:

        log(
            "HANDSHAKE İLK DENEME HATASI: "+
            str(e)
        )


    server=ThreadingHTTPServer(
        (HOST,PORT),
        Handler
    )

    server.daemon_threads=True


    log("================================")

    log("MAG FILM PORTALI BAŞLATILDI")

    log(f"http://{HOST}:{PORT}")

    log("SINIRSIZ YENİDEN DENEME AKTİF")

    log("SABİT 5 SANİYE BEKLEME AKTİF")

    log("462 OTOMATİK CREATE_LINK YENİLEME AKTİF")

    log("BYTE KALDIĞI YERDEN DEVAM AKTİF")

    log("================================")


    try:

        server.serve_forever()

    except KeyboardInterrupt:

        log("SUNUCU DURDURULDU")

    finally:

        server.server_close()


if __name__=="__main__":

    main()
