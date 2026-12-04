#!/usr/bin/env python3
"""
OPUS → EMLO + RDF converter
Usage: python converter.py OPUS_data_model.xlsx
"""

import datetime
import json
import re
import sys
import pandas as pd
from rdflib import Graph, Literal, Namespace, URIRef, RDF, RDFS, OWL, XSD
from rdflib.namespace import DCTERMS, SKOS
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

# namespaces
OPUS   = Namespace("https://opus-project.eu/ontology/")
SCHEMA = Namespace("https://schema.org/")
BIBO   = Namespace("http://purl.org/ontology/bibo/")
GEO    = Namespace("http://www.w3.org/2003/01/geo/wgs84_pos#")

BASE = {
    "letter": "https://opus-project.eu/letter/",
    "person": "https://opus-project.eu/person/",
    "place":  "https://opus-project.eu/place/",
    "inst":   "https://opus-project.eu/institution/",
    "agg":    "https://opus-project.eu/aggregation/",
    "kw":     "https://opus-project.eu/keyword/",
    "entity":    "https://opus-project.eu/political-entity/",
    "mention":   "https://opus-project.eu/mention/",
    "assertion": "https://opus-project.eu/assertion/",
    "doc":       "https://opus-project.eu/document/",
}

# proweniencja: skad pochodzi twierdzenie. Recznie zrobiony arkusz OPUS = "opus-manual";
# przyszle wyniki OCR/NER wchodza jako "ocr-<wersja>" / "nlp-<wersja>" i NIE dopisuja
# krawedzi wprost — ida przez opus:Mention / opus:Assertion, do weryfikacji przez czlowieka.
SOURCE_MANUAL = "opus-manual"

CERTAINTY = {
    "certain":     (None, None, None),
    "inferred":    (1, None, None),
    "uncertain":   (None, 1, None),
    "approximate": (None, None, 1),
}


# ── tiny utils ────────────────────────────────────────────────────────────────

def val(x):
    s = str(x).strip() if x is not None else ""
    return None if s in ("", "nan", "NaN", "None") else s

def split(x, sep="|"):
    v = val(x)
    return [p.strip() for p in v.split(sep) if p.strip()] if v else []

def pipe2semi(x):
    parts = split(x)
    return ";".join(parts) if parts else None

def uri(kind, local):
    return URIRef(BASE[kind] + re.sub(r"[^\w\-.]", "_", str(local)))

def clean_url(x):
    m = re.search(r"https?://[^\s\"'<>)]+", str(x or ""))
    return URIRef(m.group(0).rstrip(".,;")) if m else None

def dec(x):
    """Normalize a coordinate to a plain decimal string, or None if not numeric.
    Handles unicode minus (−) and stray degree symbols (°/∘) seen in the source data."""
    v = val(x)
    if not v:
        return None
    v = re.sub(r"[^\d.\-]", "", v.replace("−", "-"))  # unicode minus → '-', drop °/∘/spaces
    return v if re.fullmatch(r"-?\d+(\.\d+)?", v) else None

