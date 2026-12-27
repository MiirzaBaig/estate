"""run with: python3 -m unittest -v test_diary  (from the step4 folder)"""
import datetime as dt
import unittest

import diary as D

DIARY = D.Diary().load()
A12 = DIARY.door("A-12")


def on(day, force=None):
    return D.ask(DIARY, A12, dt.date.fromisoformat(day), force_handover=force)


class Files(unittest.TestCase):
    def test_every_quote_is_really_in_its_file(self):
        bad = [q for q in DIARY.checks["quotes"] if q[0] != "found"]
        self.assertEqual(bad, [])

    def test_date_formats_are_worked_out_from_the_data(self):
        self.assertEqual(DIARY.checks["dates"]["2-sales-units.xlsx"][0], "day/month")
        self.assertEqual(DIARY.checks["dates"]["3-property-management.xlsx"][0], "month/day")

    def test_brochure_to_door(self):
        self.assertEqual(DIARY.door("A-12"), "A/304")
        self.assertEqual(DIARY.door("A-7"), "A/204")  # swapped on the second floor
        self.assertEqual(DIARY.door("A-8"), "A/203")
        self.assertEqual(DIARY.door("B-6"), "B/203")
        flagged = {(b, d) for b, d, how in DIARY.checks["matching"] if "areas differ" in how}
        self.assertEqual(flagged, {("A-10", "A/302")})
        self.assertFalse(any("DISAGREES" in how for _, _, how in DIARY.checks["matching"]))

    def test_people(self):
        self.assertTrue(D.same_person({"name": "Khalid Al-Harbi", "id4": "8830"}, {"name": "Khaled Alharbi", "id4": "8830"}))
        self.assertFalse(D.same_person({"name": "Khalid Al-Harbi", "id4": "8830"}, {"name": "Noura Al-Harbi", "id4": "2217"}))
        self.assertFalse(D.same_person({"name": "Mohammed Al-Otaibi", "id4": "1190"}, {"name": "Mohamed Alotaibi", "id4": "6605"}))
        text = " ".join(DIARY.checks["people"])
        self.assertIn("0112", text)       # khalid and noura share a phone
        self.assertIn("Otaibi", text)     # two different mohamed alotaibis


class Unit12OnFirstMarch(unittest.TestCase):
    def setUp(self):
        self.r = on("2026-03-01")

    def test_handover_is_the_real_key_day(self):
        self.assertEqual(self.r["handover"]["day"], dt.date(2026, 2, 10))

    def test_owner_on_paper_is_the_company(self):
        self.assertEqual(self.r["owner"]["answer"], D.COMPANY)

    def test_fahd_lives_there_sami_is_the_tenant(self):
        self.assertEqual(self.r["lived"]["answer"], "Fahd Nasser")
        self.assertEqual(self.r["lease"]["tenant"]["answer"], "Sami Nasser")

    def test_khalid_is_landlord_but_only_medium(self):
        self.assertEqual(self.r["lease"]["landlord"]["answer"], "Khalid Al-Harbi")
        self.assertEqual(self.r["lease"]["landlord"]["sure"], "medium")

    def test_repairs_are_split(self):
        a = self.r["repairs"]["answer"]
        self.assertEqual(a["ordinary repairs and upkeep"], "Khalid Al-Harbi")
        self.assertEqual(a["structure, waterproofing, pipes and wiring inside walls/floors/ceilings"], D.COMPANY)

    def test_the_pipe_was_charged_to_the_wrong_person(self):
        self.assertTrue(any("WRONG PERSON" in line for line in self.r["repairs"]["repairs on this flat"]))

    def test_disputed_key_date_does_not_change_this_answer(self):
        self.assertTrue(all(same for _, same in D.sensitivity(DIARY, A12, dt.date(2026, 3, 1))))


class OtherDates(unittest.TestCase):
    def test_before_handover_company_is_everything(self):
        r = on("2026-01-15")
        self.assertEqual(r["lease"]["landlord"]["answer"], D.COMPANY)
        self.assertEqual(r["lived"]["answer"], "Sami Nasser")
        self.assertEqual(r["repairs"]["answer"]["ordinary repairs and upkeep"], D.COMPANY)
        self.assertEqual(r["repairs"]["repairs on this flat"], [])  # the leak hasn't happened yet

    def test_between_the_two_key_dates_the_answer_depends_on_which_is_true(self):
        sens = dict(D.sensitivity(DIARY, A12, dt.date(2026, 2, 5)))
        self.assertFalse(sens[dt.date(2026, 2, 1)])

    def test_after_the_deed_khalid_owns_it(self):
        r = on("2026-03-20")
        self.assertEqual(r["owner"]["answer"], "Khalid Al-Harbi")
        self.assertEqual(r["owner"]["sure"], "medium")  # the deed date only comes from mona's list


if __name__ == "__main__":
    unittest.main()
