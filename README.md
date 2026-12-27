<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo-light.svg" alt="dar al-nakhla" width="520">
  </picture>
</p>

<p align="center">
  pick a flat and a day. see who owned it, who lived in it, and who had to pay for repairs.<br>
  every answer shows where it came from and how sure it is.
</p>

<p align="center">
  <img alt="python 3" src="https://img.shields.io/badge/python-3-1f5a43">
  <img alt="no dependencies" src="https://img.shields.io/badge/dependencies-none-a97c37">
  <img alt="tests" src="https://img.shields.io/badge/tests-34%20passing-1f5a43">
</p>

---

## the problem

dar al-nakhla is a small real estate company with 3 buildings and 40 flats. the owner, saleh, asks simple questions and gets different answers.

- "how many flats did we sell?" sales says 17, fares in property management says 11, and mona in accounts says 8.
- "who is responsible for this flat?" everyone points at someone else.

nobody is lying. each of them counts a different step of a sale: the deposit, the keys, or the full payment. on top of that, their spreadsheets get typed over, they use different flat numbers, and they keep no history.

## the idea

every flat gets a diary. each thing that happens is written down once, with the real date and the file it came from: a deposit, a contract, keys handed over, a tenant moving in, a repair.

to answer a question about a day, the tool reads the diary up to that day and follows the rules in the sale contract and the lease.

<p align="center">
  <img src="docs/screenshot.png" alt="the web page: the sold count at the top, then flat 12 in building a on 1 march 2026" width="820">
</p>

## how many flats are sold

this was saleh's first wish: one correct number on one screen. it's the first thing on the page.

| step | flats | who counts from here |
|---|---|---|
| deposit paid | 17 | sales |
| **contract signed** | **13** | my pick, because the buyer is bound from here |
| keys handed over | 11 | fares |
| paid in full | 8 | mona |
| deed transferred | 7 | the contract, which says the buyer only owns it from here |

so nobody was wrong. they just count from different steps. on the page you can tap a step to count from there, and open the list to see every flat in it, why it's there and where that comes from. flat 5 in a was cancelled and flat 9 in a was sold to two people, and both are marked.

## the answer for flat 12 on 1 march 2026

| question | answer | how sure |
|---|---|---|
| who owned it | **dar al-nakhla**, on paper. khalid al-harbi had the keys from 10 feb, but the deed only moved on 15 mar. | sure |
| who lived in it | **fahd nasser**, from 22 feb. his brother sami is still the name on the lease. | sure |
| landlord | **khalid al-harbi**, from the day he got the keys. | fairly sure, because his ok to the lease was never written down |
| who pays for repairs | **split.** khalid pays for normal repairs. the company pays for pipes, walls and the building itself until 10 feb 2027. | sure |

it also finds a mistake: the pipe leak on 26 feb was charged to khalid, but the contract says the company should pay. the full answer, with every source, is in [`answer-A12-2026-03-01.txt`](answer-A12-2026-03-01.txt).

for any flat and day, the page shows the three answers, a short "watch out" list of problems in the files, and everything that happened to the flat in date order.

## inspections

when someone moves in or out, fares walks through the flat and fills in an inspection on the page. each room is good, worn, damaged or missing, with notes and photos. then fares and the person moving both sign on the screen.

once someone signs, it's locked and can't be changed. if anyone edits it behind the scenes, the page shows a warning. when someone moves out, the page compares it with their move in and lists the rooms that got worse, which by the lease are the tenant's to pay.

an inspection is a form, not special code. each form is a small file in `forms/`. i added a second one, "keys handed out", without changing the code, to show that parking or complaints would work the same way.

<p align="center">
  <img src="docs/inspection.png" alt="a move in inspection, signed by both sides and sealed" width="620">
</p>

inspections are saved in `data/`, which is made the first time you use them.

## how to run it

you only need python 3. there's nothing to install.

```bash
git clone https://github.com/miirzabaig/estate.git
cd estate

python3 diary.py                              # flat 12 in building a on 1 march 2026
python3 diary.py --unit a-12 --date 2026-02-05
python3 diary.py --unit a/304 --timeline      # everything that happened to the flat
python3 diary.py --checks                     # quote checks, flat numbers, date formats

python3 web.py                                # the web page, at http://127.0.0.1:8000
python3 -m unittest -v test_diary test_records   # the tests
```

the tool uses `pdftotext` to check the quotes in the pdfs. on a mac, run `brew install poppler`. without it the tool still works, but marks those quotes as "not checked".

## how it works

1. it reads both spreadsheets and works out their date format from the data, because one writes day/month and the other month/day.
2. it matches sales's brochure numbers to fares's door numbers by floor and size. that's how it finds where the brochure is wrong (flats 7 and 8 are swapped).
3. facts from the pdfs, the chat and mona's list are in `facts.json`, each with an exact quote. the tool checks that every quote really is in its file. all 55 are found.
4. it matches people by their id number, never by phone, because two customers share one phone and two different people have the same name.
5. it follows the contract and the lease, and shows the rule it used for each answer.
6. it says how sure it is. when two files give different key dates, it checks whether that would change the answer.

## what's inside

```
diary.py          the diary, the rules and the sold count
facts.json        facts from the pdfs, the chat and mona's list, with exact quotes
web.py            a small local web page
web/index.html    the page itself
records.py        inspections and other forms: checking, signing, locking
forms/            one small file per form (inspection, keys handed out)
test_diary.py     19 tests for the diary, the rules and the sold count
test_records.py   15 tests for inspections and forms
input/            the company's original files
extra/            saleh's answers to my questions
docs/             steps 4 to 6, and the screenshots
assets/           logo
```

## not done yet

- only flat 12 has its contract and lease typed in. for other flats the tool says "not known" and doesn't guess.
- the sold count is for the date of the files. mona's list has no dates, so it can't say how many were sold on an older day.
- facts from the chat and the pdfs are typed in by hand. the tool checks the quotes, but a person still decides what each line means.
- apart from the forms, it only reads. there's no screen yet to add a payment.
- fares can't build a new form on a screen yet. for now it's a small file in `forms/`.
- there are no logins, so anyone using the page can sign under any name.
- shared owners, like three brothers who inherit one flat, aren't built yet.

there's more about each step in [`docs/`](docs/).

## made by

**mirza baig**

<p>
  <a href="https://www.meetmirza.com/"><img alt="website" src="https://img.shields.io/badge/website-meetmirza.com-1f5a43"></a>
  <a href="https://www.linkedin.com/in/mirza-baig-590b1826b/"><img alt="linkedin" src="https://img.shields.io/badge/linkedin-mirza%20baig-a97c37"></a>
  <a href="https://github.com/MiirzaBaig"><img alt="github" src="https://img.shields.io/badge/github-miirzabaig-2a2723"></a>
</p>
