"""Serve one local practice shift using the IPM module installed in this SCO container."""
import argparse
import hmac
import secrets
from http.cookies import SimpleCookie, CookieError
import json
import re
import subprocess
import sys
import tempfile
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl
from uuid import UUID

if __package__:
    from .dashboard_page import dashboard_page
    from .dispatch_page import dispatch_page, unavailable
    from .store_ticket_page import dated_ticket_page, finder_page
    from .ticket_view import ticket_view
else:
    from dashboard_page import dashboard_page
    from dispatch_page import dispatch_page, unavailable
    from store_ticket_page import dated_ticket_page, finder_page
    from ticket_view import ticket_view


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


ORDER_ID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"


def search_filters(query):
    try:
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True, max_num_fields=2)
        filters = dict(pairs)
        if len(filters) != len(pairs) or filters.keys() - {"store", "date"}:
            raise ValueError
        store = filters.get("store", "").strip()
        day = filters.get("date", "")
        if len(store) > 100 or (day and date.fromisoformat(day).isoformat() != day):
            raise ValueError
        return store, day
    except ValueError:
        raise Problem(400, "Use a store name and a valid ship date.") from None


def session(expression):
    # Only fixed method names and validated case/report arguments reach this interface.
    proc = subprocess.run(["iris", "session", "IRIS", "-U", "SC"],
                          input='set answer='+expression+'\nwrite !,"TICKET|",answer,!\nhalt\n',
                          capture_output=True, text=True, timeout=35)
    values = [s[7:] for s in proc.stdout.splitlines() if s.startswith("TICKET|")]
    if proc.returncode or len(values) != 1 or not values[0]:
        raise Problem(503, "IRIS could not open the ticket. Reload to try again.")
    return values[0]


class Warehouse:
    def __init__(self, run=session):
        self.run = run
        self.lock = threading.RLock()
        raw = self.call("OpenShift()")
        self.issue = str(UUID(raw["issueUid"])).upper()

    def call(self, method):
        raw = json.loads(self.run("##class(CrunchCo.Hilltop)."+method))
        if not isinstance(raw,dict):
            raise Problem(503,"The native ticket is unavailable.")
        if "error" in raw:
            if raw["error"] == "unknown_store_order":
                raise Problem(404, "This order has no dated ticket in this shift.")
            message = {"quantity_does_not_match_report":"That quantity does not match the crew’s report. Nothing was saved.",
                       "count_required":"File the crew count before choosing a label.",
                       "label_already_saved":"Your first choice was recorded. Reload to reopen the comparison.",
                       "precaution_required":"Save the precautionary hold before entering the count.",
                       "stale_crew_report":"The count has already been filed. Reload the ticket."}.get(raw["error"])
            raise Problem(409,message or "IRIS could not accept this change. Reload the current ticket.")
        return raw

    def health(self):
        return self.run('$get(^CrunchCo.HilltopCase("issueUid"))').upper() == self.issue

    def store_tickets(self, order_id=None):
        # order_id comes only from the UUID route below. Store/date text never enters IRIS code.
        order_arg = ',"' + str(UUID(order_id)) + '"' if order_id else ''
        data = self.call(f'StoreTickets("{self.issue}"{order_arg})')
        if data.get("issueUid", "").upper() != self.issue:
            raise Problem(503, "IRIS returned a different warehouse shift.")
        if order_id and data["ticket"]["orderId"] != order_id:
            raise Problem(503, "IRIS returned a different store ticket.")
        return data["ticket"] if order_id else data["tickets"]

    def dated_ticket(self, order_id):
        # Keep the allocation and its report history together across this shift's local writers.
        if str(UUID(order_id)) != order_id:
            raise Problem(400, "Invalid order ID.")
        with self.lock:
            ticket = self.store_tickets(order_id)
            state = self.request("state")["state"]
        if ticket["orderId"] != order_id or state["issueUid"].upper() != self.issue:
            raise Problem(503, "The ticket and shift do not match.")
        try:
            record = self.call(f'Dispatch("{order_id}")')
        except (Problem, ValueError, OSError, subprocess.SubprocessError) as exc:
            # Preserve a verified allocation, but never turn a failed read into zero shipments.
            print("Dispatch lookup unavailable (" + type(exc).__name__ + ").", file=sys.stderr, flush=True)
            record = None
        return dated_ticket_page(ticket, state, record)

    def dispatch_record(self, order_id, primary, from_lookup=False):
        if from_lookup:
            row = self.store_tickets(order_id)
        else:
            state = self.request("state")["state"]
            rows = state.get("releaseImpact", {}).get("tickets", []) if state.get("packChoice") else []
            row = next((item for item in rows if item["orderId"] == order_id), None)
            if order_id == state["orderId"] and (primary or row is None):
                row, primary = self.store_tickets(order_id), True
            elif row is None or primary:
                raise Problem(404, "This order has no dated ticket in this shift.")
        record = self.call(f'Dispatch("{order_id}")')
        if record.get("orderId") != order_id or not isinstance(record.get("departures"), list):
            raise Problem(503, "IRIS could not verify the dispatch record.")
        return dispatch_page(row, record, primary, from_lookup)

    def dashboard(self, expected_issue=None):
        if expected_issue is not None and expected_issue != self.issue:
            raise Problem(409, "Your warehouse was replaced. Reopen your shift.")
        data = self.call(f'Dashboard("{self.issue}")')
        if (data.get("issueUid", "").upper() != self.issue
                or data.get("inspection", {}).get("issueUid", "").upper() != self.issue):
            raise Problem(503, "IRIS could not confirm the inspection for this warehouse.")
        return data

    def request(self, action, body=None, match=None, station=""):
        if action not in ("state","report","pack"):
            raise Problem(404,"Route unavailable.")
        if action != "state" and match != self.issue:
            raise Problem(409,"This page belongs to a different shift. Reload before saving.")
        with self.lock:
            if action=="report":
                if (type(body) is not dict or body.keys()!={"reportId","heldUnits"}
                        or body["reportId"] not in ("precaution","counted") or type(body["heldUnits"]) is not int
                        or not 0 <= body["heldUnits"] <= 9999999):
                    raise Problem(400,"Enter a whole number of packs for the current crew report.")
                if station and not re.fullmatch("[A-F0-9]{8}", station):
                    raise Problem(400, "Invalid practice desk.")
                at = f',"{station}"' if station else ""
                raw = self.call(f'Save("{self.issue}","{body["reportId"]}",{body["heldUnits"]}{at})')
            else:
                raw = self.call('State("'+self.issue+'")')
            if str(UUID(raw["issueUid"])).upper()!=self.issue:
                raise Problem(503,"The returned ticket belongs to another shift.")
            if action=="pack":
                if type(body) is not dict or body.keys()!={"bin"} or body["bin"] not in ("B01","B02"):
                    raise Problem(400,"Choose one of the two labels.")
                if raw["activeReport"]!="counted":
                    raise Problem(409,"File the crew count before choosing a label.")
                # Reconcile labels first. IRIS rechecks the issue and first choice under its case lock.
                ticket_view(raw,body["bin"])
                raw = self.call(f'ChoosePack("{self.issue}","{body["bin"]}")')
                if raw.get("issueUid","").upper()!=self.issue or raw.get("savedPackBin")!=body["bin"]:
                    raise Problem(503,"IRIS could not confirm your pack choice. Reopen your ticket.")
            chosen = raw.pop("savedPackBin",None)
            if chosen not in (None,"B01","B02") or (chosen and raw["activeReport"]!="counted"):
                raise Problem(503,"IRIS could not verify the pack choice for this inspection.")
            view=ticket_view(raw,chosen)
            if chosen:
                view["packChoice"]["savedInIRIS"]=True
            return {"phase":"ready","state":view}


