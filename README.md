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
  <img alt="tests" src="https://img.shields.io/badge/tests-14%20passing-1f5a43">
</p>

---

## the problem

dar al-nakhla is a small real estate company with 3 buildings and 40 flats. the owner asks simple questions and gets different answers.

- **"how many flats did we sell?"** sales says 17, property management says 11, accounts says 8.
- **"who is responsible for this flat?"** everyone points at someone else.

nobody is lying. each person counts a different step: the deposit, the keys, or the full payment. the contract says the flat only changes owner when the deed moves. and their spreadsheets get typed over, use different flat numbers, and keep no history.

## the idea

every flat gets a **diary**. each thing that happens is written down once, with the real date and the file it came from. for example a deposit, a contract, keys handed over, a tenant moving in, or a repair.

to answer a question for a day, the tool reads the diary up to that day and follows the rules in the sale contract and the lease.

<p align="center">
  <img src="docs/screenshot.png" alt="the web page showing flat 12 in building a on 1 march 2026" width="820">
</p>

the web page shows three things for the flat and day you pick:

- **three answers:** the owner, who lives there, and who pays for repairs, each with how sure it is and where it came from.
- **watch out:** a short numbered list of problems found in the files, like a repair charged to the wrong person.
- **what happened:** everything that happened to the flat, in date order.

## how to run it

you only need python 3. nothing to install.

```bash
git clone https://github.com/miirzabaig/estate.git
cd estate

python3 diary.py                              # flat 12 in building a on 1 march 2026
python3 diary.py --unit a-12 --date 2026-02-05
python3 diary.py --unit a/304 --timeline      # everything that happened to the flat
python3 diary.py --checks                     # quote checks, flat numbers, date formats

python3 web.py                                # the web page, at http://127.0.0.1:8000
python3 -m unittest -v test_diary             # the tests
```

the tool uses `pdftotext` to check quotes in the pdfs. on a mac: `brew install poppler`. without it the tool still runs, but marks those quotes as "not checked".

## the answer for flat 12 on 1 march 2026

| question | answer | how sure |
|---|---|---|
| who owned it | **dar al-nakhla**, on paper. khalid al-harbi had the keys from 10 feb, but the deed only moved on 15 mar. | sure |
| who lived in it | **fahd nasser**, from 22 feb. his brother sami is still the name on the lease. | sure |
| landlord | **khalid al-harbi**, from the day he got the keys. | fairly sure, his ok to the lease was never written |
| who pays for repairs | **split.** khalid pays for normal repairs. the company pays for pipes, walls and the building itself until 10 feb 2027. | sure |

it also finds a mistake: the pipe leak on 26 feb was charged to khalid, but the contract says the company should pay. the full answer, with every source, is in [`answer-A12-2026-03-01.txt`](answer-A12-2026-03-01.txt).

## how it works

1. **reads the spreadsheets.** it works out the date format from the data, because one file writes day/month and the other month/day.
2. **matches flat numbers.** sales uses brochure numbers and property management uses door numbers. it matches them by floor and size, and finds where the brochure is wrong (flats 7 and 8 are swapped).
3. **checks every fact.** facts from the pdfs and the chat are in `facts.json`, each with an exact quote. the tool checks that each quote really is in its file. all 41 are found.
4. **matches people by id number, not phone.** two customers share one phone, and two different people have the same name.
5. **follows the contract and the lease,** and shows the rule it used.
6. **says how sure it is.** when two files give different key dates, it checks if that would change the answer.

## what's inside

```
diary.py          the diary and the rules
facts.json        facts from the pdfs and chat, with exact quotes
web.py            a small local web page
web/index.html    the page itself
test_diary.py     14 tests
input/            the company's original files
extra/            the owner's answers to my questions
docs/             steps 1 and 2 (pdf), step 3 notes, step 4 notes, screenshot
assets/           logo
```

## not done yet

- only flat 12 has its contract and lease typed in. for other flats the tool says "not known" and does not guess.
- facts from the chat and pdfs are typed in by hand. the tool checks the quotes, but a person still decides what each line means.
- it only reads. there is no screen yet to add a payment or hand over keys.
- shared owners (like three brothers who inherit one flat) are not built yet.

more detail is in [`docs/step-4.md`](docs/step-4.md).

## made by

**mirza baig**

<p>
  <a href="https://www.meetmirza.com/"><img alt="website" src="https://img.shields.io/badge/website-meetmirza.com-1f5a43"></a>
  <a href="https://www.linkedin.com/in/mirza-baig-590b1826b/"><img alt="linkedin" src="https://img.shields.io/badge/linkedin-mirza%20baig-a97c37"></a>
  <a href="https://github.com/MiirzaBaig"><img alt="github" src="https://img.shields.io/badge/github-miirzabaig-2a2723"></a>
</p>
