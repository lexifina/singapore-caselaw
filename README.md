# Singapore: court judgments in git

The judgments the Singapore courts publish on eLitigation ([www.elitigation.sg/gd](https://www.elitigation.sg/gd/)), one file and one commit per judgment, dated noon Singapore time on the decision day, with the court as the commit's author.

**What is in it now:** 15,582 judgments, decided up to 2026-11-26: the Court of Appeal, the High Court (General and Appellate Divisions), the Singapore International Commercial Court, the District and Magistrates' Courts. Files are `<court>/<year>/<year>-<court>-<number>.md` (`sgca/2024/2024-sgca-12.md` is [2024] SGCA 12), each with the citation, court, decision date, case number, coram and catchwords above the judgment text.

**Left out:** judgments of the Family Justice Courts (SGHCF, SGFC) and the Youth Court (SGYC), which concern families and children; and any page with no judgment text (listed in `data/no-text.txt`). No PDF and no OCR is used.

The text is eLitigation's web text, which the courts note "has undergone conversion" and may be subject to editorial corrections and redaction; the PDF on eLitigation is the print version.

## Licence

The judgments are the courts' material; the Singapore Judiciary's Terms of Use allow no commercial reuse without permission. This repository is private and non-commercial. Lexifina's own work (the history, commit messages, tables and tools) is CC0 1.0. See [LICENSE](LICENSE).

## Reproduce

`python -X utf8 tools/cl_fetch.py` reads the listing (`/gd/Home/Index?Filter=SUPCT&...&CurrentPage=N`, 10 judgments a page) and then each judgment page `/gd/s/<citation>`, oldest first, four requests in flight (no rate limit is stated), stopping on a 403 or a maintenance page. `python -X utf8 tools/cl_build.py --repo <dir>` writes the history with `git fast-import`; the judgment text is the page's `#divJudgement`, one paragraph per block. The code was written with Claude (claude-opus-5-5); no model wrote or changed any judgment text.
