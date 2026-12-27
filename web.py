#!/usr/bin/env python3
"""a small local web page on top of diary.py. standard library only.

  python3 web.py            then open http://127.0.0.1:8000
  python3 web.py --port 9000

the page uses exactly the same rules as the command line, it only shows them differently.
"""
import argparse
import datetime as dt
import json
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import diary as D
import records as REC

PAGE = Path(__file__).resolve().parent / "web" / "index.html"
KIND_WORDS = {
    "marked_sold": "sales marked it sold", "contract_signed": "contract signed", "buyer_consent_to_lease": "buyer's ok to the lease",
    "lease": "lease", "moved_in": "moved in", "moved_out": "moved out", "rent_collected_by": "who collects the rent",
    "keys_given": "keys handed over", "keys_not_given": "keys NOT handed over", "payment_milestone": "payment",
    "rent_passed_on": "rent passed on?", "occupant_consent": "landlord's ok for the occupant", "repair": "repair",
    "repair_detail": "what the repair was", "repair_decision": "who was billed", "paid_in_full": "paid in full",
    "deed_transferred": "deed transferred", "owner_in_fares_file": "owner in fares's file",
    "lives_there_snapshot": "who lives there (fares's file)", "alias": "brochure number",
}


def block(b):
    if not b:
        return None
    keys = ("answer", "sure", "why", "other files", "not known / problems", "rent", "repairs on this flat")
    return {k.replace(" / ", "_").replace(" ", "_"): b.get(k) for k in keys if b.get(k) is not None}


def units(diary):
    out = []
    for u in diary.db.execute("select * from unit order by door"):
        door = u["door"]
        has = lambda k: bool(diary.entries(door, k))
        status = "managed" if u["building"] == "C" else \
                 "buyer" if (has("marked_sold") or has("owner_in_fares_file")) else "company"
        out.append({"door": door, "building": u["building"], "brochure": u["brochure"], "area": u["area"],
                    "brochure_area": u["brochure_area"], "how_matched": u["how_matched"], "status": status,
                    "documents": has("contract_signed")})
    return out


def timeline(diary, door):
    rows = []
    for e in diary.entries(door):
        if e["unit"] == "*" or not e["start"]:
            continue
        rows.append({"date": e["start"], "what": KIND_WORDS.get(e["kind"], e["kind"]), "who": e["person"],
                     "sure": e["confidence"], "kind": e["skind"], "source": D.cite(e)})
    return rows


def ask(diary, ref, day, store=None):
    door = diary.door(ref)
    u = diary.db.execute("select * from unit where door=?", (door,)).fetchone()
    r = D.ask(diary, door, day)
    ho = r["handover"]
    handover = None
    if ho:
        handover = {"day": str(ho["day"]) if ho["day"] else None, "planned": str(ho["planned"]),
                    "from": (D.cite(ho["best"]) + (f". {ho['best']['note']}" if ho["best"]["note"] else "")) if ho["best"] else None,
                    "rule": D.clause(diary, "contract-3"),
                    "not_used": [f"{k['start']} from {D.cite(k)}, because " + "; ".join(why) for k, why in ho["rejected"]]}
    sens = D.sensitivity(diary, door, day)
    bad = [q for q in diary.checks["quotes"] if q[0] != "found"]
    return {
        "unit": {"door": door, "brochure": u["brochure"], "building": u["building"], "area": u["area"],
                 "how_matched": u["how_matched"]},
        "date": str(day), "handover": handover,
        "owner": block(r["owner"]), "lived": block(r["lived"]),
        "tenant": block(r["lease"]["tenant"]) if r["lease"] else None,
        "landlord": block(r["lease"]["landlord"]) if r["lease"] else None,
        "repairs": block(r["repairs"]),
        "sensitivity": [{"date": str(c), "same": s} for c, s in sens] if len(sens) > 1 else [],
        "quotes": {"found": len(diary.checks["quotes"]) - len(bad), "total": len(diary.checks["quotes"])},
        "timeline": timeline(diary, door),
        "simple": plain(diary, door, day, r, store),
    }


# ---------------------------------------------------------------- plain english for the page

SURE = {"high": "sure", "medium": "fairly sure", "low": "not sure"}


def nice(x):
    x = dt.date.fromisoformat(x) if isinstance(x, str) else x
    return f"{x.day} {x.strftime('%b %Y')}"


