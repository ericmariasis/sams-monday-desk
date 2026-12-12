"""Serve the shared private entrance and route each judge to their IRIS warehouse."""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


LANDING="""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Hilltop shift invitation</title>
<style>body{font:1.06rem/1.55 system-ui,sans-serif;color:#213328;background:#f8f5ec;max-width:38rem;margin:12vh auto;padding:0 1.4rem}
h1{font:2.5rem/1.15 Georgia,serif}button,input{padding:.7rem 1rem;border-radius:4px;font:inherit}
input{display:block;max-width:100%;box-sizing:border-box;margin:.3rem 0 .8rem;border:1px solid #647069}
button{background:#29513d;color:white;border:0;cursor:pointer}
:focus-visible{outline:3px solid #805915;outline-offset:3px}small{letter-spacing:.09em}</style>
<main><small>CRUNCHCO DISTRIBUTION · PRIVATE REVIEW</small><h1>Take the Hilltop shift</h1>
<p>Hilltop’s December 19 order is one peppermint bark pack short. Open your own ticket, record the crew’s count, and choose which pack to pick.</p>
<p>Use your private invitation once. To return to your saved shift, open this same address in the same browser profile.</p>
<form><label for="invitation">Invitation code</label><input id="invitation" type="password" maxlength="43" required autocomplete="off" autocapitalize="off" spellcheck="false">
<button id="accept">Open my Hilltop ticket</button></form><p role="status" aria-live="polite"></p></main>
<script>
const button=document.querySelector('button'), statusLine=document.querySelector('[role=status]'), input=document.querySelector('input');
function readInvitation(){if(location.hash){input.value=location.hash.slice(1);history.replaceState(null,'','/invite')}}
window.addEventListener('hashchange',readInvitation);readInvitation();
document.querySelector('form').onsubmit=async(event)=>{event.preventDefault();button.disabled=true;statusLine.textContent='Opening your warehouse…';
try{const r=await fetch('/redeem',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:input.value.trim()})});
if(r.ok){location.replace('/ticket');return}const data=await r.json();statusLine.textContent=data.error;button.disabled=false}
catch(e){statusLine.textContent='Could not reach your warehouse. Try again.';button.disabled=false}};
</script></html>""".encode("utf8")
TOKEN=re.compile(r"[A-Za-z0-9_-]{43}\Z")
ISSUE=re.compile(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}\Z")
ORDER_ID=r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
DISPATCH_PATH=re.compile(rf"/dispatch/{ORDER_ID}(?:\?from=(?:hilltop|lookup))?")
DASHBOARD_PATH=re.compile(rf"/dispatch/{ORDER_ID}/dashboard(?:/a3)?(?:\?from=(?:hilltop|lookup))?")
STORE_TICKET_PATH=re.compile(rf"/store-tickets(?:/{ORDER_ID}|\?[A-Za-z0-9%&=._~+*-]{{0,1500}})?")
ORDER="3760cbee-dbec-426d-b4cf-cfc5b3079987"


class Denied(Exception):
    def __init__(self,status,msg):
        super().__init__(msg)
        self.status=status


def digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


