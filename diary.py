#!/usr/bin/env python3
"""dar al-nakhla: a diary for every flat, and rules that read it.

usage:
  python3 diary.py                              # the step 4 question: A-12 on 2026-03-01
  python3 diary.py --unit A-12 --date 2026-01-15
  python3 diary.py --unit A/304 --timeline      # every diary line for the flat
  python3 diary.py --checks                     # quote checks, flat matching, date formats

only the python standard library is used. pdftotext (poppler) is used to check
quotes in the pdfs. if it is missing, those quotes are marked "not checked".
"""
import argparse
import contextlib
import io
import datetime as dt
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUT = HERE / "input"
FACTS = HERE / "facts.json"
COMPANY = "Dar Al-Nakhla"
EXPORT_DATE = dt.date(2026, 6, 30)  # 1-start-here.pdf: both files "exported 30 June 2026"

# which kind of source wins when two disagree (lower number wins).
# this is the rule from my step 1 write-up.
RANK = {"signed_document": 1, "accounts": 2, "chat": 3, "spreadsheet": 4, "interview": 5, "owner_reply": 5}
LEVELS = ["low", "medium", "high"]
SURE = {"high": "sure", "medium": "fairly sure", "low": "not sure"}


# ---------------------------------------------------------------- reading files

def norm(s):
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip()


_text_cache = {}


def file_text(rel):
    """plain text of an input file, or None if it can't be read."""
    if rel in _text_cache:
        return _text_cache[rel]
    path = (HERE / rel) if rel.startswith("extra/") else (INPUT / rel)
    text = None
    if path.suffix == ".pdf":
        if shutil.which("pdftotext"):
            out = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True)
            text = norm(out.stdout) if out.returncode == 0 else None
    elif path.exists():
        text = norm(path.read_text(encoding="utf-8"))
    _text_cache[rel] = text
    return text