def story(diary, door, day, ho, store=None):
    """the flat's diary as short plain sentences, one row per day."""
    rejected = {k["start"] for k, _ in (ho["rejected"] if ho else [])}
    say = {
        "marked_sold": lambda e: f"sales marked it sold to {e['person']} (deposit paid)",
        "contract_signed": lambda e: f"{e['person']} signed the contract to buy it",
        "buyer_consent_to_lease": lambda e: f"{e['person']} said ok to renting it out (by word only)",
        "lease": lambda e: f"{e['person']} starts renting it, until {nice(e['end'])}",
        "moved_in": lambda e: f"{e['person']} moved in",
        "moved_out": lambda e: f"{e['person']} moved out",
        "keys_given": lambda e: (f"fares's file says {e['person']} got the keys. the chat shows this is wrong"
                                 if e["start"] in rejected else f"{e['person']} got the keys"),
        "keys_not_given": lambda e: f"{e['person']} could not come for the keys",
        "payment_milestone": lambda e: f"{e['person']} had paid half the price",
        "repair": lambda e: f"repair: {e['data']['problem'].lower()} ({e['data']['cost']:,} sar, charged to {e['data']['charged_to']})",
        "paid_in_full": lambda e: f"{e['person']} paid the full price",
        "deed_transferred": lambda e: f"the deed moved to {e['person']}",
    }
    rows = {}
    for e in diary.entries(door):
        if e["unit"] == "*" or not e["start"] or e["kind"] not in say:
            continue
        text = say[e["kind"]](e)
        row = rows.setdefault((e["start"], text), {"date": e["start"], "text": text, "sources": []})
        row["sources"].append(D.cite(e))
    for rec in (store.for_flat(door) if store else []):
        d = rec["data"]
        state = {"signed": "signed by both sides", "signing": "signed by one side", "draft": "not signed yet"}[rec["status"]]
        if rec["form"] == "inspection":
            text = f"{d['kind']} inspection with {d['person']} ({state})"
        else:
            text = f"{rec['form_copy']['name']}: {d.get('person', '')} ({state})".replace(":  (", " (")
        rows[(rec["date"], f"rec{rec['id']}")] = {"date": rec["date"], "text": text, "sources": [f"{rec['form_copy']['name']} #{rec['id']}, filled in on this page"]}
    out = sorted(rows.values(), key=lambda r: r["date"])
    for r in out:
        r["nice"] = nice(r["date"])
        r["future"] = r["date"] > str(day)
    return out


