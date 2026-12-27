"""run with: python3 -m unittest -v test_records"""
import base64
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import records as R

PNG = "data:image/png;base64," + base64.b64encode(
    bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                  "1f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")).decode()


def inspection(kind, date, rooms, person="Fahd Nasser"):
    return {"kind": kind, "date": date, "person": person, "rooms": rooms}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = R.Store(Path(self.tmp.name))

    def tearDown(self):
        self.s.db.close()
        self.tmp.cleanup()

    def signed(self, kind, date, rooms):
        rid = self.s.create("inspection", "A/304", inspection(kind, date, rooms))
        self.s.sign(rid, "company", "Fares", PNG)
        self.s.sign(rid, "resident", "Fahd Nasser", PNG)
        return rid


class Forms(Base):
    def test_forms_load_and_are_valid(self):
        self.assertIn("inspection", self.s.forms)
        self.assertIn("keys", self.s.forms)  # a second form, added with a json file only

    def test_a_broken_form_is_refused(self):
        bad = {"key": "x", "name": "x", "version": 1, "fields": [{"key": "a", "label": "a", "type": "colour"}], "signatures": []}
        with self.assertRaises(ValueError):
            R.check_form(bad)

    def test_a_form_without_a_date_is_refused(self):
        bad = {"key": "x", "name": "x", "version": 1, "fields": [{"key": "a", "label": "a", "type": "text"}],
               "signatures": [{"role": "r", "label": "r"}]}
        with self.assertRaises(ValueError):
            R.check_form(bad)


class Filling(Base):
    def test_required_fields(self):
        with self.assertRaises(R.Problem):
            self.s.create("inspection", "A/304", {"kind": "move in", "date": "2026-02-22", "rooms": []})

    def test_condition_must_be_from_the_list(self):
        with self.assertRaises(R.Problem):
            self.s.create("inspection", "A/304", inspection("move in", "2026-02-22", [{"room": "kitchen", "condition": "fine"}]))

    def test_same_room_twice_is_refused(self):
        rooms = [{"room": "kitchen", "condition": "good"}, {"room": "Kitchen", "condition": "worn"}]
        with self.assertRaises(R.Problem):
            self.s.create("inspection", "A/304", inspection("move in", "2026-02-22", rooms))

    def test_photos_are_stored_by_content(self):
        name = self.s.add_file(PNG)
        self.assertTrue(self.s.file_path(name))
        self.assertEqual(name, self.s.add_file(PNG))  # same photo, same name, stored once
        with self.assertRaises(R.Problem):
            self.s.add_file("data:text/html;base64,PGgxPmhpPC9oMT4=")

    def test_the_keys_form_works_with_no_new_code(self):
        rid = self.s.create("keys", "A/304", {"date": "2026-02-10", "person": "Khalid Al-Harbi", "count": "2"})
        self.s.sign(rid, "resident", "Khalid Al-Harbi", PNG)
        r = self.s.get(rid)
        self.assertEqual(r["status"], "signed")
        self.assertEqual(r["data"]["count"], 2)


class Signing(Base):
    def test_draft_can_change_until_someone_signs(self):
        rid = self.s.create("inspection", "A/304", inspection("move in", "2026-02-22", [{"room": "kitchen", "condition": "good"}]))
        self.s.update(rid, inspection("move in", "2026-02-22", [{"room": "kitchen", "condition": "worn"}]))
        self.s.sign(rid, "company", "Fares", PNG)
        self.assertEqual(self.s.get(rid)["status"], "signing")
        with self.assertRaises(R.Problem):
            self.s.update(rid, inspection("move in", "2026-02-22", [{"room": "kitchen", "condition": "good"}]))

    def test_locked_when_both_sides_sign(self):
        rid = self.signed("move in", "2026-02-22", [{"room": "kitchen", "condition": "good"}])
        r = self.s.get(rid)
        self.assertEqual(r["status"], "signed")
        self.assertTrue(r["intact"])
        with self.assertRaises(R.Problem):
            self.s.sign(rid, "company", "Fares", PNG)

    def test_unknown_role_and_double_signing(self):
        rid = self.s.create("inspection", "A/304", inspection("move in", "2026-02-22", [{"room": "kitchen", "condition": "good"}]))
        with self.assertRaises(R.Problem):
            self.s.sign(rid, "landlord", "Khalid", PNG)
        self.s.sign(rid, "company", "Fares", PNG)
        with self.assertRaises(R.Problem):
            self.s.sign(rid, "company", "Someone else", PNG)

    def test_editing_the_database_by_hand_is_noticed(self):
        rid = self.signed("move in", "2026-02-22", [{"room": "kitchen", "condition": "good"}])
        db = sqlite3.connect(Path(self.tmp.name) / "records.db")
        changed = json.dumps(inspection("move in", "2026-02-22", [{"room": "kitchen", "condition": "damaged", "notes": "", "photos": []}]))
        db.execute("update record set data=? where id=?", (changed, rid))
        db.commit()
        db.close()
        self.assertFalse(self.s.get(rid)["intact"])

    def test_a_record_keeps_its_old_form_when_the_form_changes(self):
        rid = self.s.create("inspection", "A/304", inspection("move in", "2026-02-22", [{"room": "kitchen", "condition": "good"}]))
        self.s.forms["inspection"] = dict(self.s.forms["inspection"], version=2)
        self.assertEqual(self.s.get(rid)["form_version"], 1)
        self.assertEqual(self.s.get(rid)["form_copy"]["version"], 1)


class Comparing(Base):
    def test_move_out_shows_what_got_worse(self):
        self.signed("move in", "2026-02-22", [{"room": "kitchen", "condition": "good"}, {"room": "bathroom", "condition": "worn"}])
        self.signed("move out", "2026-12-31", [{"room": "kitchen", "condition": "damaged", "notes": "burn mark"},
                                               {"room": "bathroom", "condition": "worn"}, {"room": "balcony", "condition": "good"}])
        pairs = R.move_pairs(self.s.for_flat("A/304"))
        self.assertEqual(len(pairs), 1)
        diff = R.compare(*pairs[0])
        self.assertEqual([w["room"] for w in diff["worse"]], ["kitchen"])
        self.assertEqual(diff["same"], ["bathroom"])
        self.assertTrue(any("balcony" in n for n in diff["notes"]))

    def test_unsigned_inspections_are_not_compared(self):
        self.s.create("inspection", "A/304", inspection("move in", "2026-02-22", [{"room": "kitchen", "condition": "good"}]))
        self.signed("move out", "2026-12-31", [{"room": "kitchen", "condition": "damaged"}])
        before, after = R.move_pairs(self.s.for_flat("A/304"))[0]
        self.assertIsNone(before)


if __name__ == "__main__":
    unittest.main()