def read_xlsx(path):
    """{sheet name: [(excel row number, {header: value})]} using only the standard library."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    z = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    out = {}
    for sheet in ET.fromstring(z.read("xl/workbook.xml")).find("m:sheets", ns):
        target = rels[sheet.get(rid)].lstrip("/")
        target = target if target.startswith("xl/") else "xl/" + target
        rows = []
        for row in ET.fromstring(z.read(target)).iter("{%s}row" % ns["m"]):
            cells = {}
            for c in row.findall("m:c", ns):
                col = re.match(r"[A-Z]+", c.get("r")).group()
                t, v = c.get("t"), c.find("m:v", ns)
                if t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
                elif t == "s":
                    val = shared[int(v.text)]
                else:
                    val = v.text if v is not None else ""
                cells[col] = (val or "").strip()
            rows.append((int(row.get("r")), cells))
        header = rows[0][1]
        out[sheet.get("name")] = [(n, {header[k]: v for k, v in cells.items() if k in header}) for n, cells in rows[1:]]
    return out


# ---------------------------------------------------------------- dates

def date_order(values):
    """the two files write dates differently. work out which way from the data itself."""
    parts = [tuple(int(x) for x in v.split("/")[:2]) for v in values if v]
    first_big = [v for v, p in zip([v for v in values if v], parts) if p[0] > 12]
    second_big = [v for v, p in zip([v for v in values if v], parts) if p[1] > 12]
    if first_big and second_big:
        raise ValueError(f"dates mix both orders: {first_big[0]} and {second_big[0]}")
    if first_big:
        return "day/month", first_big[0]
    if second_big:
        return "month/day", second_big[0]
    return None, None


def to_date(s, order):
    if not s:
        return None
    a, b, y = (int(x) for x in s.split("/"))
    return dt.date(y, b, a) if order == "day/month" else dt.date(y, a, b)


def d(s):
    return dt.date.fromisoformat(s) if s else None


# ---------------------------------------------------------------- people

def name_parts(name):
    toks = [t for t in re.split(r"[\s\-\.]+", name.lower()) if t and t != "al"]
    return [t[2:] if t.startswith("al") and len(t) > 4 else t for t in toks]


def skeleton(word):
    """khalid/khaled, noura/nora, yousef/yusuf, mohammed/mohamed: drop vowels and doubled letters."""
    w = re.sub(r"h$", "", word.lower())
    w = re.sub(r"[aeiou]", "", w)
    return re.sub(r"(.)\1+", r"\1", w)


def same_person(a, b):
    """names are spelled differently in every file. match on the id number when both have one,
    otherwise on surname + first name spelled loosely. a phone number is never used to match."""
    pa, pb = name_parts(a["name"]), name_parts(b["name"])
    if not pa or not pb or skeleton(pa[-1]) != skeleton(pb[-1]):
        return False
    if a.get("id4") and b.get("id4"):
        return a["id4"] == b["id4"]
    return skeleton(pa[0]) == skeleton(pb[0])


# ---------------------------------------------------------------- the diary

class Diary:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", check_same_thread=False)  # web.py reads it from other threads
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            create table source (id integer primary key, kind text, file text, locator text,
                                 quote text, checked text);
            create table entry (id integer primary key, unit text, kind text, start text, end text,
                                person text, person_id4 text, data text, confidence text, note text,
                                source_id integer references source(id));
            create table unit (door text primary key, building text, area real, brochure text,
                               brochure_area real, how_matched text);
        """)
        self.checks = {"quotes": [], "dates": {}, "matching": [], "people": []}
        self.clauses = {}
        self.people = []  # every name seen anywhere, with where

    # -- helpers
    def add_source(self, kind, file, locator, quote, checked):
        cur = self.db.execute("insert into source (kind, file, locator, quote, checked) values (?,?,?,?,?)",
                              (kind, file, locator, quote, checked))
        return cur.lastrowid

    def add(self, unit, kind, start=None, end=None, person=None, data=None, confidence="medium",
            note="", source=None):
        name, id4 = (person or {}).get("name"), (person or {}).get("id4")
        self.db.execute("insert into entry (unit, kind, start, end, person, person_id4, data, confidence, note, source_id)"
                        " values (?,?,?,?,?,?,?,?,?,?)",
                        (unit, kind, start and str(start), end and str(end), name, id4,
                         json.dumps(data or {}), confidence, note, source))
        if name:
            self.people.append({"name": name, "id4": id4, "phone": (data or {}).get("phone"), "unit": unit, "kind": kind})

    def door(self, ref):
        """accept 'A-12' (brochure), 'A/304' or 'A304' (door)."""
        ref = ref.strip().upper()
        if "-" in ref:
            row = self.db.execute("select door from unit where brochure=?", (ref,)).fetchone()
            if not row:
                raise SystemExit(f"no flat with brochure number {ref}")
            return row["door"]
        ref = ref if "/" in ref else ref[0] + "/" + ref[1:]
        if not self.db.execute("select 1 from unit where door=?", (ref,)).fetchone():
            raise SystemExit(f"no flat with door {ref}")
        return ref

    def entries(self, door, kind=None):
        q = ("select e.*, s.kind skind, s.file, s.locator, s.quote, s.checked from entry e"
             " join source s on s.id=e.source_id where e.unit in (?, '*')")
        args = [door]
        if kind:
            q += " and e.kind=?"
            args.append(kind)
        rows = [dict(r) for r in self.db.execute(q + " order by e.start, e.id", args)]
        for r in rows:
            r["data"] = json.loads(r["data"])
        return rows

    # -- loading
    def load(self):
        sales = read_xlsx(INPUT / "2-sales-units.xlsx")["Units"]
        pm = read_xlsx(INPUT / "3-property-management.xlsx")
        flats, repairs = pm["Flats"], pm["Repairs"]

        s_order, s_ex = date_order([r["Sold on"] for _, r in sales])
        p_order, p_ex = date_order([r[c] for _, r in flats for c in ("Keys given", "Lease from", "Lease to")]
                                   + [r["Date"] for _, r in repairs])
        self.checks["dates"] = {"2-sales-units.xlsx": (s_order, s_ex), "3-property-management.xlsx": (p_order, p_ex)}

        # flats, by door number
        for n, r in flats:
            b = r["Flat"].split("/")[0]
            self.db.execute("insert into unit (door, building, area) values (?,?,?)", (r["Flat"], b, float(r["Area"])))
        self._match_brochure(sales)

        pm_file, sales_file = "3-property-management.xlsx", "2-sales-units.xlsx"
        for n, r in sales:
            if r["Status"] != "Sold":
                continue
            door = self.door(r["Unit"])
            src = self.add_source("spreadsheet", sales_file, f"Units row {n}", " | ".join(r.values()), "read from file")
            self.add(door, "marked_sold", to_date(r["Sold on"], s_order),
                     person={"name": r["Customer"], "id4": r["ID last 4"] or None},
                     data={"price": int(r["Price SAR"]), "salesperson": r["Salesperson"], "phone": r["Phone"]},
                     confidence="medium", source=src,
                     note="huda marks a flat sold when the deposit comes in (interview).")
        for n, r in flats:
            door = r["Flat"]
            src = self.add_source("spreadsheet", pm_file, f"Flats row {n}", " | ".join(v for v in r.values() if v), "read from file")
            if r["Owner"] and r["Owner"] != "Company":
                self.add(door, "owner_in_fares_file", None, person={"name": r["Owner"], "id4": r["Owner ID last 4"] or None},
                         data={"as_of": str(EXPORT_DATE), "phone": r["Owner phone"]}, confidence="low", source=src,
                         note="fares makes the buyer the owner when the keys are handed over (interview).")
            if r["Keys given"]:
                self.add(door, "keys_given", to_date(r["Keys given"], p_order),
                         person={"name": r["Owner"], "id4": r["Owner ID last 4"] or None},
                         confidence="low", source=src)
            if r["Who lives there"] not in ("", "Owner", "Empty"):
                self.add(door, "lives_there_snapshot", None, person={"name": r["Who lives there"], "id4": r["ID last 4"] or None},
                         data={"as_of": str(EXPORT_DATE), "phone": r["Phone"]}, confidence="low", source=src,
                         note="undated: only says who fares thinks lives there.")
            if r["Lease from"]:
                self.add(door, "lease", to_date(r["Lease from"], p_order), to_date(r["Lease to"], p_order),
                         person={"name": r["Who lives there"], "id4": r["ID last 4"] or None},
                         data={"rent_year": int(r["Rent / year"])}, confidence="medium", source=src)
        for n, r in repairs:
            src = self.add_source("spreadsheet", pm_file, f"Repairs row {n}", " | ".join(r.values()), "read from file")
            self.add(r["Flat"], "repair", to_date(r["Date"], p_order),
                     person={"name": r["Reported by"], "id4": None},
                     data={"problem": r["Problem"], "cost": int(r["Cost SAR"]), "charged_to": r["Charged to"]},
                     confidence="medium", source=src)

        facts = json.loads(FACTS.read_text(encoding="utf-8"))
        for c in facts["clauses"]:
            checked = self._check_quote(c["file"], c["quote"])
            self.clauses[c["id"]] = {**c, "checked": checked}
        for f in facts["facts"]:
            s = f["source"]
            results = [self._check_quote(s["file"], q) for q in s["quotes"]]
            checked = "found" if all(r == "found" for r in results) else \
                      "NOT FOUND" if "NOT FOUND" in results else "not checked"
            src = self.add_source(s["kind"], s["file"], s["locator"], " / ".join(s["quotes"]), checked)
            unit = "*" if f["unit"] == "*" else self.door(f["unit"])
            if f["kind"] == "alias":
                self._check_alias(unit, f["data"]["brochure"], s)
            self.add(unit, f["kind"], f.get("start"), f.get("end"), person=f.get("person"),
                     data=f.get("data"), confidence=f["confidence"], note=f.get("note", ""), source=src)
        self._load_mona_list(facts.get("mona_list"))
        self._check_people()
        return self

    def _checked_source(self, src):
        results = [self._check_quote(src["file"], q) for q in src["quotes"]]
        checked = "found" if all(r == "found" for r in results) else "NOT FOUND" if "NOT FOUND" in results else "not checked"
        return self.add_source(src["kind"], src["file"], src["locator"], " / ".join(src["quotes"]), checked)

    def _load_mona_list(self, ml):
        """mona's list: one line per flat with a deposit or more. it is the money side of the "how many sold" count."""
        if not ml:
            return
        assumed = self._checked_source(ml["assumed_contract"])
        cancelled = self._checked_source(ml["cancelled_in_chat"])
        for row in ml["rows"]:
            src = self._checked_source({**ml["source"], "locator": f"{ml['source']['locator']}, row {', '.join(row['units']).lower()}",
                                        "quotes": row["quotes"]})
            for code in row["units"]:
                door = self.door(code)
                data = {k: row[k] for k in ("money", "contract", "deed", "share") if k in row}
                self.add(door, "money_status", None, data=data, confidence="medium", source=src,
                         note="mona's own list of 1 july 2026. there are no bank statements in the files.")
                if row["contract"] == "assumed":
                    self.add(door, "contract_assumed", None, confidence="medium", source=assumed, note=ml["assumed_contract"]["note"])
                if row["money"] == "cancelled":
                    self.add(door, "cancelled", "2026-05-03", confidence="high", source=cancelled)

    def _check_quote(self, file, quote):
        text = file_text(file)
        if text is None:
            res = "not checked"
        else:
            res = "found" if norm(quote) in text else "NOT FOUND"
        self.checks["quotes"].append((res, file, quote))
        return res

    def _match_brochure(self, sales):
        """brochure numbers count from the ground floor up. inside each floor, match by area,
        because the brochure order is wrong on at least one floor."""
        by_b = {}
        for _, r in sales:
            b, num = r["Unit"].split("-")
            by_b.setdefault(b, {})[int(num)] = (r["Unit"], float(r["Area m2"]))
        for b, brochures in by_b.items():
            doors = [dict(x) for x in self.db.execute("select * from unit where building=? order by door", (b,))]
            floors = {}
            for x in doors:
                floors.setdefault(x["door"].split("/")[1][0], []).append(x)
            nums = sorted({v for v in brochures.values()}, key=lambda v: int(v[0].split("-")[1]))
            i = 0
            for fl in sorted(floors):
                fdoors, fbro = floors[fl], nums[i:i + len(floors[fl])]
                i += len(fdoors)
                free = list(fdoors)
                left = []
                for pos, (code, area) in enumerate(fbro):
                    hits = [x for x in free if x["area"] == area]
                    if len(hits) == 1:
                        how = "same area" if hits[0] is fdoors[pos] else "same area, but not in brochure order"
                        self._set_brochure(hits[0], code, area, how)
                        free.remove(hits[0])
                    else:
                        left.append((code, area))
                for (code, area), x in zip(left, free):
                    self._set_brochure(x, code, area, f"only one left on the floor, areas differ ({area:g} vs {x['area']:g})")

    def _set_brochure(self, x, code, area, how):
        self.db.execute("update unit set brochure=?, brochure_area=?, how_matched=? where door=?", (code, area, how, x["door"]))
        if how != "same area":
            self.checks["matching"].append((code, x["door"], how))

    def _check_alias(self, door, brochure, src):
        row = self.db.execute("select brochure from unit where door=?", (door,)).fetchone()
        ok = row["brochure"] == brochure
        self.checks["matching"].append((brochure, door, f"{'agrees with' if ok else 'DISAGREES with'} {src['file']} ({src['locator']})"))

    def _check_people(self):
        """group every name into people, then warn about things that cause the wrong person to be billed."""
        groups = []
        for p in self.people:
            for g in groups:
                if any(same_person(p, q) for q in g):
                    g.append(p)
                    break
            else:
                groups.append([p])
        self.person_groups = groups
        out = set()
        for i, g in enumerate(groups):
            for h in groups[i + 1:]:
                gp = {q["phone"] for q in g if q["phone"]}
                hp = {q["phone"] for q in h if q["phone"]}
                for phone in gp & hp:
                    out.add(f"phone {phone} is used by two different people: {label(g)} and {label(h)}. never match money by phone.")
                if {tuple(map(skeleton, name_parts(q["name"]))) for q in g} & {tuple(map(skeleton, name_parts(q["name"]))) for q in h}:
                    out.add(f"same name, different id: {label(g)} and {label(h)}. a bill \"to {g[0]['name']}\" is ambiguous.")
        for g in groups:
            phones = sorted({q["phone"] for q in g if q["phone"]})
            if len(phones) > 1:
                out.add(f"one person, more than one phone: {label(g)} uses {', '.join(phones)}.")
        self.checks["people"] = sorted(out)

    def spellings(self, name):
        for g in self.person_groups:
            if any(q["name"] == name for q in g):
                return sorted({q["name"] for q in g})
        return [name]