def plain(diary, door, day, r, store=None):
    u = diary.db.execute("select * from unit where door=?", (door,)).fetchone()
    ho = r["handover"]
    sale = ho["sale"] if ho else None
    buyer = sale["person"] if sale else None
    hday = ho["day"] if ho else None
    handed = bool(hday and hday <= day)
    deed = diary.entries(door, "deed_transferred")
    paid = diary.entries(door, "paid_in_full")
    lease = r["lease"]
    tenant = lease["tenant"]["answer"] if lease else None
    landlord = lease["landlord"]["answer"] if lease else None

    # who owned it
    own = r["owner"]
    name = own["answer"]
    if u["building"] == "C":
        line = "building c belongs to mansour al-dosari. the company only looks after it for him."
    elif name.startswith("not known"):
        name = "not known"
        line = "i only typed in the papers for flat 12 in a. for this flat there are only the spreadsheets, so i won't guess."
    elif name == D.COMPANY and buyer:
        did = f"{buyer} signed to buy it on {nice(sale['start'])}"
        if handed:
            did += f" and got the keys on {nice(hday)}"
        line = (did + f". but the flat only becomes {buyer}'s when everything is paid and the deed (the official"
                " ownership paper) is in their name." + ((f" that only happened later, on {nice(deed[0]['start'])}." if D.d(deed[0]["start"]) > day
                 else f" that happened on {nice(deed[0]['start'])}.") if deed else ""))
    elif name == D.COMPANY:
        line = "nobody has bought this flat, so it still belongs to the company."
    else:
        line = f"{name} paid everything on {nice(paid[0]['start'])} and got the deed on {nice(deed[0]['start'])}, so the flat belongs to {name}."
    owner = {"name": name, "line": line, "sure": SURE[own["sure"]], "level": own["sure"],
             "sources": (own.get("why") or []) + (own.get("other files") or [])}

    # who lived in it
    lv = r["lived"]
    who = lv["answer"]
    if who.endswith("(assumed)"):
        who = tenant
        line = f"{tenant} rents it on this date. nothing in the files says someone else lives there."
    elif who == "nobody we know of":
        who = "nobody we know of"
        line = "the files show no tenant and nobody moving in on this date."
    else:
        moved = [e["start"] for e in diary.entries(door, "moved_in") if e["person"] == who and D.d(e["start"]) <= day]
        line = f"{who} moved in on {nice(moved[-1])}." if moved else ""
        if tenant and tenant != who:
            line += f" but the lease is still in {tenant}'s name, so {tenant} still has to pay the rent."
    extra = []
    if tenant:
        extra.append({"label": "name on the lease", "who": tenant, "sure": SURE[lease["tenant"]["sure"]], "level": lease["tenant"]["sure"]})
        extra.append({"label": "landlord", "who": landlord, "sure": SURE[lease["landlord"]["sure"]], "level": lease["landlord"]["sure"]})
    lived = {"name": who, "line": line, "sure": SURE[lv["sure"]], "level": lv["sure"], "extra": extra,
             "sources": (lv.get("why") or []) + (lv.get("other files") or [])
                        + ((lease["tenant"]["why"] + lease["landlord"]["why"]) if lease else [])}

    # who pays for repairs
    rp = r["repairs"]
    ans = rp["answer"]
    if isinstance(ans, dict):
        dmg = ans["damage caused by the tenant or anyone living there"]
        rows = [{"label": "normal repairs", "who": ans["ordinary repairs and upkeep"]},
                {"label": "pipes, walls, building", "who": ans["structure, waterproofing, pipes and wiring inside walls/floors/ceilings"]},
                {"label": "damage by the person living there", "who": f"{tenant} (the tenant)" if tenant else dmg}]
        if handed:
            y1 = dt.date(hday.year + 1, hday.month, hday.day)
            line = (f"{buyer} got the keys on {nice(hday)}, so from then on {buyer} pays for normal repairs. the company"
                    f" still pays for pipes, walls and the building itself for one year, until {nice(y1)}.")
        else:
            line = "the keys are not handed over yet, so the company pays. only damage done by the person living there is theirs to pay."
    else:
        if u["building"] == "C":
            rows = [{"label": "all repairs", "who": "Mansour Al-Dosari"}]
            line = "fares says mansour pays for repairs in building c, and saleh agrees. we don't have their agreement on paper."
        elif ans.startswith("not known"):
            rows = [{"label": "all repairs", "who": "not known"}]
            line = "this flat has a buyer, but i only typed in the papers for flat 12 in a, so i don't know when the keys were handed over."
        else:
            rows = [{"label": "all repairs", "who": D.COMPANY}]
            line = "nobody has bought this flat, so the company pays for repairs."
    repairs = {"rows": rows, "line": line, "sure": SURE[rp["sure"]], "level": rp["sure"], "sources": rp.get("why") or []}

    # things to watch out for, in plain words
    watch = []
    for m in rp.get("mismatches", []):
        watch.append(("wrong person charged",
                      f"the repair on {nice(m['date'])} ({m['problem'].lower()}, {m['cost']:,} sar) was charged to {m['charged']}."
                      f" the contract says {m['should']} should pay."))
    if lease and landlord not in (None, D.COMPANY) and u["building"] != "C" and handed:
        if diary.entries(door, "rent_collected_by"):
            watch.append(("rent not passed on",
                          f"from {nice(hday)} the rent belongs to {landlord}. but the company still takes it, and nobody"
                          f" knows of any money given to {landlord}."))
        watch.append(("tenant not told", f"{tenant} should have been told in writing to pay {landlord}. nothing shows this."))
        for e in diary.entries(door, "buyer_consent_to_lease"):
            if not e["data"]["written"]:
                watch.append(("no written ok for the lease",
                              f"{landlord} only said ok by word to renting the flat out. the contract needs it in writing."))
    for e in diary.entries(door, "occupant_consent"):
        if e["person"] == who and not e["data"]["written"]:
            watch.append(("no written ok to live there", f"{who} has no written ok from the landlord to live there."))
    for e in diary.entries(door, "lives_there_snapshot"):
        if e["person"] != who and not lv["answer"].endswith("(assumed)"):
            watch.append(("fares's file is out of date", f"it still says {e['person']} lives there. it was never updated."))
    if ho and ho["rejected"]:
        bad = ", ".join(nice(k["start"]) for k, _ in ho["rejected"])
        changes = any(not same for _, same in D.sensitivity(diary, door, day))
        watch.append(("two different key dates",
                      f"fares's file says the keys were handed over on {bad}. the chat says {nice(hday)}. i used {nice(hday)},"
                      " because the chat was written on the day."
                      + (" on this day it changes the answer, so be careful." if changes else " on this day it makes no difference.")))
    um = u["how_matched"]
    if um and um != "same area":
        watch.append(("flat number check", f"brochure flat {u['brochure']} and door {door} were matched like this: {um}."))

    watch = [{"title": t, "text": x} for t, x in watch]
    return {"owner": owner, "lived": lived, "repairs": repairs, "watch": watch, "story": story(diary, door, day, ho, store)}


