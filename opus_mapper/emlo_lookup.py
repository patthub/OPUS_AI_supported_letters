#!/usr/bin/env python3
"""OPUS -> EMLO crosswalk.

Dopasowuje encje OPUS (People / Places / Institutions) do rekordow EMLO
z dumpow *.jsonl. Najpierw po Wikidacie (pewne), potem po nazwie
(znormalizowanej: bez dat, bez interpunkcji, tokeny posortowane -> odporne
na "Imie Nazwisko" vs "Nazwisko, Imie").

    python emlo_lookup.py [OPUS.xlsx] [out.csv] [out.json]
"""
import csv, json, re, sys, unicodedata
from collections import defaultdict
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent  # dumpy jsonl leza obok folderu opus_mapper
DUMPS = {
    "people": ROOT / "emlo_people_extended.jsonl",
    "locations": ROOT / "emlo_locations_extended.jsonl",
    "organizations": ROOT / "emlo_organizations_extended.jsonl",
}


def norm(s):
    """Klucz nazwy: bez diakrytykow, dat, interpunkcji; tokeny posortowane."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(fl|c|ca|b|d)\.?\s*\d{3,4}.*$", "", s)  # "fl. 1650", "c. 1600-1670"
    s = s.replace("'", "")  # d'Auvergne -> dauvergne (EMLO ma apostrof ASCII, OPUS unicode)
    s = re.sub(r"\d", "", s)
    s = re.sub(r"[^a-z ]", " ", s)
    return " ".join(sorted(t for t in s.split() if len(t) > 1))


def qid(url):
    m = re.search(r"(Q\d+)", str(url or ""))
    return m.group(1) if m else None


def load_dumps():
    """-> (by_qid, by_name), oba per plik zrodlowy."""
    by_qid, by_name = {}, {}
    for kind, path in DUMPS.items():
        rows = [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]
        q, n = {}, defaultdict(list)
        for r in rows:
            r["emlo_kind"] = kind
            if qid(r.get("wikidata_url")):
                q.setdefault(qid(r["wikidata_url"]), r)
            # miejsca: EMLO ma "Venice, Veneto, Italy" -> klucz z pierwszego segmentu
            key = norm(r["name"].split(",")[0] if kind == "locations" else r["name"])
            if key:
                n[key].append(r)
        by_qid[kind], by_name[kind] = q, n
    return by_qid, by_name


def match(name, wikidata, kinds, by_qid, by_name, min_tokens=1):
    """kinds = kolejnosc przeszukiwania dumpow. -> (method, hits)"""
    q = qid(wikidata)
    for kind in kinds:
        if q and q in by_qid[kind]:
            return "wikidata", [by_qid[kind][q]]
    key = norm(name)
    if len(key.split()) < min_tokens:
        # "James I", "Browne" -> jedno slowo trafia w dziesiatki inicjalow w EMLO
        return "name_too_generic", []
    hits = [r for kind in kinds for r in by_name[kind].get(key, [])]
    if len(hits) == 1:
        return "name", hits
    if hits:
        return "name_ambiguous", hits
    return "none", []


SHEETS = [
    # (arkusz, kolumna ID, kolumna nazwy, kolejnosc dumpow, min. tokenow do matchu po nazwie)
    ("People", "person_ID", "person_name", ("people", "organizations"), 2),
    ("Places", "place_ID", "place_name", ("locations",), 1),
    ("Institutions", "institution_ID", "institution_name", ("organizations", "people"), 2),
]
FIELDS = ["opus_sheet", "opus_id", "opus_name", "opus_wikidata", "match",
          "emlo_name", "emlo_url", "emlo_short", "emlo_wikidata", "emlo_candidates"]


def build(xlsx):
    by_qid, by_name = load_dumps()
    xl = pd.ExcelFile(xlsx)
    out = []
    for sheet, id_col, name_col, kinds, min_tokens in SHEETS:
        df = xl.parse(sheet)
        for _, row in df.iterrows():
            oid, name = row.get(id_col), row.get(name_col)
            if pd.isna(oid) or pd.isna(name):
                continue
            wd = row.get("wikidata_url")
            wd = None if pd.isna(wd) else str(wd).strip()
            method, hits = match(name, wd, kinds, by_qid, by_name, min_tokens)
            best = hits[0] if method in ("wikidata", "name") else None
            out.append({
                "opus_sheet": sheet,
                "opus_id": str(oid).strip(),
                "opus_name": str(name).strip(),
                "opus_wikidata": wd or "",
                "match": method,
                "emlo_name": best["name"] if best else "",
                "emlo_url": best["emlo_url"] if best else "",
                "emlo_short": best["emlo_short"] if best else "",
                "emlo_wikidata": (best.get("wikidata_url") or "") if best else "",
                "emlo_candidates": [
                    {"name": h["name"], "emlo_url": h["emlo_url"], "emlo_short": h["emlo_short"]}
                    for h in (hits if method == "name_ambiguous" else [])
                ],
            })
    return out


def write(rows, csv_path, json_path):
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({**r, "emlo_candidates": " | ".join(
                f"{c['name']} <{c['emlo_short']}>" for c in r["emlo_candidates"])})
    json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def selfcheck():
    assert norm("Gregorio Barbarigo") == norm("Barbarigo, Gregorio, 1625-1697")
    assert norm("Henry Bell") == norm("Bell, Henry, fl. 1650")
    assert norm("Henri de La Tour d’Auvergne") == norm("La Tour d'Auvergne, Henri de, 1611-1675")
    assert qid("https://www.wikidata.org/wiki/Q641") == "Q641" and qid(None) is None
    by_qid = {"k": {"Q1": {"name": "A"}}}
    by_name = {"k": defaultdict(list, {norm("Jan Kowalski"): [{"name": "B"}, {"name": "C"}]})}
    assert match("x", "…/Q1", ("k",), by_qid, by_name)[0] == "wikidata"
    assert match("Kowalski, Jan", None, ("k",), by_qid, by_name)[0] == "name_ambiguous"
    assert match("Nikt", None, ("k",), by_qid, by_name) == ("none", [])
    assert match("Browne", None, ("k",), by_qid, by_name, 2)[0] == "name_too_generic"


if __name__ == "__main__":
    selfcheck()
    xlsx = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "OPUS_data_model 20-07-2026.xlsx"
    csv_path = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "emlo_lookup.csv"
    json_path = Path(sys.argv[3]) if len(sys.argv) > 3 else HERE / "emlo_lookup.json"
    rows = build(xlsx)
    write(rows, csv_path, json_path)
    from collections import Counter
    for sheet, *_ in SHEETS:
        c = Counter(r["match"] for r in rows if r["opus_sheet"] == sheet)
        n = sum(c.values())
        print(f"{sheet:13} {n:4}  " + "  ".join(f"{k}={v}" for k, v in c.most_common()))
    print(f"-> {csv_path.name}, {json_path.name}")