def label(group):
    ids = sorted({q["id4"] for q in group if q["id4"]})
    units = sorted({q["unit"] for q in group if q["unit"] != "*"})
    return f"{group[0]['name']} (id {'/'.join(ids) or '?'}, {', '.join(units)})"


# ---------------------------------------------------------------- rules

def cite(e):
    mark = "" if e["checked"] in ("found", "read from file") else f"  [quote {e['checked']}]"
    return f"{e['file']}, {e['locator']}{mark}"


def clause(diary, cid):
    c = diary.clauses[cid]
    mark = "" if c["checked"] == "found" else f"  [quote {c['checked']}]"
    return f"{c['file']} point {cid.split('-')[1][0]}: \"{c['quote']}\"{mark}"


def lowest(*levels):
    return min(levels, key=LEVELS.index)


def handover(diary, door, force=None):
    """contract point 3: handover is the day the buyer gets the keys, or the planned day if that is later."""
    sale = diary.entries(door, "contract_signed")
    if not sale:
        return None
    planned = d(sale[0]["data"]["planned_handover"])
    keys = diary.entries(door, "keys_given")
    not_given = {e["start"] for e in diary.entries(door, "keys_not_given")}
    warning = [e for e in diary.entries(door, "source_warning") if e["data"]["about"] == "keys_given"]
    options, rejected = [], []
    for k in keys:
        why = []
        if k["start"] in not_given:
            why.append(f"the chat says he didn't get the keys that day ({cite(diary.entries(door, 'keys_not_given')[0])})")
        if k["skind"] == "spreadsheet" and warning:
            why.append(f"fares copies key dates from the contract ({cite(warning[0])})")
        if k["start"] == str(planned) and k["skind"] == "spreadsheet":
            why.append("it is exactly the planned date in the contract")
        (rejected if why else options).append((k, why))
    options.sort(key=lambda kw: (RANK[kw[0]["skind"]], -LEVELS.index(kw[0]["confidence"])))
    best = options[0][0] if options else None
    if force:
        actual = d(force)
    else:
        actual = d(best["start"]) if best else None
    day = max(planned, actual) if actual else None
    return {"day": day, "planned": planned, "best": best, "rejected": rejected,
            "candidates": sorted({d(k["start"]) for k in keys}), "sale": sale[0]}