def parse_date(x):
    v = val(x)
    if not v:
        return None, None, None
    m = re.fullmatch(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", v)
    if not m:
        return None, None, None
    y, mo, d = m.group(1), m.group(2), m.group(3)
    if mo and not (1 <= int(mo) <= 12): return y, None, None
    if d  and not (1 <= int(d)  <= 31): return y, mo, None
    return y, mo, d

def certainty_flags(x):
    return CERTAINTY.get((val(x) or "").lower(), (None, None, None))

def is_letter_row(row):
    # prawdziwe ID to token bez spacji (np. Smith1_letter_7); odrzuca nagłówki grup ("…:")
    # i markery redakcyjne wklejone do kolumny ID ("Elisa until here", "BASIC KEYWORDS: …")
    v = val(row.get("letter_manifestation_ID"))
    return bool(v) and not v.endswith(":") and not re.search(r"\s", v)

def truthy(x):
    return (val(x) or "").lower() in ("true", "yes", "1", "tak", "x", "y")


# ── load ──────────────────────────────────────────────────────────────────────

def load(path, require_completed=False, require_checked=False, project_person=None):
    sheets = pd.read_excel(path, sheet_name=None, dtype=str)
    letters = sheets["Letter manifestations"]
    letters = letters[letters.apply(is_letter_row, axis=1)]
    # opcjonalne filtry po flagach workflow (kolumny mogą nie istnieć w starszych modelach)
    if require_completed and "is_completed" in letters.columns:
        letters = letters[letters["is_completed"].apply(truthy)]
    if require_checked and "is_checked" in letters.columns:
        letters = letters[letters["is_checked"].apply(truthy)]
    if project_person and "project_person" in letters.columns:
        letters = letters[letters["project_person"].apply(lambda v: val(v) == project_person)]
    letters = letters.reset_index(drop=True)
    return {
        "letters":      letters,
        "people":       sheets["People"],
        "places":       sheets["Places"],
        "institutions": sheets["Institutions"],
        "aggregations": sheets["Letter aggregations"],
        "people_forms": sheets["People Forms"],
        "places_forms": sheets["Places Forms"],
        # arkusze bytow politycznych — opcjonalne, starsze modele ich nie maja
        "political":       sheets.get("Political entities", pd.DataFrame()),
        "political_forms": sheets.get("Political entities Forms", pd.DataFrame()),
    }


# ── RDF ───────────────────────────────────────────────────────────────────────

def add_edge(g, subj, pred, obj, lid, role, certainty=None, source=SOURCE_MANUAL):
    """Krawedz + (tylko gdy jest co powiedziec) wezel opus:Assertion z kwalifikatorami.

    Wzorzec Wikidaty: krawedz prosta zawsze — to ona liczy sie w analizie sieciowej
    i mapuje sie 1:1 na relacje w LPG. Kwalifikatory (pewnosc, proweniencja) wisza
    na osobnym wezle ze stabilnym URI, nie na blank node — LPG blank node'ow nie umie
    zaadresowac, a przy re-imporcie dostawaly za kazdym razem inne id.
    """
    g.add((subj, pred, obj))
    cert = val(certainty)
    if (cert and cert.lower() != "certain") or source != SOURCE_MANUAL:
        a = uri("assertion", f"{lid}/{role}")
        g.add((a, RDF.type,      OPUS.Assertion))
        g.add((a, OPUS.about,    subj))
        g.add((a, OPUS.property, pred))
        g.add((a, OPUS.value,    obj))
        g.add((a, OPUS.source,   Literal(source)))
        if cert:
            g.add((a, OPUS.certainty, Literal(cert)))


def add_mention(g, letter_uri, lid, n, target, surface_form, source=SOURCE_MANUAL):
    """opus:Mention — wystapienie encji w tekscie listu.

    Dzis niesie tylko forme nazwy z arkuszy Forms. To ten sam wezel, do ktorego po OCR
    dopna sie offsety znakowe i wystapienia znalezione automatycznie — bez zmiany schematu
    i bez mieszania ich z tym, co zweryfikowal czlowiek (rozroznia opus:source).
    """
    m = uri("mention", f"{lid}/{n}")
    g.add((m, RDF.type,        OPUS.Mention))
    g.add((m, OPUS.inLetter,   letter_uri))
    g.add((m, OPUS.refersTo,   target))
    g.add((m, OPUS.source,     Literal(source)))
    if val(surface_form):
        g.add((m, OPUS.surfaceForm, Literal(surface_form)))
    g.add((letter_uri, OPUS.hasMention, m))
    return m


def add_document(g, letter_uri, lid, kind, raw_url):
    """opus:Document — wskaznik na skan / transkrypcje / rekord online.

    Tekst NIE wchodzi do grafu (blob w wezle zabija i wizualizacje, i import do Neo4j) —
    graf trzyma link. Przyszly OCR to kolejny Document kind="ocr" z opus:ocrEngine.
    """
    u = clean_url(raw_url)
    if not u:
        return None
    doc = uri("doc", f"{lid}/{kind}")
    g.add((doc, RDF.type,           OPUS.Document))
    g.add((doc, OPUS.documentKind,  Literal(kind)))
    g.add((doc, SCHEMA.contentUrl,  u))
    g.add((letter_uri, OPUS.hasDocument, doc))
    return doc


def build_rdf(d):
    demo = load_demo()
    g = Graph()
    for prefix, ns in [("opus", OPUS), ("schema", SCHEMA), ("dcterms", DCTERMS),
                       ("skos", SKOS), ("bibo", BIBO), ("geo", GEO), ("owl", OWL)]:
        g.bind(prefix, ns)

    # places
    for _, r in d["places"].iterrows():
        if not val(r.get("place_ID")): continue
        u = uri("place", r["place_ID"])
        g.add((u, RDF.type, SCHEMA.Place))
        if val(r.get("place_name")):
            g.add((u, RDFS.label, Literal(r["place_name"])))
        if url := clean_url(r.get("wikidata_url")):
            g.add((u, OWL.sameAs, url))
        if (lat := dec(r.get("latitude"))) is not None:
            g.add((u, GEO.lat,  Literal(lat, datatype=XSD.decimal)))
        if (lon := dec(r.get("longitude"))) is not None:
            g.add((u, GEO.long, Literal(lon, datatype=XSD.decimal)))
        if val(r.get("notes")):
            g.add((u, SKOS.note, Literal(r["notes"])))

    # people
    for _, r in d["people"].iterrows():
        if not val(r.get("person_ID")): continue
        u = uri("person", r["person_ID"])
        g.add((u, RDF.type, SCHEMA.Person))
        if val(r.get("person_name")):
            g.add((u, RDFS.label, Literal(r["person_name"])))
        if url := clean_url(r.get("wikidata_url")):
            g.add((u, OWL.sameAs, url))
        for field, pred in [("birthdate", SCHEMA.birthDate), ("deathdate", SCHEMA.deathDate)]:
            if val(r.get(field)) and re.fullmatch(r"\d{4}", val(r.get(field))):
                g.add((u, pred, Literal(val(r[field]), datatype=XSD.gYear)))
        for field, pred in [("birthplace_id", SCHEMA.birthPlace), ("deathplace_id", SCHEMA.deathPlace)]:
            if val(r.get(field)):
                g.add((u, pred, uri("place", r[field])))
        if val(r.get("role/title")):
            g.add((u, SCHEMA.jobTitle, Literal(r["role/title"])))
        if val(r.get("notes")):
            g.add((u, SKOS.note, Literal(r["notes"])))

    # institutions
    for _, r in d["institutions"].iterrows():
        if not val(r.get("institution_ID")): continue
        u = uri("inst", r["institution_ID"])
        g.add((u, RDF.type, SCHEMA.Organization))
        if val(r.get("institution_name")):
            g.add((u, SCHEMA.name, Literal(r["institution_name"])))
        if url := clean_url(r.get("wikidata_url")):
            g.add((u, OWL.sameAs, url))
        if val(r.get("location_ID")):
            g.add((u, SCHEMA.location, uri("place", r["location_ID"])))

    # people/places forms indexed by letter
    # political entities
    for _, r in d["political"].iterrows():
        eid = val(r.get("political_entity_ID"))
        if not eid:
            continue
        u = uri("entity", eid)
        g.add((u, RDF.type, OPUS.PoliticalEntity))
        if val(r.get("entity_name")):
            g.add((u, RDFS.label, Literal(r["entity_name"])))
        if url := clean_url(r.get("wikidata_url")):
            g.add((u, OWL.sameAs, url))
        for field, pred in [("start_date", SCHEMA.foundingDate), ("end_date", SCHEMA.dissolutionDate)]:
            v = val(r.get(field))
            if v and re.fullmatch(r"\d{4}", v):
                g.add((u, pred, Literal(v, datatype=XSD.gYear)))
        for field, pred, kind in [("founder_id", OPUS.founder, "person"),
                                  ("successor_id", OPUS.successor, "entity")]:
            if val(r.get(field)):
                g.add((u, pred, uri(kind, r[field])))
        if val(r.get("notes")):
            g.add((u, SKOS.note, Literal(r["notes"])))
        # 21 bytow bylo wczesniej modelowanych jako osoby i te rekordy DALEJ sa w People
        # (19 z nich jest uzywanych w listach) — jeden byt = dwa wezly w grafie.
        # ponytail: nie scalam cicho, tylko oznaczam; decyzja o usunieciu nalezy do zespolu
        if val(r.get("old_person_ID")):
            old = uri("person", r["old_person_ID"])
            g.add((u,   OPUS.supersedes,   old))
            g.add((old, OPUS.supersededBy, u))

    pf  = d["people_forms"].groupby("letter_manifestation_ID")
    plf = d["places_forms"].groupby("letter_manifestation_ID")
    ef  = (d["political_forms"].groupby("letter_manifestation_ID")
           if not d["political_forms"].empty else None)

    # letters
    for _, r in d["letters"].iterrows():
        lid = val(r.get("letter_manifestation_ID"))
        u = uri("letter", lid)
        g.add((u, RDF.type, OPUS.LetterManifestation))
        g.add((u, RDF.type, SCHEMA.CreativeWork))

        # date
        y, mo, d_ = parse_date(r.get("date_of_letter"))
        if y:
            date_str = y + (f"-{mo}" if mo else "") + (f"-{d_}" if d_ else "")
            dtype = XSD.date if (y and mo and d_) else XSD.gYear
            g.add((u, SCHEMA.dateCreated, Literal(date_str, datatype=dtype)))
        if val(r.get("date_as_marked")):
            g.add((u, OPUS.dateAsMarked, Literal(r["date_as_marked"])))
        inf, unc, approx = certainty_flags(r.get("date_of_letter_certainty"))
        if inf:   g.add((u, OPUS.dateIsInferred,    Literal(True, datatype=XSD.boolean)))
        if unc:   g.add((u, OPUS.dateIsUncertain,   Literal(True, datatype=XSD.boolean)))
        if approx:g.add((u, OPUS.dateIsApproximate, Literal(True, datatype=XSD.boolean)))

        # author / recipient / origin / destination — blank node for certainty
        for pid_field, cert_field, marked_field, pred, marked_pred in [
            ("author_ID",            "author_certainty",      "author_as_marked",      SCHEMA.author,          OPUS.authorAsMarked),
            ("recipient_ID",         "recipient_certainty",   "recipient_as_marked",   OPUS.recipient,         OPUS.recipientAsMarked),
        ]:
            if val(r.get(pid_field)):
                add_edge(g, u, pred, uri("person", r[pid_field]), lid,
                         pid_field.replace("_ID", ""), r.get(cert_field))
            if val(r.get(marked_field)):
                g.add((u, marked_pred, Literal(r[marked_field])))

        for pid_field, cert_field, pred, marked_pred in [
            ("origin_place_ID",      "origin_place_certainty",      SCHEMA.locationCreated, OPUS.originAsMarked),
            ("destination_place_ID", "destination_place_certainty", OPUS.destination,       OPUS.destinationAsMarked),
        ]:
            if val(r.get(pid_field)):
                add_edge(g, u, pred, uri("place", r[pid_field]), lid,
                         pid_field.replace("_place_ID", ""), r.get(cert_field))
        if val(r.get("origin_place_name")):
            g.add((u, OPUS.originAsMarked,      Literal(r["origin_place_name"])))
        if val(r.get("destination_place_name")):
            g.add((u, OPUS.destinationAsMarked, Literal(r["destination_place_name"])))

        # simple literals
        for field, pred in [
            ("abstract",        DCTERMS.abstract),
            ("incipit",         OPUS.incipit),
            ("notes",           SKOS.note),
            ("print_information", BIBO.edition),
            ("shelfmark",       BIBO.locator),
        ]:
            if val(r.get(field)):
                g.add((u, pred, Literal(r[field])))

        for lang in split(r.get("languages")):
            g.add((u, SCHEMA.inLanguage, Literal(lang)))

        # keywords → SKOS concepts
        kws = set(split(r.get("keywords_manual")) + split(r.get("keywords_aggregated")))
        for kw in kws:
            ku = uri("kw", kw.lower().replace(" ", "_"))
            g.add((ku, RDF.type,       SKOS.Concept))
            g.add((ku, SKOS.prefLabel, Literal(kw, lang="en")))
            g.add((u,  DCTERMS.subject, ku))

        for pid in split(r.get("people_mentioned_IDs")):
            g.add((u, SCHEMA.mentions, uri("person", pid)))
        for plid in split(r.get("places_mentioned_IDs")):
            g.add((u, SCHEMA.mentions, uri("place", plid)))
        for eid in split(r.get("political_entities_mentioned_IDs")):
            g.add((u, SCHEMA.mentions, uri("entity", eid)))

        if val(r.get("repository_ID")):
            g.add((u, DCTERMS.isPartOf, uri("inst", r["repository_ID"])))
        # dokumenty (skan / transkrypcja / rekord online) — graf trzyma linki, nie tekst
        for kind, field in [("scan", "scan"), ("transcription", "transcription"),
                            ("record", "letter_url")]:
            add_document(g, u, lid, kind, r.get(field))

        # Czytnik skanow. Kolumny opcjonalne — dopisz je do arkusza, kiedy beda skany:
        #   iiif_manifest    adres manifestu IIIF (wlasny, wygenerowany tools/make_iiif.py,
        #                    albo cudzy — z Bodleian, BL, Internet Archive)
        #   iiif_canvas      numer karty w tym manifescie, od 0; puste = pierwsza
        #   transcript_text  transkrypcja jako tekst; wtedy staje obok skanu w czytniku
        if val(r.get("iiif_manifest")):
            g.add((u, OPUS.iiifManifest, Literal(r["iiif_manifest"])))
        if val(r.get("iiif_canvas")):
            g.add((u, OPUS.iiifCanvas, Literal(r["iiif_canvas"])))
        if val(r.get("transcript_text")):
            g.add((u, OPUS.transcriptText, Literal(r["transcript_text"])))
        if (dm := demo.get(lid)):
            for key, prop in (("iiif", OPUS.iiifManifest), ("canvas", OPUS.iiifCanvas),
                              ("text", OPUS.transcriptText)):
                if dm.get(key) is not None:
                    g.set((u, prop, Literal(dm[key])))

        # formy nazw z arkuszy Forms → wezly opus:Mention (kotwica pod przyszly OCR)
        n = 0
        for grouped, id_col, form_col, kind in [
            (pf,  "person_ID",           "person_name_form",           "person"),
            (plf, "place_ID",            "place_name_form",            "place"),
            (ef,  "political_entity_ID", "political_entity_name_form", "entity"),
        ]:
            if grouped is None or lid not in grouped.groups:
                continue
            for _, f_row in grouped.get_group(lid).iterrows():
                if val(f_row.get(id_col)):
                    n += 1
                    add_mention(g, u, lid, n, uri(kind, f_row[id_col]), f_row.get(form_col))

    # aggregations
    for agg_id, grp in d["aggregations"].groupby("letter_aggregation_id"):
        if not val(agg_id): continue
        au = uri("agg", agg_id)
        g.add((au, RDF.type, OPUS.LetterAggregation))
        for _, r in grp.iterrows():
            if val(r.get("letter_manifestation_ID")):
                g.add((au, OPUS.hasManifestation, uri("letter", r["letter_manifestation_ID"])))

    return g


# ── LPG / Neo4j ───────────────────────────────────────────────────────────────

def _local(u):
    """Koncowka URI predykatu/klasy: schema:author → author, opus:hasMention → hasMention."""
    return re.split(r"[#/]", str(u).rstrip("/"))[-1]

def _rel_type(u):
    """hasMention → HAS_MENTION (konwencja Neo4j)."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", _local(u)).upper()

OURS = tuple(BASE.values())

# W RDF trzymamy obie strony (wygodna nawigacja), w LPG relacja jest przechodzona
# w obie strony sama z siebie — odwrotnosc to tylko podwojony stopien wezla w metrykach.
INVERSE_RELS = {"IN_LETTER", "SUPERSEDED_BY"}

def graph_to_lpg(g):
    """RDF → (wezly, relacje) dla LPG. Jeden model, dwa wyjscia — nie moga sie rozjechac.

    Zasady: obiekt z naszej przestrzeni nazw = relacja, obcy URI (wikidata, contentUrl)
    lub literal = wlasciwosc wezla. Wezly opus:Assertion nie trafiaja do LPG —
    ich kwalifikatory (certainty, source) laduja jako wlasciwosci na krawedzi,
    czyli tam, gdzie w LPG jest ich miejsce.
    """
    assertions = set(g.subjects(RDF.type, OPUS.Assertion))
    nodes, rels = {}, {}

    for s_, p_, o_ in g:
        if s_ in assertions:
            continue
        n = nodes.setdefault(str(s_), {"labels": set(), "props": {}})
        if p_ == RDF.type:
            n["labels"].add(_local(o_))
        elif isinstance(o_, URIRef) and str(o_).startswith(OURS):
            if (rt := _rel_type(p_)) in INVERSE_RELS:
                nodes.setdefault(str(o_), {"labels": set(), "props": {}})
                continue
            rels[(str(s_), rt, str(o_))] = {}
            nodes.setdefault(str(o_), {"labels": set(), "props": {}})
        else:
            key = _local(p_)
            prev = n["props"].get(key)
            n["props"][key] = f"{prev}|{o_}" if prev else str(o_)

    # kwalifikatory z opus:Assertion → wlasciwosci krawedzi
    for a in assertions:
        subj, pred, obj = (g.value(a, OPUS.about), g.value(a, OPUS.property), g.value(a, OPUS.value))
        key = (str(subj), _rel_type(pred), str(obj))
        if key in rels:
            for prop, target in [(OPUS.certainty, "certainty"), (OPUS.source, "source")]:
                if (v := g.value(a, prop)) is not None:
                    rels[key][target] = str(v)

    for n in nodes.values():
        n["labels"] = sorted(n["labels"]) or ["Resource"]
    return nodes, [{"start": k[0], "type": k[1], "end": k[2], **v} for k, v in rels.items()]


def dangling(g):
    """URI wskazywane przez krawedzie, ktore nie maja wlasnego rekordu (brak rdf:type).

    Zrodlo to brudne kolumny *_ID w OPUS: nazwa zamiast ID ("Republic of Venice"),
    ogon po ID ("person_235,"), zero-padding ("place_01"), literowki ("entity__37")
    oraz agregacje wskazujace na nieistniejace manifestacje. Nie naprawiamy tego zgadywaniem
    — raportujemy, bo poprawka nalezy do arkusza.
    """
    typed = set(g.subjects(RDF.type, None))
    return sorted({str(o) for o in g.objects() if isinstance(o, URIRef)
                   and str(o).startswith(OURS) and o not in typed})


def write_lpg(g, outdir):
    """nodes.csv + rels.csv + load.cypher (LOAD CSV przez APOC — etykiety sa dynamiczne)."""
    import csv
    from pathlib import Path
    out = Path(outdir); out.mkdir(parents=True, exist_ok=True)
    nodes, rels = graph_to_lpg(g)

    node_cols = ["uri", "labels"] + sorted({k for n in nodes.values() for k in n["props"]})
    with (out / "nodes.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, node_cols, extrasaction="ignore")
        w.writeheader()
        for u, n in nodes.items():
            # :Node na kazdym wezle — daje jeden indeks po uri zamiast jedenastu
            w.writerow({"uri": u, "labels": "|".join(n["labels"] + ["Node"]), **n["props"]})

    rel_cols = ["start", "type", "end"] + sorted({k for r in rels for k in r} - {"start", "type", "end"})
    with (out / "rels.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, rel_cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rels)

    (out / "load.cypher").write_text("""// Import do Neo4j. Katalog neo4j/ jest podmontowany jako import/ (patrz docker-compose.yml):
//   docker compose exec neo4j cypher-shell -u neo4j -p opusgraph -f /var/lib/neo4j/import/load.cypher
CREATE CONSTRAINT node_uri IF NOT EXISTS FOR (n:Node) REQUIRE n.uri IS UNIQUE;

// Wlasciwosci ida i jako onCreate, i jako onMatch. Inaczej ponowny import po zmianie danych
// tylko dopasowuje istniejace wezly i NIC nie aktualizuje — cicho, bez bledu.
LOAD CSV WITH HEADERS FROM 'file:///nodes.csv' AS row
WITH row, apoc.map.clean(row, ['uri', 'labels'], ['']) AS props
CALL apoc.merge.node(split(row.labels, '|'), {uri: row.uri}, props, props) YIELD node
RETURN count(node) AS nodes;

LOAD CSV WITH HEADERS FROM 'file:///rels.csv' AS row
MATCH (a:Node {uri: row.start}), (b:Node {uri: row.end})
WITH a, b, row, apoc.map.clean(row, ['start', 'type', 'end'], ['']) AS props
CALL apoc.merge.relationship(a, row.type, {}, props, b, props) YIELD rel
RETURN count(rel) AS rels;
""", encoding="utf-8")
    return len(nodes), len(rels)


KIND_ORDER = ["LetterManifestation", "Person", "Place", "PoliticalEntity", "Organization",
              "Concept", "Mention", "Document", "LetterAggregation"]

def _kind(labels):
    for k in ("LetterManifestation", "CreativeWork", "Person", "Place", "PoliticalEntity",
              "Organization", "Concept", "Mention", "Document"):
        if k in labels:
            return k
    return labels[0] if labels else "Resource"


# UWAGA, sprawdzone 2026-09-02: numery stron w kolumnie `edition` NIE zgadzaja sie z pierwszym
# wydaniem Pearsall Smitha z 1907 (skany w Internet Archive). Roznice rosna w obrebie tomu
# (t. I s. 271 -> faktycznie 226, s. 509 -> 405; t. II s. 409 -> 328), wiec to inne zlamanie
# tekstu, a nie przesuniecie o material wstepny. Automatyczne wyliczanie strony skanu z tego
# pola bylo by zgadywaniem i pokazywaloby zla karte, wiec go tu NIE MA. Zeby podpiac skany
# wydania, zespol musi najpierw powiedziec, z ktorego druku pochodza te numery.


def load_demo():
    """PRZYKLAD do klikania, nie dane — puste, opisane karty dla kilku listow.

    Zeby usunac: skasowac demo_scans.json i katalog site/iiif/, potem uruchomic konwerter
    ponownie. Kiedy pojawia sie prawdziwe skany, te same pola przychodza z arkusza OPUS
    (kolumny iiif_manifest, iiif_canvas, transcript_text).
    """
    from pathlib import Path
    p = Path(__file__).with_name("demo_scans.json")
    if not p.exists():
        return {}
    return {k: v for k, v in json.loads(p.read_text(encoding="utf-8")).items()
            if not k.startswith("_")}


def write_snapshot(g, path):
    """site/opus.json — caly korpus zamrozony do jednego pliku.

    Ten sam ksztalt, ktory serwis dostaje z Neo4j po bolcie, tylko statycznie: dzieki temu
    strona ma jedna sciezke kodu i dziala i lokalnie na zywej bazie, i na GitHub Pages bez
    zadnego backendu. 526 listow ze streszczeniami to ~470 kB, po gzipie ~90 kB — nie ma
    czego odpytywac na biezaco, to zamkniety korpus, a nie zywy system.
    """
    from pathlib import Path
    nodes, rels = graph_to_lpg(g)

    demo = load_demo()


    # relacje wychodzace z listu, pogrupowane po typie
    out = {}
    for r in rels:
        out.setdefault(r["start"], {}).setdefault(r["type"], []).append(r["end"])

    def nm(uid):
        n = nodes.get(uid)
        if not n:
            return uid.rstrip("/").rsplit("/", 1)[-1]
        p = n["props"]
        return (p.get("label") or p.get("name") or p.get("prefLabel") or p.get("surfaceForm")
                or uid.rstrip("/").rsplit("/", 1)[-1])

    def one(uid, typ, label=None):
        for x in out.get(uid, {}).get(typ, []):
            # miejsce musi byc prawdziwym rekordem Place: listy wskazuja tez na ID, ktorych
            # nie ma w arkuszu (place_01), a wtedy nazwa byla goly identyfikator
            if label and label not in nodes.get(x, {}).get("labels", []):
                continue
            return x
        return None

    letters = []
    for lid, n in nodes.items():
        if "LetterManifestation" not in n["labels"]:
            continue
        p, o = n["props"], out.get(lid, {})
        aid, rid = one(lid, "AUTHOR"), one(lid, "RECIPIENT")
        org = one(lid, "LOCATION_CREATED", "Place")
        dst = one(lid, "DESTINATION", "Place")
        docs = {}
        for x in o.get("HAS_DOCUMENT", []):
            dp = nodes.get(x, {}).get("props", {})
            if dp.get("contentUrl"):
                docs[dp.get("documentKind") or "document"] = dp["contentUrl"]
        letters.append({
            "id": lid,
            "date": p.get("dateCreated"), "marked": p.get("dateAsMarked"),
            "inf": p.get("dateIsInferred"), "unc": p.get("dateIsUncertain"),
            "apx": p.get("dateIsApproximate"),
            "incipit": p.get("incipit"), "lang": p.get("inLanguage"),
            "abstract": p.get("abstract"), "edition": p.get("edition"),
            "aid": aid, "a": nm(aid) if aid else None,
            "rid": rid, "r": nm(rid) if rid else None,
            "origin": nm(org) if org else None, "dest": nm(dst) if dst else None,
            "subjects": sorted({nm(x) for x in o.get("SUBJECT", [])}),
            "mentions": sorted({nm(x) for x in o.get("MENTIONS", [])}),
            # Wypelniane, gdy zespol poda material: `iiif` to URL manifestu (wlasny serwer
            # albo biblioteka), `canvas` to numer karty w tym manifescie, `scan` i `transcript`
            # to proste odnosniki z arkusza OPUS.
            "iiif": p.get("iiifManifest"), "canvas": p.get("iiifCanvas"),
            "text": p.get("transcriptText"),
            "scan": docs.get("scan"), "transcript": docs.get("transcription"),
        })
        if (d := demo.get(lid.rsplit("/", 1)[-1])):
            letters[-1].update(d)
    letters.sort(key=lambda l: l["date"] or "9999")

    # ile listow wyszlo z miejsca / do niego dotarlo — tyle, co liczy zapytanie w serwisie
    sent, got = {}, {}
    for lid in (l["id"] for l in letters):
        for typ, acc in (("LOCATION_CREATED", sent), ("DESTINATION", got)):
            for x in out.get(lid, {}).get(typ, []):
                if "Place" not in nodes.get(x, {}).get("labels", []):
                    continue
                acc[x] = acc.get(x, 0) + 1

    places = []
    for uid, n in nodes.items():
        if "Place" not in n["labels"] or not n["props"].get("lat"):
            continue
        if not (sent.get(uid) or got.get(uid)):
            continue
        places.append({"label": nm(uid),
                       "lat": float(n["props"]["lat"]), "lon": float(n["props"]["long"]),
                       "sent": sent.get(uid, 0), "got": got.get(uid, 0)})

    people = [{"id": uid, "label": nm(uid),
               "birthDate": n["props"].get("birthDate"), "deathDate": n["props"].get("deathDate"),
               "jobTitle": n["props"].get("jobTitle"), "sameAs": n["props"].get("sameAs"),
               "note": n["props"].get("note")}
              for uid, n in nodes.items() if "Person" in n["labels"]]

    data = {"generated": datetime.date.today().isoformat(),
            "letters": letters, "places": places, "people": people}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                          encoding="utf-8")
    return len(letters), len(places), Path(path).stat().st_size


# ── EMLO ─────────────────────────────────────────────────────────────────────


def load_mappings(path=None):
    """Load mapping config; fall back to empty list if file missing.
    Resolves next to this script so EMLO isn't silently emptied when run from another CWD."""
    from pathlib import Path as _Path
    p = _Path(path) if path else _Path(__file__).parent / "mappings.json"
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8"))


def load_emlo_lookup(path=None):
    """{opus_id: emlo_id} z emlo_lookup.json — tylko jednoznaczne trafienia.
    EMLO chce samo ID (`902358`), nie URL — bierzemy ostatni segment `emlo_short`.
    Brak pliku → pusty dict (kolumny EMLO ID zostaja puste, jak przed crosswalkiem)."""
    from pathlib import Path as _Path
    p = _Path(path) if path else _Path(__file__).parent / "emlo_lookup.json"
    if not p.exists():
        return {}
    return {r["opus_id"]: r["emlo_short"].rstrip("/").rsplit("/", 1)[-1]
            for r in json.loads(p.read_text(encoding="utf-8"))
            if r["match"] in ("wikidata", "name") and r["emlo_short"]}


def apply_letter_mapping(row, mapping, lookup=None, index=None):
    """Apply a single mapping rule to one OPUS row → one EMLO value."""
    t = mapping["transform"]
    field = mapping.get("opus_field")
    raw = row.get(field) if field else None

    if t == "direct":
        return val(raw)
    if t == "hardcoded":
        return mapping.get("value")
    if t == "pipe_to_semi":
        if field == "keywords_manual":
            return pipe2semi(raw) or pipe2semi(row.get("keywords_aggregated"))
        return pipe2semi(raw)
    if t == "is_print_p":
        v = val(raw) or val(row.get("print"))
        return "P" if v == "print" else None
    if t == "row_number":
        return None if index is None else index + 1
    if t == "emlo_id":
        lookup = lookup or {}
        ids = split(raw)
        # ponytail: puste sloty zostaja, zeby pozycje zgadzaly sie 1:1 z lista *_IDs z OPUS
        out = [lookup.get(i, "") for i in ids]
        return ";".join(out) if any(out) else None
    if t.startswith("date_"):
        y, mo, day = parse_date(raw)
        return {"date_year": y, "date_month": mo, "date_day": day}[t]
    if t.startswith("cert_"):
        inf, unc, app = certainty_flags(raw)
        return {"cert_inferred": inf, "cert_uncertain": unc, "cert_approximate": app}[t]
    return None


def build_emlo(d):
    mappings = load_mappings()
    lookup = load_emlo_lookup()
    letter_mappings = [m for m in mappings if m["entity"] == "letter"]

    letters_out = []
    for i, (_, r) in enumerate(d["letters"].iterrows()):
        row_out = {m["emlo_column"]: apply_letter_mapping(r, m, lookup, i) for m in letter_mappings}
        letters_out.append(row_out)

    places_lookup = dict(zip(d["places"]["place_ID"], d["places"]["place_name"]))

    people_out = []
    for _, r in d["people"].iterrows():
        if not val(r.get("person_ID")): continue
        name = val(r.get("person_name"))
        primary = name
        if name and "," not in name:
            parts = name.rsplit(" ", 1)
            if len(parts) == 2:
                primary = f"{parts[1]}, {parts[0]}"
        people_out.append({
            "NAME as appears in LETTER TAB":     name,
            "EMLO PERSON ID":                    lookup.get(val(r.get("person_ID"))),
            "PRIMARY NAME":                      primary,
            "BIRTH YEAR":                        val(r.get("birthdate")),
            "DEATH YEAR":                        val(r.get("deathdate")),
            "OCCUPATIONS, ROLES, and/or TITLES": val(r.get("role/title")),
            "GENERAL NOTES ON PERSON":           val(r.get("notes")),
            "RELATED RESOURCE NAME":             "Wikidata" if val(r.get("wikidata_url")) else None,
            "RELATED RESOURCE URL":              val(r.get("wikidata_url")),
            "Author ID from partner project":    val(r.get("person_ID")),
        })

    places_out = []
    for _, r in d["places"].iterrows():
        if not val(r.get("place_ID")): continue
        notes = val(r.get("notes")) or ""
        geonames = None
        if "geonames.org" in notes:
            m = re.search(r"https?://[^\s]+geonames[^\s)]+", notes)
            if m: geonames = m.group(0).rstrip(".,;)")
        places_out.append({
            "NAME OF PLACE as it appears in LETTERS TAB": val(r.get("place_name")),
            "EMLO place ID":                              lookup.get(val(r.get("place_ID"))),
            "TOWN, CITY, HAMLET, OR VILLAGE":            val(r.get("place_name")),
            "LATITUDE":                                   dec(r.get("latitude")),
            "LONGITUDE":                                  dec(r.get("longitude")),
            "GENERAL NOTES ON PLACE":                     notes or None,
            "RELATED RESOURCE NAME":                      "GeoNames" if geonames else ("Wikidata" if val(r.get("wikidata_url")) else None),
            "RELATED RESOURCE URL":                       geonames or val(r.get("wikidata_url")),
            "PLACE ID FROM PARTNER PROJECT":              val(r.get("place_ID")),
        })

    repos_out = []
    for _, r in d["institutions"].iterrows():
        if not val(r.get("institution_ID")): continue
        city = places_lookup.get(val(r.get("location_ID")))
        repos_out.append({
            "REPOSITORY NAME":            val(r.get("institution_name")),
            "EMLO place ID":              lookup.get(val(r.get("institution_ID"))),
            "PRIMARY NAME OF REPOSITORY": val(r.get("institution_name")),
            "CITY OR TOWN OF REPOSITORY": city,
            "RELATED RESOURCE NAME":      "Wikidata" if val(r.get("wikidata_url")) else None,
            "RELATED RESOURCE URL":       val(r.get("wikidata_url")),
        })

    return {
        "Letters":      pd.DataFrame(letters_out),
        "People":       pd.DataFrame(people_out),
        "Places":       pd.DataFrame(places_out),
        "Repositories": pd.DataFrame(repos_out),
    }


# Material wewnetrzny — skany, transkrypcje, manifesty IIIF — NIE moze trafic do arkusza
# dla EMLO. Ich model tego nie przyjmuje. Zyje to wylacznie w RDF i w serwisie, ale gdyby
# ktos kiedys dopisal regule mapowania, ten straznik zatrzyma konwersje zamiast wyslac
# arkusz z naszymi wewnetrznymi linkami.
_PRYWATNE_WARTOSCI = re.compile(r"iiif|docs\.google\.com|drive\.google\.com|manifest\.json", re.I)
_PRYWATNE_KOLUMNY = re.compile(r"\biiif\b|\bscan\b|transcript", re.I)


def assert_emlo_clean(tables):
    grzechy = []
    for sheet, df in tables.items():
        for col in df.columns:
            if _PRYWATNE_KOLUMNY.search(str(col)):
                grzechy.append(f"{sheet}: kolumna {col!r}")
            trafienia = df[col].astype(str).str.contains(_PRYWATNE_WARTOSCI, na=False)
            if trafienia.any():
                przyklad = df[col][trafienia].iloc[0]
                grzechy.append(f"{sheet}.{col}: {trafienia.sum()} wartosci, np. {str(przyklad)[:60]}")
    if grzechy:
        raise SystemExit("PRZERWANO: material wewnetrzny w arkuszu EMLO —\n  "
                         + "\n  ".join(grzechy))


def write_emlo(tables, path):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sheet_name, df in tables.items():
        ws = wb.create_sheet(sheet_name)
        ws.freeze_panes = "A2"
        ws.sheet_view.showGridLines = False
        for ci, col in enumerate(df.columns, 1):
            c = ws.cell(row=1, column=ci, value=col)
            c.font      = Font(name="Arial", bold=True, color="FFFFFF", size=9)
            c.fill      = PatternFill("solid", fgColor="2C3E50")
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.column_dimensions[get_column_letter(ci)].width = max(14, min(len(col), 28))
        ws.row_dimensions[1].height = 28
        for ri, (_, row) in enumerate(df.iterrows(), 2):
            bg = "ECF0F1" if ri % 2 == 0 else "FFFFFF"
            for ci, v in enumerate(row, 1):
                c = ws.cell(row=ri, column=ci, value=None if pd.isna(v) or v is None else v)
                c.font      = Font(name="Arial", size=9)
                c.fill      = PatternFill("solid", fgColor=bg)
                c.alignment = Alignment(vertical="top", wrap_text=True)
    wb.save(path)


# ── main ──────────────────────────────────────────────────────────────────────

def _selfcheck():
    lk = {"person_1": "1"}
    m = {"transform": "emlo_id", "opus_field": "f"}
    assert apply_letter_mapping({"f": "person_1"}, m, lk) == "1"
    assert apply_letter_mapping({"f": "person_1 | person_X"}, m, lk) == "1;"
    assert apply_letter_mapping({"f": "person_X"}, m, lk) is None
    assert apply_letter_mapping({"f": None}, m, lk) is None
    # LPG: kwalifikator z Assertion ma wyladowac na krawedzi, nie jako osobny wezel
    tg = Graph()
    l_, p_ = uri("letter", "l1"), uri("person", "p1")
    add_edge(tg, l_, SCHEMA.author, p_, "l1", "author", "inferred")
    nodes_, rels_ = graph_to_lpg(tg)
    assert [r["type"] for r in rels_] == ["AUTHOR"], rels_
    assert rels_[0]["certainty"] == "inferred" and rels_[0]["source"] == SOURCE_MANUAL
    assert not any("Assertion" in n["labels"] for n in nodes_.values())
    add_edge(tg, l_, OPUS.recipient, p_, "l1", "recipient")          # certain → bez Assertion
    assert len(list(tg.subjects(RDF.type, OPUS.Assertion))) == 1
    assert dangling(tg) == [str(l_), str(p_)]                        # nic nie ma rdf:type

    n = {"transform": "row_number"}
    assert apply_letter_mapping({}, n, lk, 0) == 1
    assert apply_letter_mapping({}, n, lk) is None


if __name__ == "__main__":
    _selfcheck()
    import argparse
    ap = argparse.ArgumentParser(description="OPUS → EMLO + RDF converter")
    ap.add_argument("opus", nargs="?", default="OPUS_data_model.xlsx")
    ap.add_argument("emlo", nargs="?", default="output_emlo.xlsx")
    ap.add_argument("rdf",  nargs="?", default="output_graph.ttl")
    ap.add_argument("--require-completed", action="store_true", help="tylko listy z is_completed")
    ap.add_argument("--require-checked",   action="store_true", help="tylko listy z is_checked")
    ap.add_argument("--project-person",    default=None, help="tylko listy danej osoby (project_person)")
    ap.add_argument("--lpg", default="neo4j", help="katalog na nodes.csv/rels.csv/load.cypher")
    a = ap.parse_args()
    path, emlo_out, rdf_out = a.opus, a.emlo, a.rdf

    print(f"Loading {path} …")
    d = load(path, a.require_completed, a.require_checked, a.project_person)

    print("Building RDF …")
    g = build_rdf(d)
    g.serialize(destination=rdf_out, format="turtle")

    print("Building LPG …")
    n_nodes, n_rels = write_lpg(g, a.lpg)
    n_let, n_pl, n_bytes = write_snapshot(g, "site/opus.json")

    print("Building EMLO …")
    tables = build_emlo(d)
    assert_emlo_clean(tables)
    write_emlo(tables, emlo_out)

    print(f"\nDone.")
    print(f"  Letters : {len(tables['Letters'])}")
    print(f"  People  : {len(tables['People'])}")
    print(f"  Places  : {len(tables['Places'])}")
    print(f"  Triples : {len(g)}")
    print(f"  LPG     : {n_nodes} wezlow / {n_rels} relacji")
    if dang := dangling(g):
        print(f"\n  UWAGA: {len(dang)} wiszacych referencji (ID z listow bez rekordu w arkuszach):")
        for x in dang[:10]:
            print(f"    - {x.rsplit('/', 1)[-1]}")
        if len(dang) > 10:
            print(f"    … i {len(dang) - 10} wiecej")
    print(f"  → {emlo_out}")
    print(f"  → {rdf_out}")
    print(f"  → {a.lpg}/nodes.csv, rels.csv, load.cypher")
    print(f"  → site/opus.json ({n_let} listow / {n_pl} miejsc / {n_bytes // 1024} kB)")