class Handler(BaseHTTPRequestHandler):
    # A desk identifies one practice browser only. It grants no access or authority.
    _key = secrets.token_bytes(32)

    def station(self):
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except CookieError:
            jar = SimpleCookie()
        cookie = jar.get("hilltop_desk")
        token = cookie.value if cookie else ""
        def sign(label):
            return hmac.digest(self._key, (self.server.warehouse.issue + label).encode(), "sha256").hex()
        if re.fullmatch("[A-F0-9]{8}[a-f0-9]{64}", token) and hmac.compare_digest(token[8:], sign(token[:8])):
            return token[:8]
        label = secrets.token_hex(4).upper()
        self._issued = label + sign(label)
        return label

    def log_message(self, *unused):
        pass

    def send(self,status,value,html=False):
        data = value if html else json.dumps(value,separators=(",",":")).encode()
        self.send_response(status)
        if getattr(self, "_issued", None):
            self.send_header("Set-Cookie","hilltop_desk="+self._issued+"; HttpOnly; SameSite=Strict; Path=/")
        self.send_header("Content-Type", ("text/html" if html else "application/json")+"; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        form_target = "'self'" if self.path.partition("?")[0] == "/store-tickets" else "'none'"
        self.send_header("Content-Security-Policy",f"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; form-action {form_target}; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self,write):
        try:
            s=self.server
            host=self.headers.get("Host","")
            if not re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?",host,re.I):
                raise Problem(403,"Use the local warehouse address.")
            if self.path.lower().startswith(("/csp","/admin","/management")):
                raise Problem(403,"Administration is private.")
            if not write:
                if self.path=="/":
                    label = self.station()
                    return self.send(200,s.page.replace(b"Warehouse operations", b"Practice desk " + label.encode(), 1),html=True)
                if self.path in ("/healthz","/health"):
                    if not s.warehouse.health():
                        raise Problem(503,"Waiting for the installed warehouse.")
                    return self.send(200,{"status":"ready"})
                if self.path=="/api/state":
                    return self.send(200,s.warehouse.request("state"))
                path, _, query = self.path.partition("?")
                if path == "/store-tickets":
                    store, day = search_filters(query)
                    return self.send(200, finder_page(s.warehouse.store_tickets(), store, day), html=True)
                store_match = re.fullmatch(rf"/store-tickets/({ORDER_ID})", self.path)
                if store_match:
                    return self.send(200, s.warehouse.dated_ticket(store_match[1]), html=True)
                dashboard = re.fullmatch(rf"(/dispatch/{ORDER_ID}/dashboard)(/a3)?(\?from=(?:hilltop|lookup))?", self.path)
                if dashboard:
                    snapshot = s.warehouse.dashboard(self.headers.get("If-Match"))
                    return self.send(200, dashboard_page(snapshot, dashboard[1] + (dashboard[3] or ""),
                                                         inspection=bool(dashboard[2])), html=True)
                match = re.fullmatch(rf"/dispatch/({ORDER_ID})(?:\?from=(hilltop|lookup))?", self.path)
                if match:
                    order_id, primary, from_lookup = match[1], match[2] == "hilltop", match[2] == "lookup"
                    try:
                        record = s.warehouse.dispatch_record(order_id, primary, from_lookup)
                    except Problem as error:
                        if error.status == 404:
                            raise
                        return self.send(503, unavailable(order_id, primary, from_lookup), html=True)
                    except Exception as error:
                        print("Dispatch lookup failed ("+type(error).__name__+").",file=sys.stderr,flush=True)
                        return self.send(503, unavailable(order_id, primary, from_lookup), html=True)
                    return self.send(200, record, html=True)
            elif self.path in ("/api/report","/api/pack"):
                if self.headers.get("Origin")!="http://"+host or self.headers.get("Sec-Fetch-Site","same-origin")!="same-origin":
                    raise Problem(403,"Open the local ticket before saving.")
                if self.headers.get_content_type()!="application/json":
                    raise Problem(415,"Use a JSON request.")
                size=self.headers.get("Content-Length","")
                if "Transfer-Encoding" in self.headers or not re.fullmatch(r"[0-9]{1,4}",size) or not 0<int(size)<=512:
                    raise Problem(400,"Invalid request size.")
                try:
                    body=json.loads(self.rfile.read(int(size)))
                except (ValueError,UnicodeError):
                    raise Problem(400,"Invalid JSON.")
                return self.send(200,s.warehouse.request(self.path[5:],body,self.headers.get("If-Match"),self.station()))
            raise Problem(404,"Route unavailable.")
        except Problem as exc:
            self.send(exc.status,{"error":str(exc)})
        except (BrokenPipeError,ConnectionResetError):
            pass
        except Exception as exc:
            print("Native ticket read failed ("+type(exc).__name__+").",file=sys.stderr,flush=True)
            self.send(503,{"error":"IRIS is unavailable. Reload the ticket before retrying."})

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)


def page():
    here=Path(__file__).resolve().parent
    src=here/"desk.html"
    if not src.is_file():
        src=here.parent/"demo"/"Hilltop-judge.html"
    data=src.read_bytes()
    marker=b'data-warehouse="pilot"'
    if data.count(marker)!=1:
        raise ValueError("Could not identify the warehouse ticket template.")
    return data.replace(marker,b'data-warehouse="compose"')


def import_rc30_choice(warehouse, folder):
    """Before serving a resumed Compose container, reconcile its one RC30 file."""
    path = Path(folder) / ("crunchco-label-" + warehouse.issue + ".txt")
    archived = path.with_suffix(".txt.rc30")
    if path.is_symlink():
        raise ValueError("Unexpected label path.")
    if not path.exists():
        return
    if archived.exists() or archived.is_symlink() or not path.is_file() or path.stat().st_size != 3:
        raise ValueError("Ambiguous RC30 label file.")
    choice = path.read_text(encoding="ascii")
    if choice not in ("B01", "B02"):
        raise ValueError("Unknown RC30 label.")
    before = warehouse.request("state")["state"]
    if not before.get("packChoice"):
        warehouse.request("pack", {"bin":choice}, warehouse.issue)
    after = warehouse.request("state")["state"]
    saved = after.get("packChoice") or {}
    if (saved.get("chosen") != choice or not saved.get("savedInIRIS")
            or after.get("history") != before.get("history")
            or path.read_text(encoding="ascii") != choice):
        raise ValueError("Could not reconcile this RC30 label with the inspection.")
    path.rename(archived)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port",type=int,default=8765)
    args=parser.parse_args()
    # One shared warehouse per Compose project, opened exactly once on server startup.
    w=Warehouse()
    import_rc30_choice(w, tempfile.gettempdir())
    with ThreadingHTTPServer((args.bind,args.port),Handler) as server:
        server.page=page()
        server.warehouse=w
        print("Hilltop’s installed IPM ticket is ready for a browser.", flush=True)
        server.serve_forever()


if __name__=="__main__":
    main()