def who_owned(diary, door, day, ho):
    unit = diary.db.execute("select * from unit where door=?", (door,)).fetchone()
    sale = ho["sale"] if ho else None
    deed = [e for e in diary.entries(door, "deed_transferred") if d(e["start"]) <= day]
    paid = [e for e in diary.entries(door, "paid_in_full") if d(e["start"]) <= day]
    later_deed = [e for e in diary.entries(door, "deed_transferred") if d(e["start"]) > day]
    why, others = [clause(diary, "contract-2")], []
    pm_owner = diary.entries(door, "owner_in_fares_file")
    if unit["building"] == "C":
        name = pm_owner[0]["person"] if pm_owner else "Mansour Al-Dosari"
        return {"answer": name, "sure": "medium",
                "why": [f"building c is mansour's, the company only manages it (fares and saleh in 4-interviews.pdf;"
                        f" {cite(pm_owner[0]) if pm_owner else 'no row'})", "we don't have the management agreement."],
                "other files": []}
    if not sale and (pm_owner or diary.entries(door, "marked_sold")):
        return {"answer": "not known from what i loaded", "sure": "low",
                "why": ["i only typed in the contract, lease and mona's facts for flat 12 in building a.",
                        "for this flat there are only the spreadsheets, and neither of them tracks ownership."],
                "other files": [f"fares's file lists {e['person']} as the owner ({cite(e)})" for e in pm_owner]
                               + [f"the sales file marked it sold to {e['person']} on {e['start']} ({cite(e)})" for e in diary.entries(door, "marked_sold")]}
    if sale and deed and paid:
        owner, conf = sale["person"], lowest(deed[0]["confidence"], paid[0]["confidence"])
        why += [f"paid in full on {paid[0]['start']} ({cite(paid[0])})", f"deed transferred on {deed[0]['start']} ({cite(deed[0])})"]
    elif not sale:
        owner, conf = COMPANY, "high"
        why = ["no file shows a deposit, contract or buyer for this flat, so the company still owns it."]
    else:
        owner = COMPANY
        conf = "high"
        if sale:
            why.append(f"{sale['person']} signed the contract on {sale['start']}, but a contract doesn't move ownership ({cite(sale)})")
        for e in diary.entries(door, "paid_in_full"):
            why.append(f"he only paid in full on {e['start']} ({cite(e)})")
        for e in later_deed:
            why.append(f"the deed only moved on {e['start']} ({cite(e)})")
        why.append("the only way this answer is wrong is if the deed moved before this date. no file says that,"
                   " and any mistake in mona's payment records (like the shared phone) would make the deed later, not earlier.")
    if ho and ho["day"] and ho["day"] <= day and owner == COMPANY:
        others.append(f"in practice {sale['person']} had the flat: keys on {ho['day']} (see keys handed over, above)")
    for e in diary.entries(door, "marked_sold"):
        others.append(f"sales file: {e['person']} marked sold on {e['start']} ({cite(e)}). that is the deposit, not ownership.")
    for e in diary.entries(door, "owner_in_fares_file"):
        others.append(f"fares's file: owner {e['person']} ({cite(e)}). fares counts the buyer as owner from the keys.")
    return {"answer": owner, "sure": conf, "why": why, "other files": others}


