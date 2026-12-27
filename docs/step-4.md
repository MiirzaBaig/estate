# step 4: the riskiest part

## what i built and why this part

my design keeps a diary for every flat (what happened, the real date, where we know it from) and works out "owner", "who lives there" and "who pays for repairs" from it with the contract and lease rules.

the riskiest part is that last step, turning messy, disagreeing facts into an answer for a date. the files disagree (keys on 1 feb or 10 feb, sami or fahd living there), and if the tool picks the wrong fact or applies a rule wrongly, every answer is quietly wrong. so i built exactly that part and tested it on unit 12 in building a.

## how to run

needs python 3 (tested on 3.14) and nothing else to install. `pdftotext` (poppler) is used to check the quotes in the pdfs. on a mac: `brew install poppler`. without it the tool still runs but marks pdf quotes as "not checked".

```
python3 diary.py                              # the question: flat 12 in building a on 1 march 2026
python3 diary.py --unit a-12 --date 2026-02-05
python3 diary.py --unit a/304 --timeline      # every diary line for the flat, with sources
python3 diary.py --checks                     # quote checks, flat matching, date formats, people warnings
python3 -m unittest -v test_diary             # 14 tests
```

the output for the main question is saved in `answer-A12-2026-03-01.txt`.

there's also a small optional web page on top of the same rules:

```
python3 web.py          # then open http://127.0.0.1:8000
```

each window on the buildings is one flat. click one, pick a day or drag the timeline, and you get the same answers as the command line, with the sources and how sure. it's plain html and the python standard library, no frameworks. it's only another way to look at the same answers, the rules are all in `diary.py`.

## the answer (unit 12 in building a = door 304, on 1 march 2026)

- **owned it:** dar al-nakhla, on paper. the contract says ownership only moves with full payment and the deed, and mona has those on 14 and 15 march. sure: high. khalid had the keys from 10 feb, so in practice it was his flat.
- **lived in it:** fahd nasser, sami's brother, from 22 feb, with no written ok. sami is still the tenant on the lease and still owes the rent. sure: high.
- **landlord:** khalid, from handover. sure: medium, because his ok to the lease was never written down. the company still collects the rent, so it owes khalid the rent from 10 feb.
- **repairs:** split. khalid pays ordinary repairs. the company pays for pipes, structure and waterproofing until 10 feb 2027. damage by whoever lives there falls on sami. sure: high. the 3,200 pipe leak on 26 feb was charged to khalid, which is wrong by the contract.
- the disputed key date (1 or 10 feb) doesn't change any of this for 1 march. the tool checks that itself.

## files

- `diary.py` reads the files, builds the diary in sqlite (in memory), and holds the rules.
- `facts.json` holds the facts i typed in by hand from the pdfs and the chat, each with exact quotes.
- `extra/saleh-answers.txt` holds saleh's answers from the email reply, used as a source.
- `input/` holds the original files from task.zip, unchanged.
- `test_diary.py` holds the tests.
- `web.py` and `web/index.html` are the optional web page.

## how it works

1. **spreadsheets are read directly** (standard library only). the date format of each file is worked out from the data: sales is day/month, fares is month/day.
2. **brochure numbers are matched to doors** floor by floor, by area. this finds the second floor swap (7 = 204, 8 = 203) and flags brochure 10 / door a/302, where the areas differ (142 vs 124). the contract ("unit 12 ... door 304") and the chat (lama on 8 = 203) are checked against the matching.
3. **facts from the pdfs and chat are typed in by hand** in `facts.json`. every quote is checked against the real file text. a quote that isn't found is shown as "not found", so i can't invent a source. right now every one of them is found.
4. **people are matched** on id number and loosely spelled names, never on phone. this flags khalid and noura sharing one phone, the two mohamed alotaibis, and omar's two numbers.
5. **when sources disagree,** both are kept. the tool says which one it used and why. order: signed documents, then accounts, then chat written on the day, then spreadsheets, then what people said.
6. **rules** come from the contract and lease points, and every answer quotes the point it used.
7. **how sure** is high, medium or low, with the reason written out. the tool also reruns the answer with each disputed key date to show whether the dispute matters. on 1 march it doesn't. on 5 feb it does, and the tool says so.

## what i assumed

- sami moved in on the day his lease started (1 jan). nothing says the exact day.
- "left ... on friday" in a message from sunday 22 feb means friday 20 feb.
- the pipe leak counts as "pipes inside walls" because the plumber said so (through fares).
- splitting the february rent by day is my own choice. the contract doesn't say how.
- everything mona says (payments, deed) is taken as true. there are no bank records or deed in the files.

## what i didn't do, and why

- **only flat 12 in building a has its documents typed in.** there is only one contract and one lease in the files. for other flats the tool only has the spreadsheets, and it says "not known from what i loaded" instead of guessing. mona's list for the other 16 sold flats isn't loaded yet. it would be the next thing, and it would give saleh the "how many sold" screen (17 / 13 / 11 / 8 / 7).
- **chat and pdf facts are typed by hand, not pulled out automatically.** the tool checks the quotes but can't read meaning from a chat message. a person still has to say "this line means fahd moved in". i think that's right for this business, but it's slow.
- **repair type is typed in by hand** (normal / structural / tenant damage). there's no automatic sorting.
- **building c** only has the basics (mansour owns it, mansour pays repairs) and is marked medium, because the management agreement isn't in the files.
- **no data entry.** the tool and the page only read. adding a payment or handing over keys would be the next screens. the web page is extra, the task said looks don't count, so i kept it small.
- **ownership shares** (the three brothers case from step 3) aren't built. the tool still assumes one buyer per flat.
