"""records that people fill in: inspections now, and later keys, parking or complaints.

each kind of record is a form, described in a small json file in forms/. the code below
does not know what an inspection is. it only knows how to check a record against its form,
store it, sign it and lock it. so a new form (like keys) needs a new json file, not new code.

the few things that are about inspections only (comparing move out with move in) are at the bottom.
"""
import base64
import datetime as dt
import hashlib
import json
import re
import sqlite3
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
FORMS = HERE / "forms"
DATA = HERE / "data"
MAX_PHOTO = 3 * 1024 * 1024  # bytes, per photo
MAX_PHOTOS_PER_ROOM = 6
TYPES = {"text", "number", "date", "choice", "rooms"}


class Problem(ValueError):
    """something the person filling the form should fix. the message is shown to them."""


# ---------------------------------------------------------------- forms

def load_forms(folder=FORMS):
    forms = {}
    for p in sorted(folder.glob("*.json")):
        f = json.loads(p.read_text(encoding="utf-8"))
        check_form(f, p.name)
        forms[f["key"]] = f
    return forms


def check_form(f, name="form"):
    """a broken form file must never reach the people using it."""
    for k in ("key", "name", "version", "fields", "signatures"):
        if k not in f:
            raise ValueError(f"{name}: missing '{k}'")
    keys = [x["key"] for x in f["fields"]]
    if len(keys) != len(set(keys)):
        raise ValueError(f"{name}: two fields have the same key")
    if "date" not in keys:
        raise ValueError(f"{name}: every form needs a date field, so it can go in the flat's diary")
    for x in f["fields"]:
        if x["type"] not in TYPES:
            raise ValueError(f"{name}: field '{x['key']}' has an unknown type '{x['type']}'")
        if x["type"] == "choice" and not x.get("options"):
            raise ValueError(f"{name}: field '{x['key']}' needs options")
    roles = [s["role"] for s in f["signatures"]]
    if not roles or len(roles) != len(set(roles)):
        raise ValueError(f"{name}: needs at least one signature, each with its own role")


# ---------------------------------------------------------------- checking what people fill in

def clean(form, data):
    """check every field against the form. returns the cleaned data, or raises Problem."""
    out = {}
    for f in form["fields"]:
        v = data.get(f["key"])
        empty = v is None or v == "" or v == []
        if empty:
            if f.get("required"):
                raise Problem(f"please fill in: {f['label']}")
            continue
        t = f["type"]
        if t == "text":
            v = str(v).strip()[:2000]
        elif t == "number":
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise Problem(f"{f['label']} must be a number")
            v = int(v) if v.is_integer() else v
        elif t == "date":
            try:
                v = dt.date.fromisoformat(str(v)).isoformat()
            except ValueError:
                raise Problem(f"{f['label']} must be a date")
        elif t == "choice":
            if v not in f["options"]:
                raise Problem(f"{f['label']} must be one of: {', '.join(f['options'])}")
        elif t == "rooms":
            v = clean_rooms(f, v)
        out[f["key"]] = v
    return out


def clean_rooms(f, rooms):
    if not isinstance(rooms, list) or not rooms:
        raise Problem("add at least one room")
    out, names = [], set()
    for r in rooms:
        name = str(r.get("room", "")).strip().lower()
        if not name:
            raise Problem("every room needs a name")
        if name in names:
            raise Problem(f"the room '{name}' is there twice")
        names.add(name)
        cond = r.get("condition")
        if cond not in f["conditions"]:
            raise Problem(f"pick a condition for the {name}")
        photos = r.get("photos") or []
        if len(photos) > MAX_PHOTOS_PER_ROOM:
            raise Problem(f"at most {MAX_PHOTOS_PER_ROOM} photos for the {name}")
        out.append({"room": name, "condition": cond, "notes": str(r.get("notes", "")).strip()[:1000],
                    "photos": [str(p) for p in photos]})
    return out


# ---------------------------------------------------------------- storing