def who_lived(diary, door, day):
    events = [e for e in diary.entries(door) if e["kind"] in ("moved_in", "moved_out") and d(e["start"]) <= day]
    inside = {}
    for e in events:
        if e["kind"] == "moved_in":
            inside[e["person"]] = e
        else:
            inside.pop(e["person"], None)
    why, others, unknown = [], [], []
    for e in events:
        why.append(f"{e['start']}: {e['person']} {e['kind'].replace('_', ' ')} ({cite(e)})" + (f". {e['note']}" if e["note"] else ""))
    for e in diary.entries(door, "repair"):
        if d(e["start"]) <= day and e["person"] in inside:
            why.append(f"{e['start']}: {e['person']} reported a repair, so he was there ({cite(e)})")
    for e in diary.entries(door, "lives_there_snapshot"):
        others.append(f"fares's file says {e['person']} lives there ({cite(e)}). not used: it has no date, and the chat"
                      " shows the change on 22 feb that the file never got.")
    for e in diary.entries(door, "occupant_consent"):
        if e["person"] in inside and not e["data"]["written"]:
            unknown.append(f"{e['person']} has no written ok from the landlord, which the lease needs: {clause(diary, 'lease-1')}"
                           f" ({cite(e)})")
    if not events:
        lease = [e for e in diary.entries(door, "lease") if d(e["start"]) <= day <= d(e["end"])]
        if lease:
            others_ = [f"fares's file says {e['person']} lives there ({cite(e)})" for e in diary.entries(door, "lives_there_snapshot")]
            return {"answer": f"{lease[0]['person']} (assumed)", "sure": "medium",
                    "why": [f"{lease[0]['person']} has a lease covering this date ({cite(lease[0])}).",
                            "no move-in or move-out is recorded, so i assume the tenant lives there."],
                    "other files": others_, "not known / problems": []}
    seen = [d(e["start"]) for e in diary.entries(door) if e["person"] in inside and e["start"] and d(e["start"]) <= day]
    if seen:
        why.append(f"last sign of him there: {max(seen)}. nothing in the files says he left after that.")
    conf = lowest(*[e["confidence"] for e in inside.values()]) if inside else "low"
    answer = ", ".join(inside) if inside else "nobody we know of"
    return {"answer": answer, "sure": conf, "why": why, "other files": others, "not known / problems": unknown}


def lease_and_landlord(diary, door, day, ho):
    leases = [e for e in diary.entries(door, "lease") if d(e["start"]) <= day <= d(e["end"])]
    if not leases:
        return None
    leases.sort(key=lambda e: RANK[e["skind"]])
    lease, extra = leases[0], leases[1:]
    why = [f"lease {lease['start']} to {lease['end']}, tenant {lease['person']} ({cite(lease)})"]
    for e in extra:
        same = (e["person"] == lease["person"] and e["start"] == lease["start"] and e["end"] == lease["end"])
        why.append(f"fares's file {'agrees' if same else 'DISAGREES'} ({cite(e)})")
    why.append(clause(diary, "lease-4"))
    if door.startswith("C/"):
        owner = diary.entries(door, "owner_in_fares_file")
        landlord = owner[0]["person"] if owner else "Mansour Al-Dosari"
        lwhy = ["building c is mansour's. the company only manages it: finds tenants, collects rent, keeps 7% (4-interviews.pdf, fares)."]
    elif ho and ho["day"] and ho["day"] <= day:
        landlord = ho["sale"]["person"]
        lwhy = [clause(diary, "contract-4b"), clause(diary, "lease-3"), f"handover was on {ho['day']}"]
    else:
        landlord = lease["data"].get("landlord", COMPANY)
        lwhy = [f"the lease names {landlord} as landlord ({cite(lease)})"]
    problems = []
    consent_missing = False
    for e in diary.entries(door, "buyer_consent_to_lease"):
        if not e["data"]["written"]:
            problems.append(f"the contract needs the buyer's written ok to rent before handover: {clause(diary, 'contract-4a')}"
                            f" we only have \"he agreed\" in the chat ({cite(e)}). {e['note']}"
                            " so i can't be sure the lease binds him. that's why this is only medium.")
            consent_missing = True
    rent = []
    if landlord != COMPANY and not door.startswith("C/"):
        for e in diary.entries(door, "rent_collected_by"):
            rent.append(f"but {e['data']['collector']} still collects the rent ({cite(e)})")
        for e in diary.entries(door, "rent_passed_on"):
            if not e["data"]["passed"]:
                rent.append(f"and nobody knows of any rent passed on to {landlord} ({cite(e)})")
        if rent:
            month = lease["data"].get("rent_month") or lease["data"].get("rent_year", 0) / 12
            start = ho["day"]
            feb_days = (dt.date(start.year, start.month % 12 + 1, 1) - start).days
            days_in = (dt.date(start.year, start.month % 12 + 1, 1) - dt.date(start.year, start.month, 1)).days
            rent.append(f"so the company owes {landlord} the rent from {start}: about {month * feb_days / days_in:,.0f}"
                        f" for the rest of that month ({feb_days} of {days_in} days, my own day-by-day split),"
                        f" then {month:,.0f} a month.")
        problems.append(f"the lease says the tenant must be told in writing where to pay: {clause(diary, 'lease-3')}"
                        " no file shows that this happened.")
    return {"tenant": {"answer": lease["person"], "sure": lease["confidence"], "why": why},
            "landlord": {"answer": landlord, "sure": "medium" if ((consent_missing and landlord != COMPANY) or door.startswith("C/")) else "high", "why": lwhy,
                         "rent": rent, "not known / problems": problems}}