def records_for(store, door):
    recs = store.for_flat(door)
    diffs = {after["id"]: (REC.compare(before, after) if before else None) for before, after in REC.move_pairs(recs)}
    for r in recs:
        if r["id"] in diffs:
            r["compare"] = diffs[r["id"]] or {"none": "there is no signed move in inspection before this one, so nothing to compare."}
    return recs


MAX_BODY = 12 * 1024 * 1024


def make_handler(diary, store):
    lock = threading.Lock()  # one question at a time against the shared in-memory database

    class H(BaseHTTPRequestHandler):
        def _send(self, code, body, ctype):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, default=str), "application/json; charset=utf-8")

        def do_GET(self):
            self._handle(self.route)

        def do_POST(self):
            self._handle(self.route_post)

        def _handle(self, fn):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                with lock:
                    fn(url.path, q)
            except REC.Problem as e:  # something the person filling the form should fix
                self._json({"error": str(e)}, 400)
            except SystemExit as e:  # diary.door() raises this for an unknown flat
                self._json({"error": str(e)}, 400)
            except ValueError as e:
                self._json({"error": f"bad input: {e}"}, 400)
            except Exception:
                traceback.print_exc()
                self._json({"error": "something broke on the server, see the terminal"}, 500)

        def route(self, path, q):
            if path in ("/", "/index.html"):
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/units":
                self._json({"units": units(diary), "checks": {"people": diary.checks["people"],
                            "matching": diary.checks["matching"], "dates": diary.checks["dates"]}})
            elif path == "/api/ask":
                self._json(ask(diary, q.get("unit", "A-12"), dt.date.fromisoformat(q.get("date", "2026-03-01")), store))
            elif path == "/api/forms":
                self._json({"forms": list(store.forms.values())})
            elif path == "/api/records":
                self._json({"records": records_for(store, diary.door(q.get("unit", "A-12")))})
            elif path.startswith("/files/"):
                f = store.file_path(path[len("/files/"):])
                if not f:
                    return self._json({"error": "not found"}, 404)
                self._send(200, f.read_bytes(), {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}[f.suffix[1:]])
            else:
                self._json({"error": "not found"}, 404)

        def route_post(self, path, q):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise REC.Problem("that is too much to send at once. try fewer or smaller photos.")
            body = json.loads(self.rfile.read(n) or b"{}")
            parts = path.strip("/").split("/")
            if parts == ["api", "files"]:
                self._json({"name": store.add_file(body.get("data_url"))})
            elif parts == ["api", "records"]:
                door = diary.door(body.get("unit", ""))
                self._json({"id": store.create(body.get("form", ""), door, body.get("data") or {})})
            elif len(parts) == 3 and parts[:2] == ["api", "records"] and parts[2].isdigit():
                store.update(int(parts[2]), body.get("data") or {})
                self._json({"ok": True})
            elif len(parts) == 4 and parts[:2] == ["api", "records"] and parts[2].isdigit() and parts[3] == "sign":
                store.sign(int(parts[2]), body.get("role"), body.get("name"), body.get("image"))
                self._json({"ok": True})
            else:
                self._json({"error": "not found"}, 404)

        def log_message(self, fmt, *args):
            pass

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    diary = D.Diary().load()
    store = REC.Store()  # inspections and other forms are saved in data/records.db
    server = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(diary, store))
    print(f"open http://127.0.0.1:{a.port}   (ctrl+c to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