class Sessions:
    def __init__(self,config,path,clock=time.time):
        self.config,self.path,self.clock=config,path,clock
        self.locks={seat:threading.Lock() for seat in config["grants"]}
        if not self.locks or any(not re.fullmatch(r"HCJ[0-9]{2}", seat) for seat in self.locks):
            raise ValueError("Invalid invitation configuration.")
        with closing(self.db()) as db,db:
            db.execute("CREATE TABLE IF NOT EXISTS installation (id INTEGER PRIMARY KEY CHECK (id=1), fingerprint TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS grants (seat TEXT PRIMARY KEY, code_hash TEXT UNIQUE NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS attempts (seat TEXT PRIMARY KEY, cookie_hash TEXT UNIQUE NOT NULL, issue TEXT UNIQUE NOT NULL, expires INTEGER NOT NULL)")
            signature=digest(config["deployment"])
            db.execute("INSERT OR IGNORE INTO installation VALUES (1,?)",(signature,))
            if db.execute("SELECT fingerprint FROM installation WHERE id=1").fetchone()!=(signature,):
                raise ValueError("The persistent invitation store belongs to a different deployment.")
            existing=dict(db.execute("SELECT seat, code_hash FROM grants"))
            if any(config["grants"].get(seat)!=code_hash for seat,code_hash in existing.items()):
                raise ValueError("Keep the original invitation order when adding new warehouses.")
            db.executemany("INSERT OR IGNORE INTO grants VALUES (?,?)",config["grants"].items())

    def db(self):
        return sqlite3.connect(self.path,timeout=3)

    def get(self,token):
        if (not isinstance(token,str) or not TOKEN.fullmatch(token) or self.clock()>=self.config["expires"]):
            return None
        with closing(self.db()) as db:
            return db.execute("SELECT seat,issue FROM attempts WHERE cookie_hash=? AND expires>?",
                              (digest(token),int(self.clock()))).fetchone()

    def redeem(self,code,fresh,cookie=None):
        message="This invitation is invalid, expired, or already used. Ask your host for a fresh invitation."
        if not isinstance(code,str) or not TOKEN.fullmatch(code) or self.clock()>=self.config["expires"]:
            raise Denied(403,message)
        hashed=digest(code)
        seats=[s for s,v in self.config["grants"].items() if hmac.compare_digest(hashed,v)]
        if len(seats)!=1: raise Denied(403,message)
        if self.get(cookie): raise Denied(409,"This browser already has an active ticket. Reopen it at the home address.")
        seat=seats[0]
        with self.locks[seat],closing(self.db()) as db:
            if db.execute("SELECT 1 FROM attempts WHERE seat=?",(seat,)).fetchone(): raise Denied(403,message)
            issue=fresh(seat)
            token=secrets.token_urlsafe(32)
            try:
                with db: db.execute("INSERT INTO attempts VALUES(?,?,?,?)",(seat,digest(token),issue,self.config["expires"]))
            except sqlite3.IntegrityError:
                raise Denied(409,"A fresh, separate warehouse could not be reserved. Contact your host.") from None
            return token


def upstream(seat,method,path,raw=None,match=None,*,host,port):
    if not re.fullmatch(r"HCJ[0-9]{2}",seat) or host!="127.0.0.1":
        raise ValueError("Private warehouse backends must use loopback.")
    headers={"Host":f"{host}:{port}","Origin":f"http://{host}:{port}","Sec-Fetch-Site":"same-origin"}
    if raw is not None: headers["Content-Type"]="application/json"
    if match: headers["If-Match"]=match
    conn=HTTPConnection(host,port,timeout=45)
    try:
        conn.request(method,path,body=raw,headers=headers)
        res=conn.getresponse()
        body=res.read(250001)
        if len(body)>250000: raise ValueError()
        return res.status,body
    except (OSError,HTTPException,ValueError):
        raise Denied(503,"The warehouse is unavailable. Try again or contact your host.") from None
    finally:
        conn.close()


def view(status,body):
    try:
        if status!=200: raise ValueError()
        data=json.loads(body)
        s=data["state"]
        if data["phase"]!="ready" or not ISSUE.fullmatch(s["issueUid"]): raise ValueError()
    except (TypeError,ValueError,KeyError):
        raise Denied(503,"The warehouse has not opened its ticket yet. Try again.") from None
    return s


def hosted_ticket(body):
    # Compose serves the same template to every local browser. Only the gateway
    # knows this HTML is going to an authenticated, warehouse-bound invitation.
    marker=b'<body data-warehouse="compose" data-ticket-version="2">'
    if body.count(marker)!=1:
        raise Denied(503,"Your host needs to update the private ticket. Contact your host.")
    body = body.replace(marker,b'<body data-warehouse="hosted" data-ticket-version="2">',1)
    if b"function addDispatchLink(" in body:
        # The ZIP enables dated dispatch links in Compose. This gateway provides
        # the same authenticated GET route for both its ticket and its return link.
        for local, hosted in (
            (b"if(mode!=='compose'||!state)return;", b"if(!state)return;"),
            (b"if(mode==='compose')addDispatchLink(after,", b"if(hosted)addDispatchLink(after,"),
            (b"if(mode==='compose')addDispatchLink(primaryDispatch,", b"if(hosted)addDispatchLink(primaryDispatch,"),
        ):
            if body.count(local) != 1:
                raise Denied(503, "Your host needs to update the private dispatch links. Contact your host.")
            body = body.replace(local, hosted, 1)
    return body