def who_pays_repairs(diary, door, day, ho, tenant):
    building = door.split("/")[0]
    if not ho:
        if building == "C":
            return {"answer": "Mansour Al-Dosari (the owner)", "sure": "medium",
                    "why": ["fares: \"He pays for the repairs there.\" (4-interviews.pdf); saleh agreed (extra/saleh-answers.txt, answer 9)",
                            "the agreement itself is not in the files."]}
        if diary.entries(door, "owner_in_fares_file") or diary.entries(door, "marked_sold"):
            return {"answer": "not known from what i loaded", "sure": "low",
                    "why": ["this flat has a buyer, but i only typed in the contract facts for flat 12 in building a, so i don't know when the keys were handed over."]}
        return {"answer": f"{COMPANY} (not sold)", "sure": "medium", "why": ["no sale in any file, so the company still owns it and pays"]}
    hday = ho["day"]
    buyer = ho["sale"]["person"]
    if hday and hday <= day:
        ordinary = buyer
        one_year = dt.date(hday.year + 1, hday.month, hday.day)
        structural = COMPANY if day < one_year else buyer
        why = [clause(diary, "contract-5a"), clause(diary, "contract-5b"),
               f"handover was {hday}, so the company covers pipes and structure until {one_year}",
               clause(diary, "lease-2") + f" (the landlord is {buyer} since handover)"]
    else:
        ordinary = structural = COMPANY
        why = [f"before handover the company owns it and is the landlord: {clause(diary, 'lease-2')}"]
    answer = {"ordinary repairs and upkeep": ordinary,
              "structure, waterproofing, pipes and wiring inside walls/floors/ceilings": structural,
              "damage caused by the tenant or anyone living there": f"the tenant on the lease ({tenant})" if tenant else "n/a"}
    checks, mismatches = [], []
    details = {e["start"]: e for e in diary.entries(door, "repair_detail")}
    for r in diary.entries(door, "repair"):
        rd = d(r["start"])
        det = details.get(r["start"])
        if not det or rd > day:
            continue
        cat = det["data"]["category"]
        if hday and rd >= hday:
            should = COMPANY if (cat == "structural" and rd < dt.date(hday.year + 1, hday.month, hday.day)) else buyer
        else:
            should = COMPANY
        charged = r["data"]["charged_to"]
        ok = same_person({"name": charged}, {"name": should}) or charged == should
        checks.append(f"{r['start']}: \"{r['data']['problem']}\", {r['data']['cost']:,} sar, charged to {charged} ({cite(r)})."
                      f" it's a {det['data']['why']} ({cite(det)}), so by the contract {should} pays."
                      + ("" if ok else "  -> WRONG PERSON CHARGED."))
        if not ok:
            mismatches.append({"date": r["start"], "problem": r["data"]["problem"], "cost": r["data"]["cost"],
                               "charged": charged, "should": should})
        for e in diary.entries(door, "repair_decision"):
            if e["start"] == r["start"]:
                checks.append(f"why it was charged that way: saleh said send it to the owner ({cite(e)})")
    return {"answer": answer, "sure": "high", "why": why, "repairs on this flat": checks, "mismatches": mismatches}


def ask(diary, door, day, force_handover=None):
    ho = handover(diary, door, force_handover)
    ll = lease_and_landlord(diary, door, day, ho)
    tenant = ll["tenant"]["answer"] if ll else None
    return {"handover": ho, "owner": who_owned(diary, door, day, ho), "lived": who_lived(diary, door, day),
            "lease": ll, "repairs": who_pays_repairs(diary, door, day, ho, tenant)}


# ---------------------------------------------------------------- how many flats are sold

STEPS = [
    ("deposit", "deposit paid", "the customer paid a deposit. sales marks the flat sold here."),
    ("contract", "contract signed", "the buyer signed the sale contract and is now bound by it."),
    ("keys", "keys handed over", "the buyer has the keys. fares counts the flat as the buyer's from here."),
    ("paid", "paid in full", "the whole price is in the bank. mona counts the flat as sold here."),
    ("deed", "deed transferred", "the deed is in the buyer's name. only now does the contract make them the owner."),
]
WHO_SAYS = {"deposit": "sales", "keys": "fares", "paid": "mona"}


