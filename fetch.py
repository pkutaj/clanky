#!/usr/bin/env python3
"""clanky - daily crawl of academic articles: housing x young adults, West/comparative.
Candidates: OpenAlex (real metadata + abstracts, no hallucinated refs).
Judge: LLM (claude -p, haiku) keeps/rejects + tags region. Abstracts are never LLM-written.
State: articles.json (kept), seen.json (every id judged, incl. rejected)."""
import json, os, sys, subprocess, urllib.request, urllib.parse, datetime, time
D = os.path.dirname(os.path.abspath(__file__))
ART, SEEN, STATE = (f"{D}/{n}" for n in ("articles.json", "seen.json", "state.json"))
START = "2020-01-01"
MAILTO = "pavol.kutaj@clickhouse.com"
KEY = os.environ.get("OPENALEX_API_KEY", "")
MAX_REQ = int(os.environ.get("CLANKY_MAX_REQ", "40"))   # free tier ~100 req/day/IP
QUERIES = [
    '"young adults" housing', 'youth housing affordability', '"leaving the parental home"',
    '"generation rent" OR "housing wealth" millennials', 'intergenerational housing inequality young',
    '"housing" "young people" comparative Europe', 'young adults homeownership rental',
    'housing precarity emerging adulthood', '"living with parents" young adults housing',
]
CRITERIA = """Keep ONLY peer-reviewed-style academic journal articles where BOTH hold:
1. Topic is housing (affordability, tenure, renting, ownership, homelessness, living arrangements, leaving home, housing policy/wealth) AND the focus population is young adults / youth / millennials / Gen Z / emerging adults / younger generations.
2. Setting is Western (Europe, North America, Australia/NZ, UK/Ireland) or the article is explicitly comparative across countries including Western ones.
Reject: non-Western single-country studies, housing studies not about young people, student dorm engineering, clinical/health-only papers, editorials, errata."""

def get(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": f"clanky ({MAILTO})"}), timeout=60) as r:
                return json.load(r)
        except Exception as e:
            err = e; time.sleep(2 + 3 * i)
    raise err

def abstract(w):
    ii = w.get("abstract_inverted_index")
    if not ii: return ""
    pos = sorted((p, t) for t, ps in ii.items() for p in ps)
    return " ".join(t for _, t in pos)

def rec(w):
    src = (w.get("primary_location") or {}).get("source") or {}
    if src.get("type") != "journal": return None
    return {
        "id": w["id"], "title": (w.get("title") or "").strip(),
        "authors": [a["author"]["display_name"] for a in w.get("authorships", [])][:12],
        "date": w.get("publication_date") or "", "journal": src.get("display_name") or "",
        "link": w.get("doi") or (w.get("primary_location") or {}).get("landing_page_url") or w["id"],
        "abstract": abstract(w),
    }

# (openalex source id, needs keyword prefilter?) - dedicated housing journals: take everything, LLM filters
JOURNALS = [("S39476178", 0), ("S4210233941", 0), ("S6711362", 0), ("S24809831", 0), ("S4210204047", 0),
            ("S52853039", 0), ("S57862637", 0), ("S194468602", 0),
            ("S44090634", 1), ("S50366009", 1), ("S79946630", 1), ("S4210206495", 1)]

def journal_candidates(since, max_pages):
    out = {}
    for sid, kw in JOURNALS:
        f = f"primary_location.source.id:{sid},from_publication_date:{since},type:article,has_abstract:true"
        if kw: f += ",title_and_abstract.search:housing OR homeownership OR renting OR \"leaving home\""
        for page in range(1, max_pages + 1):
            p = {"filter": f, "per-page": 100, "page": page, "sort": "publication_date:desc", "mailto": MAILTO}
            if KEY: p["api_key"] = KEY
            try: res = get("https://api.openalex.org/works?" + urllib.parse.urlencode(p))
            except Exception as e:
                print("journal fetch fail", sid, e, file=sys.stderr); break
            for w in res.get("results", []):
                r = rec(w)
                if r: out[w["id"]] = r
            if len(res.get("results", [])) < 100: break
    return out

def candidates(since, budget, until=None):
    out, n = {}, 0
    for q in QUERIES:
        for page in (1, 2, 3):
            if n >= budget: return out
            f = f"from_publication_date:{since},{("to_publication_date:"+until+",") if until else ""}type:article,has_abstract:true,title_and_abstract.search:{q}"
            p = {"filter": f, "per-page": 100, "page": page, "sort": "publication_date:desc" if since != START else "relevance_score:desc", "mailto": MAILTO}
            if KEY: p["api_key"] = KEY
            try: res = get("https://api.openalex.org/works?" + urllib.parse.urlencode(p))
            except Exception as e:
                print("openalex fail", q, e, file=sys.stderr); n += 1; break
            n += 1
            for w in res.get("results", []):
                r = rec(w)
                if r: out[w["id"]] = r
            if len(res.get("results", [])) < 100: break
    return out

def judge(batch):
    items = [{"i": i, "title": a["title"], "journal": a["journal"], "abstract": a["abstract"][:900]} for i, a in enumerate(batch)]
    prompt = f"""{CRITERIA}

For each item return JSON only: a list of {{"i":int,"keep":bool,"region":"short tag e.g. UK, US, EU, AU, comparative"}}.
No prose, no code fence.

{json.dumps(items, ensure_ascii=False)}"""
    r = subprocess.run(["claude", "-p", "--model", "haiku", "--output-format", "text"], input=prompt, capture_output=True, text=True, timeout=300)
    txt = r.stdout.strip()
    s, e = txt.find("["), txt.rfind("]")
    return {x["i"]: x for x in json.loads(txt[s:e + 1])}

def load(p, d):
    return json.load(open(p)) if os.path.exists(p) else d

def main():
    arts, seen, st = load(ART, []), set(load(SEEN, [])), load(STATE, {})
    first = "last_run" not in st
    since = START if (first or "--seed" in sys.argv) else (datetime.date.fromisoformat(st["last_run"]) - datetime.timedelta(days=14)).isoformat()
    allc = {}
    if "--seed" in sys.argv:
        global QUERIES
        QUERIES = QUERIES[:4]
        for y in range(2020, datetime.date.today().year + 1):
            allc.update(candidates(f"{y}-01-01", MAX_REQ // 7, f"{y}-12-31"))
    else: allc = candidates(since, MAX_REQ)
    allc.update(journal_candidates(since, 8 if (first or "--seed" in sys.argv) else 1))
    cands = {k: v for k, v in allc.items() if k not in seen and v["title"] and v["abstract"]}
    print(f"since {since}: {len(cands)} new candidates")
    todo = list(cands.values()); kept = 0
    for i in range(0, len(todo), 20):
        b = todo[i:i + 20]
        try: v = judge(b)
        except Exception as e:
            print("judge fail, batch left unseen:", e, file=sys.stderr); continue
        for j, a in enumerate(b):
            seen.add(a["id"])
            if v.get(j, {}).get("keep"):
                a["region"] = v[j].get("region", ""); arts.append(a); kept += 1
        json.dump(sorted(seen), open(SEEN, "w")); json.dump(arts, open(ART, "w"), ensure_ascii=False)
    arts.sort(key=lambda a: a["date"], reverse=True)
    json.dump(arts, open(ART, "w"), ensure_ascii=False, indent=1)
    if "--seed" not in sys.argv: st["last_run"] = datetime.date.today().isoformat()
    json.dump(st, open(STATE, "w"))
    print(f"kept {kept}, total {len(arts)}")

main()