class Gateway(BaseHTTPRequestHandler):
    server_version="Hilltop"
    sys_version=""
    def log_message(self,*unused): pass
    def send(self,status,data,ctype,cookie=None):
        self.send_response(status)
        form_target = "'self'" if self.path.partition("?")[0] in ("/store-tickets","/invite") else "'none'"
        for k,v in (("Content-Type",ctype+"; charset=utf-8"),("Content-Length",str(len(data))),
             ("Cache-Control","private, no-store"),("X-Robots-Tag","noindex, nofollow, noarchive"),
             ("Referrer-Policy","no-referrer"),("X-Content-Type-Options","nosniff"),
             ("Content-Security-Policy",f"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action {form_target}")):
            self.send_header(k,v)
        if self.server.secure:
            self.send_header("Strict-Transport-Security","max-age=86400")
        if cookie:
            ttl=max(0,self.server.sessions.config["expires"]-int(time.time()))
            self.send_header("Set-Cookie",f"{self.server.cookie}={cookie}; Path=/; HttpOnly; SameSite=Strict; Max-Age={ttl}"+("; Secure" if self.server.secure else ""))
        self.end_headers()
        self.wfile.write(data)

    def reply(self,status,d,cookie=None):
        self.send(status,json.dumps(d,ensure_ascii=True).encode(),"application/json",cookie)

    def reopen(self):
        self.send_response(303)
        self.send_header("Location","/ticket")
        self.send_header("Cache-Control","private, no-store")
        self.send_header("Content-Length","0")
        self.end_headers()

    def dispatch(self,write=False):
        try:
            s=self.server
            if self.headers.get_all("Host")!=[s.authority]: raise Denied(403,"Use your private judge address.")
            routes={"/api/report","/api/pack","/redeem"} if write else {"/","/ticket","/invite","/healthz","/api/state"}
            dispatch_record = not write and DISPATCH_PATH.fullmatch(self.path)
            store_ticket = not write and STORE_TICKET_PATH.fullmatch(self.path)
            dashboard = not write and DASHBOARD_PATH.fullmatch(self.path)
            if self.path not in routes and not (dispatch_record or store_ticket or dashboard): raise Denied(403,"This route is private.")
            if write:
                if self.headers.get_all("Origin")!=[s.origin] or self.headers.get("Sec-Fetch-Site","same-origin")!="same-origin":
                    raise Denied(403,"Open the ticket in its original browser before saving.")
                lengths=self.headers.get_all("Content-Length") or []
                if (self.headers.get_content_type()!="application/json" or "Transfer-Encoding" in self.headers
                        or len(lengths)!=1 or not re.fullmatch(r"[1-9][0-9]{0,2}",lengths[0]) or int(lengths[0])>512):
                    raise Denied(400,"Invalid request format.")
                data=self.rfile.read(int(lengths[0]))
                try:
                    obj=json.loads(data)
                    if type(obj) is not dict: raise ValueError()
                except (ValueError,UnicodeError): raise Denied(400,"Invalid request body.") from None
            if self.path=="/healthz": return self.reply(200,{"status":"ready"})
            jar=SimpleCookie()
            try: jar.load(self.headers.get("Cookie",""))
            except CookieError: raise Denied(401,"Open your private invitation again.") from None
            token=jar[s.cookie].value if s.cookie in jar else None
            if self.path=="/invite":
                return self.reopen() if s.sessions.get(token) else self.send(200,LANDING,"text/html")
            if self.path=="/redeem":
                if set(obj)!={"code"}: raise Denied(400,"Invalid invitation request.")
                new=s.sessions.redeem(obj["code"],s.fresh,token)
                return self.reply(200,{"ready":True},new)
            auth=s.sessions.get(token)
            if not auth: raise Denied(401,"To return to your shift, use the browser profile where you accepted the invitation. To start a new shift, open an unused invitation. Contact your host if you need a new link.")
            seat,issue=auth
            if dispatch_record or store_ticket or dashboard:
                # These HTML pages belong to the warehouse bound to this invitation.
                if dashboard:
                    # The dashboard checks this issue against the same native read used for its gauges and handoff.
                    status, body = s.upstream(seat, "GET", self.path, None, issue)
                    if status == 409:
                        raise Denied(409, "Your warehouse was replaced. Contact your host.")
                else:
                    current = view(*s.upstream(seat, "GET", "/api/state"))
                    if current["issueUid"] != issue:
                        raise Denied(409, "Your warehouse was replaced. Contact your host.")
                    status, body = s.upstream(seat, "GET", self.path)
                if status == 400 and store_ticket:
                    raise Denied(400, "Use a store name and a valid ship date.")
                if status == 404:
                    raise Denied(404, "This order has no dated ticket in this shift.")
                if status in (200, 503) and body.startswith(b"<!doctype html>"):
                    return self.send(status, body, "text/html")
                raise Denied(503, "The warehouse could not open this record. Reload the ticket to try again.")
            if self.path in ("/","/ticket"):
                status,body=s.upstream(seat,"GET","/")
                if status!=200: raise Denied(503,"Your ticket is unavailable. Contact your host.")
                return self.send(200,hosted_ticket(body),"text/html")
            match=self.headers.get("If-Match")
            if write and (self.headers.get_all("If-Match")!=[issue] or match!=issue):
                raise Denied(409,"This page belongs to a different inspection. Reload your ticket.")
            status,body=s.upstream(seat,"POST" if write else "GET",self.path,data if write else None,issue if write else None)
            if status==200:
                if view(status,body)["issueUid"]!=issue: raise Denied(409,"Your warehouse was replaced. Contact your host.")
            elif status not in (400,403,404,409,415): raise Denied(503,"The warehouse could not return this ticket. Try again.")
            return self.send(status,body,"application/json")
        except Denied as e:
            self.reply(e.status,{"error":str(e)})
        except (BrokenPipeError,ConnectionResetError,socket_timeout):
            pass
        except Exception:
            self.reply(503,{"error":"The private host is unavailable. Contact your host."})
    def do_GET(self): self.dispatch()
    def do_POST(self): self.dispatch(True)