class Store:
    def __init__(self, folder=DATA, forms=None):
        self.folder = Path(folder)
        (self.folder / "files").mkdir(parents=True, exist_ok=True)
        self.forms = forms or load_forms()
        self.lock = threading.Lock()
        self.db = sqlite3.connect(self.folder / "records.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            create table if not exists record (
                id integer primary key, form text not null, form_version integer not null, form_copy text not null,
                flat text not null, date text not null, data text not null,
                status text not null default 'draft',   -- draft, signing, signed
                created_at text not null, changed_at text not null, fingerprint text);
            create table if not exists signature (
                record_id integer not null references record(id), role text not null, name text not null,
                image text not null, signed_at text not null, primary key (record_id, role));
            create table if not exists file (
                sha256 text primary key, kind text not null, size integer not null, added_at text not null);
            create table if not exists history (
                id integer primary key, record_id integer, what text not null, at text not null);
        """)

    @staticmethod
    def now():
        return dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")

    def _log(self, rid, what):
        self.db.execute("insert into history (record_id, what, at) values (?,?,?)", (rid, what, self.now()))

    # -- files (photos, signature images). stored by their content, so nothing can be swapped quietly
    def add_file(self, data_url):
        m = re.match(r"data:(image/(?:jpeg|png|webp));base64,(.+)$", data_url or "", re.S)
        if not m:
            raise Problem("photos must be jpg, png or webp")
        raw = base64.b64decode(m.group(2), validate=False)
        if len(raw) > MAX_PHOTO:
            raise Problem(f"a photo is too big (max {MAX_PHOTO // 1024 // 1024} mb)")
        sha = hashlib.sha256(raw).hexdigest()
        ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[m.group(1)]
        path = self.folder / "files" / f"{sha}.{ext}"
        with self.lock:
            if not path.exists():
                path.write_bytes(raw)
                self.db.execute("insert or ignore into file values (?,?,?,?)", (sha, m.group(1), len(raw), self.now()))
                self.db.commit()
        return f"{sha}.{ext}"

    def file_path(self, name):
        if not re.fullmatch(r"[0-9a-f]{64}\.(jpg|png|webp)", name or ""):
            return None
        p = self.folder / "files" / name
        return p if p.exists() else None

    # -- records
    def create(self, form_key, flat, data):
        form = self.forms.get(form_key)
        if not form:
            raise Problem(f"there is no form called '{form_key}'")
        d = clean(form, data)
        self._check_photos(d)
        with self.lock:
            cur = self.db.execute(
                "insert into record (form, form_version, form_copy, flat, date, data, created_at, changed_at)"
                " values (?,?,?,?,?,?,?,?)",
                (form_key, form["version"], json.dumps(form), flat, d["date"], json.dumps(d), self.now(), self.now()))
            self._log(cur.lastrowid, "created")
            self.db.commit()
            return cur.lastrowid

    def update(self, rid, data):
        with self.lock:
            r = self._row(rid)
            if r["status"] != "draft":
                raise Problem("someone has already signed this, so it can't be changed. start a new one instead.")
            form = json.loads(r["form_copy"])  # always the form as it was when this record started
            d = clean(form, data)
            self._check_photos(d)
            self.db.execute("update record set data=?, date=?, changed_at=? where id=?", (json.dumps(d), d["date"], self.now(), rid))
            self._log(rid, "changed")
            self.db.commit()

    def sign(self, rid, role, name, image):
        name = (name or "").strip()
        if not name:
            raise Problem("type the name of the person signing")
        img = self.add_file(image)
        with self.lock:
            r = self._row(rid)
            if r["status"] == "signed":
                raise Problem("this is already signed by everyone and locked")
            form = json.loads(r["form_copy"])
            roles = [s["role"] for s in form["signatures"]]
            if role not in roles:
                raise Problem(f"nobody signs this as '{role}'")
            if self.db.execute("select 1 from signature where record_id=? and role=?", (rid, role)).fetchone():
                raise Problem("this side has already signed")
            self.db.execute("insert into signature values (?,?,?,?,?)", (rid, role, name, img, self.now()))
            done = {x["role"] for x in self.db.execute("select role from signature where record_id=?", (rid,))}
            status = "signed" if set(roles) <= done else "signing"
            self.db.execute("update record set status=? where id=?", (status, rid))
            if status == "signed":
                self.db.execute("update record set fingerprint=? where id=?", (self._fingerprint(rid), rid))
            self._log(rid, f"signed by {role} ({name})")
            self.db.commit()

    def get(self, rid):
        r = self._row(rid)
        sigs = [dict(x) for x in self.db.execute("select role, name, image, signed_at from signature where record_id=? order by signed_at", (rid,))]
        out = dict(r)
        out["data"] = json.loads(r["data"])
        out["form_copy"] = json.loads(r["form_copy"])
        out["signatures"] = sigs
        out["intact"] = (r["status"] != "signed") or r["fingerprint"] == self._fingerprint(rid)
        out["history"] = [dict(x) for x in self.db.execute("select what, at from history where record_id=? order by id", (rid,))]
        return out

    def for_flat(self, flat):
        return [self.get(x["id"]) for x in self.db.execute("select id from record where flat=? order by date, id", (flat,))]

    def _row(self, rid):
        r = self.db.execute("select * from record where id=?", (rid,)).fetchone()
        if not r:
            raise Problem(f"there is no record number {rid}")
        return r

    def _check_photos(self, d):
        for room in d.get("rooms", []):
            for p in room["photos"]:
                if not self.file_path(p):
                    raise Problem(f"a photo for the {room['room']} is missing. please add it again.")

    def _fingerprint(self, rid):
        """a hash of everything that was signed. if anyone edits the database by hand, it stops matching."""
        r = self._row(rid)
        sigs = [tuple(x) for x in self.db.execute("select role, name, image, signed_at from signature where record_id=? order by role", (rid,))]
        blob = json.dumps([r["form"], r["form_version"], r["flat"], json.loads(r["data"]), sigs], sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()


# ---------------------------------------------------------------- inspections only

RANK = {"good": 0, "worn": 1, "damaged": 2, "missing": 3}


def compare(move_in, move_out):
    """what got worse between the move in and the move out inspection."""
    before = {r["room"]: r for r in move_in["data"]["rooms"]}
    after = {r["room"]: r for r in move_out["data"]["rooms"]}
    worse, same, notes = [], [], []
    for name, a in after.items():
        b = before.get(name)
        if not b:
            notes.append(f"the {name} was not checked at move in, so it can't be compared")
        elif RANK[a["condition"]] > RANK[b["condition"]]:
            worse.append({"room": name, "before": b["condition"], "after": a["condition"], "notes": a["notes"]})
        else:
            same.append(name)
    for name in before:
        if name not in after:
            notes.append(f"the {name} was checked at move in but not at move out")
    return {"worse": worse, "same": same, "notes": notes}


def move_pairs(records):
    """for each signed move out, the last signed move in before it, for the same flat."""
    ins = [r for r in records if r["form"] == "inspection" and r["status"] == "signed" and r["data"]["kind"] == "move in"]
    out = []
    for r in records:
        if r["form"] == "inspection" and r["status"] == "signed" and r["data"]["kind"] == "move out":
            before = [i for i in ins if i["date"] <= r["date"]]
            out.append((before[-1] if before else None, r))
    return out
