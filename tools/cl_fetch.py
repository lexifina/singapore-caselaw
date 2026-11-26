"""Read the Singapore courts' published judgments from eLitigation (www.elitigation.sg/gd), 4 requests in flight.

1. listing pages /gd/Home/Index?Filter=SUPCT&YearOfDecision=All&SortBy=DateOfDecision&CurrentPage=N (10 per page)
2. each judgment /gd/s/<citation>, oldest first, stored gzipped.
No stated rate limit; 4 in flight, back-off on 429/5xx, stop on 403/challenge.
"""
import gzip
import html as H
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
UA = "Mozilla/5.0 (compatible; LexifinaCorpus/1.0; +https://lexifina.com)"
BASE = "https://www.elitigation.sg"
LIST = "/gd/Home/Index?Filter=SUPCT&YearOfDecision=All&SortBy=DateOfDecision&CurrentPage={n}&SortAscending=False&PageSize=0&Verbose=False&SearchQueryTime=0&SearchTotalHits=0&SearchMode=True&SpanMultiplePages=False"
LOG = os.path.join(DATA, "progress.log")
INFLIGHT = 4
# Family Justice Courts and Youth Court: protected (family, children); not read or published.
PROTECTED = {"SGHCF", "SGFC", "SGYC", "SGFCR"}


def court(cit):
    p = cit.split("_")
    return p[1].upper() if len(p) > 2 else ""
stop = threading.Event()
lock = threading.Lock()
fails = [0]


def log(m):
    with lock, open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} {m}\n")


def get(path, tries=0):
    if stop.is_set():
        return None
    req = urllib.request.Request(BASE + path, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            b = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                b = gzip.decompress(b)
            st = r.status
    except urllib.error.HTTPError as e:
        st, b = e.code, b""
    except Exception as e:
        st, b = 0, repr(e).encode()
    if st == 403:
        stop.set()
        log(f"BLOCKED 403 {path}; stopping")
        return None
    if st == 404:
        return ""
    if st in (0, 429) or st >= 500:
        with lock:
            fails[0] += 1
            n = fails[0]
        if n > 12:
            stop.set()
            log(f"too many failures; stopping ({st} {path})")
            return None
        time.sleep(min(600, 30 * (2 ** min(tries, 4))))
        return get(path, tries + 1)
    with lock:
        fails[0] = 0
    t = b.decode("utf-8", "replace")
    if "Maintenance Notice" in t[:2000]:
        stop.set()
        log(f"maintenance page at {path}; stopping")
        return None
    return t


def parse_list(t):
    out = []
    for chunk in t.split('<div class="card col-12">')[1:]:
        m = re.search(r"href='/gd/s/([^']+)'.*?class=\"h5 gd-heardertext\">\s*(.*?)\s*</a>", chunk, re.S)
        if not m:
            continue
        cit, title = m.group(1), H.unescape(re.sub(r"\s+", " ", m.group(2))).strip()
        d = re.search(r'DecisionDate:&#34;(\d{4}-\d{2}-\d{2})', chunk)
        cn = re.search(r'class="case-num-link" data-searchparam="&#34;([^&]*)&#34;', chunk)
        cw = [H.unescape(re.sub(r"\s+", " ", x)).strip() for x in re.findall(r'class="gd-cw"[^>]*>\s*\[(.*?)\]\s*</a>', chunk, re.S)]
        out.append({"cit": cit, "title": title, "date": d.group(1) if d else "", "caseno": H.unescape(cn.group(1)) if cn else "",
                    "catchwords": cw})
    last = re.findall(r"CurrentPage=(\d+)&amp;[^\"]*\">Last<", t)
    return out, int(last[0]) if last else None


def main():
    os.makedirs(os.path.join(DATA, "list"), exist_ok=True)
    os.makedirs(os.path.join(DATA, "j"), exist_ok=True)
    with open(os.path.join(DATA, "fetch.pid"), "w") as f:
        f.write(str(os.getpid()))
    first = get(LIST.format(n=1))
    if first is None:
        return
    _, last = parse_list(first)
    log(f"listing: {last} pages")

    def page(n):
        p = os.path.join(DATA, "list", f"{n:05d}.json")
        if os.path.exists(p) and n > 30:  # recent pages shift as new judgments arrive: refetch the first 30
            return json.load(open(p, encoding="utf-8"))
        t = first if n == 1 else get(LIST.format(n=n))
        if t is None:
            return None
        rows, _ = parse_list(t)
        json.dump(rows, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        return rows

    with ThreadPoolExecutor(INFLIGHT) as ex:
        pages = list(ex.map(page, range(1, last + 1)))
    if stop.is_set():
        return
    allrows, seen = [], set()
    for rows in pages:
        for r in rows or []:
            if r["cit"] not in seen:
                seen.add(r["cit"])
                allrows.append(r)
    json.dump(allrows, open(os.path.join(DATA, "index.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    log(f"index: {len(allrows)} judgments")
    todo = [r for r in sorted(allrows, key=lambda r: (r["date"], r["cit"]))
            if not os.path.exists(os.path.join(DATA, "j", r["cit"] + ".html.gz")) and court(r["cit"]) not in PROTECTED]
    log(f"to read: {len(todo)}")
    done = [0]

    def one(r):
        t = get("/gd/s/" + r["cit"])
        if t is None:
            return
        p = os.path.join(DATA, "j", r["cit"] + ".html.gz")
        with gzip.open(p + ".tmp", "wt", encoding="utf-8") as f:
            f.write(t)
        os.replace(p + ".tmp", p)
        with lock:
            done[0] += 1
            n = done[0]
        if n % 500 == 0:
            log(f"read {n}/{len(todo)}")

    with ThreadPoolExecutor(INFLIGHT) as ex:
        list(ex.map(one, todo))
    log(f"finished: {done[0]} read" + (" (stopped)" if stop.is_set() else ""))


if __name__ == "__main__":
    main()