from socket import timeout as socket_timeout


class Server(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,address,configuration,sessions,transport=upstream):
        origin=configuration["origin"]
        url=urlsplit(origin)
        if (url.scheme not in ("http","https") or not url.hostname or url.username or url.password
           or url.netloc!=url.netloc.lower() or origin!=url.scheme+"://"+url.netloc
           or (url.scheme=="http" and url.hostname not in ("localhost","127.0.0.1","::1"))):
            raise ValueError("Invalid canonical judge origin.")
        self.sessions,self.upstream=sessions,transport
        self.origin,self.authority,self.secure=origin,url.netloc,url.scheme=="https"
        self.cookie=("__Host-" if self.secure else "")+"HilltopShift"+configuration["deployment"][:12]
        super().__init__(address,Gateway)
    def get_request(self):
        sock,addr=super().get_request()
        sock.settimeout(20)
        return sock,addr
    def handle_error(self,*unused):
        # Never emit full request lines, headers, grant bodies or browser credentials.
        print("A private browser request could not be completed.",file=sys.stderr,flush=True)
    def fresh(self,seat):
        v=view(*self.upstream(seat,"GET","/api/state"))
        if (v.get("orderId")!=ORDER or v.get("shipDate")!="2026-12-19" or v.get("ready") is not False
                or v.get("shortBarkUnits")!=1 or v.get("heldUnits")!=1530 or v.get("availableUnits")!=0
                or v.get("history")!=[] or v.get("activeReport") is not None):
            raise Denied(503,"A fresh, untouched Hilltop ticket is not available. Contact your host.")
        return v["issueUid"]