def _flat_steps(diary, door, u):
    """for one flat: which steps it has reached, how sure, and where that comes from."""
    sales = diary.entries(door, "marked_sold")
    money = diary.entries(door, "money_status")
    m = money[0] if money else None
    if not sales and not m:
        return None
    md = m["data"] if m else {}
    cancelled = diary.entries(door, "cancelled")
    buyers = list(dict.fromkeys(e["person"] for e in sales))
    steps = {}

    why = [f"sales marked it sold to {e['person']} on {e['start']} ({cite(e)})" for e in sales]
    if m:
        why.append(f"mona's list has {'a deposit' if md['money'] == 'deposit' else 'money paid'} for it ({cite(m)})")
    steps["deposit"] = (True, "high" if sales and m else "medium", why)

    if cancelled:
        c = cancelled[0]
        why = [f"cancelled on {c['start']} ({cite(c)})", f"mona: the 60,000 is not returned yet ({cite(m)})"]
        for k in ("contract", "keys", "paid", "deed"):
            steps[k] = (False, "high", why)
        return {"door": door, "brochure": u["brochure"], "buyers": buyers, "cancelled": True, "double": len(buyers) > 1, "steps": steps}

    signed = diary.entries(door, "contract_signed")
    if signed:
        steps["contract"] = (True, "high", [f"the signed contract, dated {signed[0]['start']} ({cite(signed[0])})"])
    elif md.get("contract") == "yes":
        steps["contract"] = (True, "medium", [f"mona: {'paid in full, so it was signed' if md['money'] == 'full' else 'contract signed'} ({cite(m)})"])
    elif md.get("contract") == "assumed":
        a = diary.entries(door, "contract_assumed")[0]
        steps["contract"] = (True, "medium", [
            f"{md['share']}% is paid ({cite(m)}). the contract asks for only 10% at signing, so a contract almost certainly exists.",
            f"saleh thinks so too, but hasn't checked ({cite(a)})"])
    else:
        steps["contract"] = (False, "medium", [f"mona: no contract yet ({cite(m)})" if m else "no contract in any file"])

    ho = handover(diary, door)
    keys = diary.entries(door, "keys_given")
    if ho and ho["best"]:
        steps["keys"] = (True, ho["best"]["confidence"], [f"keys on {ho['day']} ({cite(ho['best'])})"])
    elif keys:
        steps["keys"] = (True, "medium", [f"fares's file: keys on {keys[0]['start']} ({cite(keys[0])}). "
                                          "fares sometimes copies the planned date, but the keys themselves are recorded."])
    else:
        steps["keys"] = (False, "medium", ["fares's file has no key date, so the flat is still the company's in his file"])

    full = md.get("money") == "full"
    steps["paid"] = (full, "medium", [f"mona: {'paid in full' if full else (str(md['share']) + '% paid' if 'share' in md else 'only a deposit')} ({cite(m)})"]
                     if m else ["not on mona's list"])
    steps["deed"] = (bool(md.get("deed")), "medium", [f"mona: {'deed transferred' if md.get('deed') else 'no deed yet'} ({cite(m)})"]
                     if m else ["not on mona's list"])
    return {"door": door, "brochure": u["brochure"], "buyers": buyers, "cancelled": False, "double": len(buyers) > 1, "steps": steps}


def sold_steps(diary):
    """how many flats reached each step of a sale, as of the files (30 june 2026, mona's list 1 july).
    a flat that was cancelled still counts as a deposit, because sales still have it marked sold."""
    flats = []
    for u in diary.db.execute("select * from unit where building in ('A', 'B') order by building, cast(substr(brochure, 3) as integer)"):
        f = _flat_steps(diary, u["door"], u)
        if f:
            flats.append(f)
    out = []
    for key, label, means in STEPS:
        inside = [f for f in flats if f["steps"][key][0] and (key == "deposit" or not f["cancelled"])]
        sure = lowest(*[f["steps"][key][1] for f in inside]) if inside else "high"
        out.append({"key": key, "label": label, "means": means, "count": len(inside), "sure": sure, "who_says": WHO_SAYS.get(key),
                    "flats": [{"door": f["door"], "brochure": f["brochure"], "buyers": f["buyers"], "sure": f["steps"][key][1],
                               "why": f["steps"][key][2], "cancelled": f["cancelled"], "double": f["double"]} for f in inside]})
    return {"as_of": str(EXPORT_DATE), "steps": out, "suggested": "contract",
            "cancelled": [f["brochure"] for f in flats if f["cancelled"]],
            "double": [f["brochure"] for f in flats if f["double"]],
            "staff": {"sales": len({e["unit"] for e in diary.db.execute("select unit from entry where kind='marked_sold'")}),
                      "fares": len({e["unit"] for e in diary.db.execute("select unit from entry where kind='owner_in_fares_file' and unit not like 'C/%'")}),
                      "mona": sum(1 for f in flats if f["steps"]["paid"][0])}}


def sensitivity(diary, door, day):
    """would any answer change if a different handover date were the true one?"""
    ho = handover(diary, door)
    if not ho:
        return []
    base = ask(diary, door, day)
    out = []
    for cand in ho["candidates"]:
        alt = ask(diary, door, day, force_handover=str(cand))
        same = (alt["owner"]["answer"] == base["owner"]["answer"]
                and (alt["lease"] or {}).get("landlord", {}).get("answer") == (base["lease"] or {}).get("landlord", {}).get("answer")
                and alt["repairs"]["answer"] == base["repairs"]["answer"])
        out.append((cand, same))
    return out


# ---------------------------------------------------------------- printing

def show(title, block, indent="   "):
    print(f"\n{title}")
    ans = block["answer"]
    if isinstance(ans, dict):
        print(f"{indent}answer:")
        for k, v in ans.items():
            print(f"{indent}  - {k}: {v}")
    else:
        print(f"{indent}answer: {ans}")
    print(f"{indent}how sure: {block['sure']}")
    for key in ("why", "rent", "repairs on this flat", "other files", "not known / problems"):
        if block.get(key):
            print(f"{indent}{key}:")
            for line in block[key]:
                print(f"{indent}  - {line}")


