"""Build singapore-caselaw: one file and one commit per published judgment, dated noon Singapore time on the decision day.

Usage: python -X utf8 cl_build.py --repo <dir> --branch main
"""
import argparse
import gzip
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

import lxml.html

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
import sso_parse as P  # noqa: E402  (block-text helper)

COMMITTER = "Lexifina <world-law@lexifina.com>"
PROTECTED = {"SGHCF", "SGFC", "SGYC", "SGFCR"}
COURTS = {
    "SGCA": "Court of Appeal", "SGHC": "High Court", "SGHCA": "Appellate Division of the High Court",
    "SGHCR": "High Court (Registrar)", "SGHC(I)": "Singapore International Commercial Court", "SGHCI": "Singapore International Commercial Court",
    "SGCA(I)": "Court of Appeal (international)", "SGDC": "District Court", "SGMC": "Magistrate's Court",
    "SGCAB": "Court of Appeal", "SGPC": "Privy Council", "SGPDPC": "Personal Data Protection Commission",
}


def clean(s):
    return re.sub(r"\s+", " ", (s or "").replace(" ", " ")).strip()


def parse(t):
    d = lxml.html.fromstring(t)
    j = d.xpath('//*[@id="divJudgement"]')
    if not j:
        return None
    body = P._text(j[0])

    def one(c):
        e = d.xpath(f'//*[contains(concat(" ",normalize-space(@class)," ")," {c} ")]')
        return clean(e[0].text_content()) if e else ""
    return {"body": body, "coram": one("HN-Coram"), "caseno": one("CaseNumber"),
            "catchwords": [c for c in (clean(x.text_content()) for x in d.xpath('//*[contains(@class,"catchwords")]')) if c]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--branch", default="main")
    a = ap.parse_args()
    idx = json.load(open(os.path.join(DATA, "index.json"), encoding="utf-8"))
    rows = sorted(idx, key=lambda r: (r["date"], r["cit"]))
    out = io.BytesIO()
    w = out.write
    n = skipped = prot = 0
    noj = []
    prev, sec = None, 0
    for r in rows:
        parts = r["cit"].split("_")
        court = parts[1].upper() if len(parts) > 2 else "SG"
        if court in PROTECTED:
            prot += 1
            continue
        p = os.path.join(DATA, "j", r["cit"] + ".html.gz")
        if r["date"] and r["date"] < "1970-01-02":
            noj.append(r["cit"] + " (decided " + r["date"] + ", before git's 1970 date floor)")
            continue
        if not os.path.exists(p) or not r["date"]:
            skipped += 1
            continue
        info = parse(gzip.open(p, "rt", encoding="utf-8").read())
        if not info or len(info["body"]) < 200:
            noj.append(r["cit"])
            continue
        sec = sec + 1 if r["date"] == prev else 0
        prev = r["date"]
        ts = int(datetime(*map(int, r["date"].split("-")), 4, 0, 0, tzinfo=timezone.utc).timestamp()) + sec
        year = parts[0]
        cslug = re.sub(r"[^a-z0-9]+", "", court.lower())
        path = f"{cslug}/{year}/{year}-{cslug}-{parts[-1].lower()}.md"
        cit = f"[{year}] {court} {parts[-1]}"
        cname = COURTS.get(court, court)
        head = [f"# {r['title']}", "", f"Citation: {cit}", f"Court: {cname}", f"Decision date: {r['date']}"]
        if info["caseno"] or r["caseno"]:
            head.append(f"Case number: {info['caseno'] or r['caseno']}")
        if info["coram"]:
            head.append(f"Coram: {info['coram']}")
        for c in info["catchwords"] or r["catchwords"]:
            head.append(f"Catchwords: {c.strip('[] ')}")
        text = "\n".join(head) + "\n\n" + info["body"] + "\n"
        b = text.encode("utf-8")
        msg = (f"{cit} {r['title']}\n\nKind: judgment\nDecided: {r['date']}\nCitation: {cit}\nCourt: {cname}\n"
               + (f"Case-number: {info['caseno'] or r['caseno']}\n" if (info['caseno'] or r['caseno']) else "")
               + f"Source: https://www.elitigation.sg/gd/s/{r['cit']}\n").encode("utf-8")
        w(f"commit refs/heads/{a.branch}\n".encode())
        w(f"author {cname} <{cslug}@judiciary.gov.sg.invalid> {ts} +0800\n".encode("utf-8"))
        w(f"committer {COMMITTER} {ts} +0800\n".encode())
        w(f"data {len(msg)}\n".encode() + msg + b"\n")
        w(f"M 100644 inline {path}\ndata {len(b)}\n".encode() + b + b"\n\n")
        n += 1
    docs = {}
    dd = os.path.join(HERE, "repo-docs")
    for fn in os.listdir(dd):
        docs[fn] = open(os.path.join(dd, fn), encoding="utf-8").read()
    docs["README.md"] = docs["README.md"].replace("{n}", f"{n:,}").replace("{last}", prev or "")
    docs["data/no-text.txt"] = "\n".join(noj) + "\n"
    for fn in ("cl_fetch.py", "cl_build.py"):
        docs[f"tools/{fn}"] = open(os.path.join(HERE, fn), encoding="utf-8").read()
    tsd = int(datetime.now(timezone.utc).replace(hour=4, minute=0, second=0, microsecond=0).timestamp())
    msg = f"README, licence and tools: {n:,} judgments\n\nKind: documents\n".encode()
    w(f"commit refs/heads/{a.branch}\nauthor {COMMITTER} {tsd} +0800\ncommitter {COMMITTER} {tsd} +0800\n".encode())
    w(f"data {len(msg)}\n".encode() + msg + b"\n")
    for fn in sorted(docs):
        b = docs[fn].encode("utf-8")
        w(f"M 100644 inline {fn}\ndata {len(b)}\n".encode() + b + b"\n")
    w(b"\n")
    if not os.path.isdir(os.path.join(a.repo, ".git")):
        subprocess.run(["git", "init", "-q", "-b", a.branch, a.repo], check=True)
    subprocess.run(["git", "-C", a.repo, "update-ref", "-d", f"refs/heads/{a.branch}"], stderr=subprocess.DEVNULL)
    r = subprocess.run(["git", "-C", a.repo, "fast-import", "--quiet", "--force"], input=out.getvalue())
    if r.returncode:
        sys.exit("fast-import failed")
    head = subprocess.run(["git", "-C", a.repo, "rev-parse", a.branch], capture_output=True, text=True).stdout.strip()
    print(json.dumps({"head": head, "judgments": n, "not_read_yet": skipped, "protected": prot, "no_text": len(noj)}))


if __name__ == "__main__":
    main()