def report(diary, ref, day):
    """print the answer in plain words: small letters, normal dates, a short answer first."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        _report(diary, ref, day)
    print(plain_words(buf.getvalue()), end="")


PLAIN = [
    ("how sure: high", "how sure: sure"), ("how sure: medium", "how sure: fairly sure"), ("how sure: low", "how sure: not sure"),
    ("   other files:", "   what the other files say:"), ("      other files:", "      what the other files say:"),
    ("not known / problems:", "problems:"),
    ("ordinary repairs and upkeep", "normal repairs"),
    ("structure, waterproofing, pipes and wiring inside walls/floors/ceilings", "pipes, walls and the building itself"),
    ("damage caused by the tenant or anyone living there", "damage by the person living there"),
    ("  -> wrong person charged.", " the wrong person was charged."),
    ("that's why this is only medium.", "that's why this is only fairly sure."),
    ("answers change", "the answer changes"),
    (" m2 ", " m² "),
]


def plain_words(text):
    text = text.lower()
    text = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b",
                  lambda m: f"{int(m.group(3))} {dt.date(int(m.group(1)), int(m.group(2)), 1).strftime('%b').lower()} {m.group(1)}", text)
    for a, b in PLAIN:
        text = text.replace(a, b)
    return text


def _report(diary, ref, day):
    door = diary.door(ref)
    u = diary.db.execute("select * from unit where door=?", (door,)).fetchone()
    name = f"flat {u['brochure'].split('-')[1]} in building {u['building']} (door {door.split('/')[1]})" if u["brochure"] \
        else f"building {u['building']}, door {door.split('/')[1]}"
    print(f"{name}, on {day}")
    res = ask(diary, door, day)
    rep = res["repairs"]["answer"]
    print("\nthe short answer")
    print(f"   owner: {res['owner']['answer']} ({SURE[res['owner']['sure']]})")
    lived = res["lived"]["answer"].replace(" (assumed)", ", assumed from the lease")
    print(f"   living there: {lived} ({SURE[res['lived']['sure']]})")
    sure = SURE[res["repairs"]["sure"]]
    if isinstance(rep, dict):
        normal = rep["ordinary repairs and upkeep"]
        walls = rep["structure, waterproofing, pipes and wiring inside walls/floors/ceilings"]
        if normal == walls:
            print(f"   repairs: {normal} pays for all repairs ({sure})")
        else:
            print(f"   repairs: {normal} pays for normal repairs, {walls} pays for pipes, walls and the building itself ({sure})")
    else:
        print(f"   repairs: {rep.split(' (')[0]} ({sure})")
    print("\nthe details, with where each part comes from")
    if u["brochure"]:
        print(f"\nhow i know which flat this is")
        print(f"   {u['how_matched']}: {u['area']:g} m2 in fares's file, {u['brochure_area']:g} m2 in the sales file.")
        for b, dr, how in diary.checks["matching"]:
            if dr == door and "agrees" in how.lower():
                print(f"   it also {how}.")
    if u["building"] == "C":
        print("   building c belongs to mansour al-dosari. we only manage it. this tool only has rules for a and b.")
    res = ask(diary, door, day)
    ho = res["handover"]
    if ho:
        print(f"\nkeys handed over: {ho['day'] or 'not yet'}")
        if ho["best"]:
            print(f"   from: {cite(ho['best'])}{'. ' + ho['best']['note'] if ho['best']['note'] else ''}")
        print(f"   planned date in the contract: {ho['planned']}. {clause(diary, 'contract-3')}")
        for k, why in ho["rejected"]:
            print(f"   not used: {k['start']} from {cite(k)}, because " + "; ".join(why))
    show("1. who owned it", res["owner"])
    show("2. who lived in it", res["lived"])
    if res["lease"]:
        show("   name on the lease", res["lease"]["tenant"], "      ")
        show("   landlord (the person the tenant deals with)", res["lease"]["landlord"], "      ")
    show("3. who was responsible for repairs", res["repairs"])
    sens = sensitivity(diary, door, day)
    if len(sens) > 1:
        print("\nwould the answer change if the other key date were true?")
        for cand, same in sens:
            print(f"   keys on {cand}: {'same answers' if same else 'ANSWERS CHANGE'}")
        if all(same for _, same in sens):
            print("   so the disputed key date doesn't matter for this question date.")
        else:
            print(f"   so on this date the answer depends on the disputed key date. i use {ho_day(diary, door)}"
                  " (the chat, written on the day), but treat the landlord and repair answers as medium at best.")
    bad = [q for q in diary.checks["quotes"] if q[0] != "found"]
    print(f"\nquotes checked against the files: {len(diary.checks['quotes']) - len(bad)} of {len(diary.checks['quotes'])} found"
          + ("" if not bad else f". problems: {bad}"))


def ho_day(diary, door):
    ho = handover(diary, door)
    return ho["day"] if ho else None


def timeline(diary, ref):
    door = diary.door(ref)
    print(f"diary for {door}")
    for e in diary.entries(door):
        if e["unit"] == "*":
            continue
        who = f" {e['person']}" if e["person"] else ""
        when = e["start"] or (f"(undated, file of {e['data']['as_of']})" if e["data"].get("as_of") else "(undated)")
        print(f"  {when:<12} {e['kind']:<22}{who}  [{e['confidence']}]  <- {cite(e)}")


def checks(diary):
    print("date formats (worked out from the data):")
    for f, (order, ex) in diary.checks["dates"].items():
        print(f"  {f}: {order} (e.g. {ex})")
    print("\nbrochure vs door numbers, anything not a plain match:")
    for b, dr, how in diary.checks["matching"]:
        print(f"  {b} = {dr}: {how}")
    print("\npeople warnings:")
    for p in diary.checks["people"]:
        print(f"  {p}")
    print("\nquotes:")
    for res, f, q in diary.checks["quotes"]:
        print(f"  [{res}] {f}: \"{q[:90]}{'...' if len(q) > 90 else ''}\"")


def main(argv=None):
    ap = argparse.ArgumentParser(description="answer who owned / lived in / repairs for a flat on a date")
    ap.add_argument("--unit", default="A-12", help="brochure number like A-12, or door like A/304")
    ap.add_argument("--date", default="2026-03-01")
    ap.add_argument("--timeline", action="store_true", help="print every diary line for the flat")
    ap.add_argument("--checks", action="store_true", help="print quote checks, matching and date formats")
    a = ap.parse_args(argv)
    diary = Diary().load()
    if a.checks:
        checks(diary)
    elif a.timeline:
        timeline(diary, a.unit)
    else:
        report(diary, a.unit, dt.date.fromisoformat(a.date))


if __name__ == "__main__":
    sys.exit(main())
