#!/usr/bin/env python3
"""
OPUS Converter Inspector — interaktywny widok mapowania i grafu RDF.
Uruchom: python app.py
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import gradio as gr
import networkx as nx
import pandas as pd
import plotly.graph_objects as go
from rdflib import BNode, Graph, URIRef


# ── konfiguracja ścieżek ──────────────────────────────────────────────────────

parser = argparse.ArgumentParser()
parser.add_argument("--opus",     default="OPUS_data_model 20-07-2026.xlsx")
parser.add_argument("--emlo",     default="output_emlo.xlsx")
parser.add_argument("--rdf",      default="output_graph.ttl")
parser.add_argument("--mappings", default="mappings.json")
parser.add_argument("--converter",default="converter.py")
parser.add_argument("--port", type=int, default=7860)
args = parser.parse_args()

OPUS_FILE      = Path(args.opus)
EMLO_FILE      = Path(args.emlo)
RDF_FILE       = Path(args.rdf)
MAPPINGS_FILE  = Path(args.mappings)
CONVERTER_FILE = Path(args.converter)


# ── definicja mapowania (matches converter.py) ────────────────────────────────

MAPPINGS = [
    # (encja, opus, emlo, rdf_predicate, uwagi)
    ("letter", "letter_manifestation_ID",       "LETTER ID from PARTNER PROJECT", "schema:identifier",     "LETTER Number puste — EMLO wygeneruje"),
    ("letter", "letter_in_collection",          "(brak — w RDF)",                 "dcterms:isPartOf",      "decyzja otwarta"),
    ("letter", "document_type.1 (było 'print')","PRINT or DIGITAL MANIFESTATION", "opus:manifestationType","'P' gdy 'print'; konflikt nazwy w OPUS"),
    ("letter", "date_of_letter",                "YEAR / MONTH / DAY DATE",        "schema:dateCreated",    "ISO → 3 kolumny"),
    ("letter", "date_of_letter_certainty",      "DATE INFERRED / UNCERTAIN / APPROX", "—",                  "'certain' = brak flag (default)"),
    ("letter", "date_as_marked",                "DATE AS MARKED ON LETTER",       "opus:dateAsMarked",     "1:1"),
    ("letter", "author_name",                   "AUTHOR",                         "schema:author",         "nazwa"),
    ("letter", "author_ID",                     "EMLO ID of AUTHOR (puste)",      "schema:author",         "OPUS ID ≠ EMLO ID"),
    ("letter", "author_as_marked",              "AUTHOR AS MARKED",               "opus:authorAsMarked",   "1:1"),
    ("letter", "author_certainty",              "AUTHOR INFERRED / UNCERTAIN",    "—",                     "'certain' = brak flag"),
    ("letter", "recipient_name",                "RECIPIENT",                      "opus:recipient",        "j.w. author"),
    ("letter", "recipient_ID",                  "EMLO ID of RECIPIENT (puste)",   "opus:recipient",        "j.w."),
    ("letter", "recipient_as_marked",           "RECIPIENT AS MARKED",            "opus:recipientAsMarked","1:1"),
    ("letter", "recipient_certainty",           "RECIPIENT INFERRED / UNCERTAIN", "—",                     "j.w."),
    ("letter", "origin_place_name",             "ORIGIN NAME",                    "schema:locationCreated","1:1 nazwa"),
    ("letter", "origin_place_ID",               "EMLO ID of ORIGIN PLACE (puste)","schema:locationCreated","OPUS ID ≠ EMLO ID"),
    ("letter", "— (do dodania w OPUS)",         "ORIGIN AS MARKED (puste)",       "opus:originAsMarked",   "decyzja: czy origin_place_name to forma kanoniczna?"),
    ("letter", "origin_place_certainty",        "ORIGIN INFERRED / UNCERTAIN",    "—",                     "'certain' = brak flag"),
    ("letter", "destination_place_name",        "DESTINATION NAME",               "opus:destination",      "1:1 nazwa"),
    ("letter", "destination_place_ID",          "EMLO ID of DESTINATION PLACE",   "opus:destination",      "—"),
    ("letter", "— (do dodania w OPUS)",         "DESTINATION AS MARKED (puste)",  "opus:destinationAsMarked","j.w."),
    ("letter", "destination_place_certainty",   "DESTINATION INFERRED / UNCERTAIN","—",                    "j.w."),
    ("letter", "languages",                     "LANGUAGES",                      "schema:inLanguage",     "| → ;"),
    ("letter", "incipit",                       "INCIPIT",                        "opus:incipit",          "1:1"),
    ("letter", "abstract",                      "ABSTRACT",                       "dcterms:abstract",      "1:1"),
    ("letter", "keywords_manual",               "KEYWORDS",                       "dcterms:subject",       "GŁÓWNE ŹRÓDŁO"),
    ("letter", "keywords_aggregated",           "KEYWORDS (fallback)",            "dcterms:subject",       "DEPRECATED (puste w OPUS)"),
    ("letter", "people_mentioned_names",        "PEOPLE MENTIONED",               "schema:mentions",       "| → ;"),
    ("letter", "places_mentioned_names",        "(brak — tylko RDF)",             "schema:mentions",       "EMLO nie przewiduje"),
    ("letter", "political_entities_mentioned_names","(brak — nieobsługiwane)",    "—",                     "EMLO nie przewiduje; RDF do dodania"),
    ("letter", "repository_name",               "REPOSITORY",                     "dcterms:isPartOf",      "1:1"),
    ("letter", "shelfmark",                     "SHELFMARK",                      "bibo:locator",          "1:1"),
    ("letter", "print_information",             "PRINTED or DIGITAL COPY DETAILS","bibo:edition",          "1:1"),
    ("letter", "letter_url",                    "RELATED RESOURCE URL",           "schema:url",            "URIRef w RDF"),
    ("letter", "notes",                         "NOTES ON LETTER",                "skos:note",             "1:1"),
    ("letter", "(brak — wstawiamy)",            "MS MANIFESTATION (puste)",       "—",                     "decyzja z RAM; było ALS"),

    ("person", "person_ID",                     "Author ID from partner project", "schema:identifier",     "OPUS ID"),
    ("person", "person_name",                   "NAME + PRIMARY NAME",            "schema:name",           "reformat 'Surname, Forename'"),
    ("person", "wikidata_url",                  "RELATED RESOURCE URL",           "owl:sameAs",            "_clean_uri"),
    ("person", "birthdate",                     "BIRTH YEAR",                     "schema:birthDate",      "xsd:gYear"),
    ("person", "deathdate",                     "DEATH YEAR",                     "schema:deathDate",      "xsd:gYear"),
    ("person", "role/title",                    "OCCUPATIONS, ROLES, and/or TITLES","schema:jobTitle",     "1:1"),
    ("person", "notes",                         "GENERAL NOTES ON PERSON",        "skos:note",             "1:1"),

    ("place", "place_ID",                       "PLACE ID FROM PARTNER PROJECT",  "schema:identifier",     "OPUS ID"),
    ("place", "place_name",                     "TOWN, CITY, HAMLET",             "schema:name",           "1:1"),
    ("place", "wikidata_url",                   "RELATED RESOURCE URL",           "owl:sameAs",            "_clean_uri"),
    ("place", "latitude",                       "LATITUDE",                       "geo:lat",               "xsd:decimal"),
    ("place", "longitude",                      "LONGITUDE",                      "geo:long",              "xsd:decimal"),
    ("place", "notes",                          "GENERAL NOTES ON PLACE",         "skos:note",             "ekstrakcja GeoNames z tekstu"),

    ("institution", "institution_ID",           "(brak)",                         "schema:identifier",     "—"),
    ("institution", "institution_name",         "REPOSITORY NAME",                "schema:name",           "1:1"),
    ("institution", "wikidata_url",             "RELATED RESOURCE URL",           "owl:sameAs",            "1:1"),
    ("institution", "location_ID",              "CITY OR TOWN OF REPOSITORY",     "schema:location",       "lookup z arkusza Places"),
]


# ── ładowanie danych ──────────────────────────────────────────────────────────

def load_opus():
    df = pd.read_excel(OPUS_FILE, sheet_name="Letter manifestations", dtype=str)
    ids = df["letter_manifestation_ID"].astype(str)
    # ten sam filtr co converter.is_letter_row: token bez spacji, nie nagłówek grupy ("…:")
    return df[df["letter_manifestation_ID"].notna() &
              ~ids.str.endswith(":") &
              ~ids.str.contains(r"\s", regex=True)].reset_index(drop=True)

def load_emlo():
    return pd.read_excel(EMLO_FILE, sheet_name="Letters", dtype=str)

def load_graph():
    g = Graph()
    g.parse(str(RDF_FILE), format="turtle")
    return g


print("Ładowanie danych…")
opus_letters = load_opus()
emlo_letters = load_emlo()
rdf_graph    = load_graph()
LETTER_IDS = sorted(opus_letters["letter_manifestation_ID"].dropna().tolist())
PERSON_CHOICES = (["Wszyscy"] + sorted(opus_letters["project_person"].dropna().unique().tolist())
                  if "project_person" in opus_letters.columns else ["Wszyscy"])
print(f"  OPUS letters: {len(opus_letters)}")
print(f"  EMLO letters: {len(emlo_letters)}")
print(f"  RDF triples : {len(rdf_graph)}")


# ── tab 1: mapowanie ──────────────────────────────────────────────────────────

def mapping_df(category):
    df = pd.DataFrame(MAPPINGS, columns=["Encja", "Pole OPUS", "Pole EMLO", "Predykat RDF", "Uwagi"])
    if category != "Wszystkie":
        df = df[df["Encja"] == category].reset_index(drop=True)
    return df


# ── tab 2: inspekcja listu ────────────────────────────────────────────────────

def shorten_uri(u, ns_map):
    s = str(u)
    for prefix, ns in ns_map.items():
        if s.startswith(ns):
            return f"{prefix}:{s[len(ns):]}"
    return s

NS_MAP = {
    "opus":    "https://opus-project.eu/ontology/",
    "schema":  "https://schema.org/",
    "dcterms": "http://purl.org/dc/terms/",
    "skos":    "http://www.w3.org/2004/02/skos/core#",
    "bibo":    "http://purl.org/ontology/bibo/",
    "geo":     "http://www.w3.org/2003/01/geo/wgs84_pos#",
    "owl":     "http://www.w3.org/2002/07/owl#",
    "rdf":     "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs":    "http://www.w3.org/2000/01/rdf-schema#",
    "person":  "https://opus-project.eu/person/",
    "place":   "https://opus-project.eu/place/",
    "letter":  "https://opus-project.eu/letter/",
    "inst":    "https://opus-project.eu/institution/",
    "kw":      "https://opus-project.eu/keyword/",
}

# nazwy zamiast ID — graf czytaja ludzie, nie maszyny
LABEL_PREDS = tuple(URIRef(u) for u in (
    "http://www.w3.org/2000/01/rdf-schema#label",   # Person / Place
    "https://schema.org/name",                      # Organization
    "http://www.w3.org/2004/02/skos/core#prefLabel",# Keyword
))

OPUS_VALUE = URIRef("https://opus-project.eu/ontology/value")
OPUS_CERT  = URIRef("https://opus-project.eu/ontology/certainty")

def entity_label(u):
    """Nazwa encji (kolumna B arkuszy People/Places/…). Fallback: skrocone URI."""
    if isinstance(u, URIRef):
        for pred in LABEL_PREDS:
            v = rdf_graph.value(u, pred)
            if v:
                return str(v)
    return shorten_uri(u, NS_MAP)


def inspect_letter(letter_id):
    if not letter_id:
        empty = pd.DataFrame(columns=["Pole", "Wartość"])
        return empty, empty, pd.DataFrame(columns=["Predykat", "Obiekt"])

    # OPUS
    opus_match = opus_letters[opus_letters["letter_manifestation_ID"] == letter_id]
    opus_rows = []
    if not opus_match.empty:
        for k, v in opus_match.iloc[0].items():
            if pd.notna(v) and str(v).strip():
                opus_rows.append((k, str(v)))
    opus_df = pd.DataFrame(opus_rows, columns=["Pole", "Wartość"])

    # EMLO (po LETTER ID from PARTNER PROJECT)
    emlo_match = emlo_letters[emlo_letters["LETTER ID from PARTNER PROJECT"] == letter_id]
    emlo_rows = []
    if not emlo_match.empty:
        for k, v in emlo_match.iloc[0].items():
            if pd.notna(v) and str(v).strip():
                emlo_rows.append((k, str(v)))
    emlo_df = pd.DataFrame(emlo_rows, columns=["Pole", "Wartość"])

    # RDF
    letter_uri = URIRef(f"https://opus-project.eu/letter/{letter_id}")
    triples = []
    for s, p, o in rdf_graph.triples((letter_uri, None, None)):
        p_short = shorten_uri(p, NS_MAP)
        if isinstance(o, BNode):
            # blank node (autor/odbiorca/miejsce) — pokaz nazwe + pewnosc zamiast hasha
            v, c = rdf_graph.value(o, OPUS_VALUE), rdf_graph.value(o, OPUS_CERT)
            o_short = (entity_label(v) if v else "—") + (f" ({c})" if c else "")
        else:
            o_short = entity_label(o) if isinstance(o, URIRef) else str(o)
        if len(o_short) > 120:
            o_short = o_short[:117] + "…"
        triples.append((p_short, o_short))
    # blank nodes — dodaj ich pełną strukturę pod każdym wpisem
    for s, p, o in list(rdf_graph.triples((letter_uri, None, None))):
        if not isinstance(o, URIRef):
            try:
                for s2, p2, o2 in rdf_graph.triples((o, None, None)):
                    triples.append((f"  └─ {shorten_uri(p2, NS_MAP)}",
                                    entity_label(o2) if isinstance(o2, URIRef) else str(o2)))
            except Exception:
                pass
    triples_df = pd.DataFrame(triples, columns=["Predykat", "Obiekt / wartość"])

    return opus_df, emlo_df, triples_df


# ── tab 3: graf RDF (ego network) ─────────────────────────────────────────────

NODE_COLORS = {
    "letter":  "#5B9BD5",
    "person":  "#70AD47",
    "place":   "#ED7D31",
    "inst":    "#7030A0",
    "kw":      "#A5A5A5",
    "literal": "#FFD966",
    "other":   "#BFBFBF",
}

def node_type(uri_str):
    for kind in ["letter", "person", "place", "inst", "kw"]:
        if f"opus-project.eu/{kind}/" in uri_str:
            return kind
    return "other"

def render_graph(letter_id, max_neighbors):
    if not letter_id:
        fig = go.Figure()
        fig.add_annotation(text="Wybierz list aby zobaczyć graf",
                           xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False)
        return fig

    G = nx.DiGraph()
    letter_uri = URIRef(f"https://opus-project.eu/letter/{letter_id}")

    def label(node):
        s = str(node)
        if isinstance(node, URIRef):
            return entity_label(node)
        return s[:40] + ("…" if len(s) > 40 else "")

    def ntype(node):
        if not isinstance(node, URIRef):
            return "literal"
        return node_type(str(node))

    G.add_node(str(letter_uri), label=label(letter_uri), type=ntype(letter_uri), title=str(letter_uri))

    added = 0
    for s, p, o in rdf_graph.triples((letter_uri, None, None)):
        if added >= max_neighbors:
            break

        # rozwiń blank node — pokaż jego cele zamiast samego węzła
        if not isinstance(o, URIRef) and not isinstance(o, type(URIRef(""))):
            # blank node — przepuść po jego trójkach
            try:
                inner_triples = list(rdf_graph.triples((o, None, None)))
                if inner_triples:
                    # weź pierwszy obiekt z blank node jako "real target"
                    for _, p2, o2 in inner_triples:
                        if added >= max_neighbors:
                            break
                        node_id = str(o2)
                        if not G.has_node(node_id):
                            G.add_node(node_id, label=label(o2), type=ntype(o2), title=str(o2))
                        # etykieta krawędzi łączy oba predykaty
                        edge_label = f"{shorten_uri(p, NS_MAP)} / {shorten_uri(p2, NS_MAP)}"
                        G.add_edge(str(s), node_id, label=edge_label)
                        added += 1
                    continue
            except Exception:
                pass

        node_id = str(o)
        if not G.has_node(node_id):
            G.add_node(node_id, label=label(o), type=ntype(o), title=str(o))
        G.add_edge(str(s), node_id, label=shorten_uri(p, NS_MAP))
        added += 1

    # rozkład pozycji
    if len(G) > 1:
        pos = nx.spring_layout(G, k=1.5, iterations=80, seed=42)
    else:
        pos = {n: (0, 0) for n in G.nodes()}

    # krawędzie + etykiety
    edge_x, edge_y = [], []
    edge_label_x, edge_label_y, edge_label_text = [], [], []
    for u, v, data in G.edges(data=True):
        x0, y0 = pos[u]
        x1, y1 = pos[v]
        edge_x.extend([x0, x1, None])
        edge_y.extend([y0, y1, None])
        edge_label_x.append((x0 + x1) / 2)
        edge_label_y.append((y0 + y1) / 2)
        edge_label_text.append(data.get("label", ""))

    edge_trace = go.Scatter(
        x=edge_x, y=edge_y, mode="lines",
        line=dict(width=1, color="#888"),
        hoverinfo="none", showlegend=False,
    )
    edge_labels = go.Scatter(
        x=edge_label_x, y=edge_label_y, mode="text",
        text=edge_label_text, textfont=dict(size=9, color="#555"),
        hoverinfo="none", showlegend=False,
    )

    # węzły — pogrupowane po typie żeby legenda działała
    node_traces = []
    type_groups = {}
    for n, data in G.nodes(data=True):
        t = data.get("type", "other")
        type_groups.setdefault(t, []).append((n, data))

    type_labels = {
        "letter": "List", "person": "Osoba", "place": "Miejsce",
        "inst": "Instytucja", "kw": "Słowo kluczowe", "literal": "Literał", "other": "Inne",
    }

    for t, nodes in type_groups.items():
        xs, ys, labels_, titles = [], [], [], []
        for n, data in nodes:
            xs.append(pos[n][0])
            ys.append(pos[n][1])
            labels_.append(data["label"])
            titles.append(data["title"])
        # centralny węzeł (list) na większy rozmiar
        sizes = [28 if n == str(letter_uri) else 18 for n, _ in nodes]
        node_traces.append(go.Scatter(
            x=xs, y=ys, mode="markers+text",
            marker=dict(size=sizes, color=NODE_COLORS.get(t, "#BFBFBF"),
                        line=dict(width=1.5, color="white")),
            text=labels_, textposition="bottom center",
            textfont=dict(size=10),
            hovertext=titles, hoverinfo="text",
            name=type_labels.get(t, t),
        ))

    fig = go.Figure(data=[edge_trace, edge_labels] + node_traces)
    fig.update_layout(
        showlegend=True,
        hovermode="closest",
        margin=dict(b=10, l=10, r=10, t=30),
        xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        plot_bgcolor="#FAFAFA",
        height=650,
        title=f"Sieć dla: {letter_id}  ·  węzłów: {len(G)}, krawędzi: {G.number_of_edges()}",
    )
    return fig


# ── Edytor mapowania ──────────────────────────────────────────────────────────

# Lista znanych transformacji + opis
TRANSFORMS = {
    "direct":          "kopiowanie 1:1 wartości",
    "hardcoded":       "stała wartość (pole 'value')",
    "pipe_to_semi":    "separator | → ;",
    "is_print_p":      "'P' gdy wartość OPUS = 'print'",
    "date_year":       "wyciąga rok z ISO YYYY-MM-DD",
    "date_month":      "wyciąga miesiąc",
    "date_day":        "wyciąga dzień",
    "cert_inferred":   "1 gdy certainty='inferred'",
    "cert_uncertain":  "1 gdy certainty='uncertain'",
    "cert_approximate":"1 gdy certainty='approximate'",
    "emlo_id":         "OPUS ID → ID EMLO (emlo_lookup.json)",
    "row_number":      "kolejny numer wiersza 1,2,3...",
}

def load_mappings_config():
    if MAPPINGS_FILE.exists():
        return json.loads(MAPPINGS_FILE.read_text(encoding="utf-8"))
    return []

def mappings_to_df(mappings):
    rows = []
    for m in mappings:
        rows.append([
            m.get("entity", ""),
            m.get("emlo_column", ""),
            m.get("opus_field") or "",
            m.get("transform", ""),
            m.get("value") if m.get("value") is not None else "",
            "tak" if m.get("editable", True) else "nie",
            m.get("rdf_predicate") or "",
            m.get("notes", ""),
        ])
    return pd.DataFrame(rows, columns=[
        "entity", "emlo_column", "opus_field", "transform",
        "value", "editable", "rdf_predicate", "notes"
    ])

def df_to_mappings(df):
    out = []
    for _, r in df.iterrows():
        entity = (r.get("entity") or "").strip()
        emlo   = (r.get("emlo_column") or "").strip()
        if not entity or not emlo:
            continue
        opus = (r.get("opus_field") or "").strip() or None
        val_ = r.get("value")
        if pd.isna(val_) or str(val_).strip() == "":
            val_ = None
        rdf_pred = (r.get("rdf_predicate") or "").strip() or None
        out.append({
            "entity":        entity,
            "emlo_column":   emlo,
            "opus_field":    opus,
            "transform":     (r.get("transform") or "direct").strip(),
            "value":         val_,
            "editable":      str(r.get("editable", "tak")).lower().startswith("t"),
            "rdf_predicate": rdf_pred,
            "notes":         r.get("notes") or "",
        })
    return out

def save_mappings(df):
    try:
        mappings = df_to_mappings(df)
        MAPPINGS_FILE.write_text(
            json.dumps(mappings, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )
        return f"✓ Zapisano {len(mappings)} mapowań do {MAPPINGS_FILE.name}"
    except Exception as e:
        return f"✗ Błąd zapisu: {e}"

def run_conversion(require_completed=False, require_checked=False, project_person="Wszyscy"):
    if not CONVERTER_FILE.exists():
        return f"✗ Nie znaleziono {CONVERTER_FILE}. Upewnij się że converter.py jest w tym katalogu."
    cmd = [sys.executable, str(CONVERTER_FILE), str(OPUS_FILE), str(EMLO_FILE), str(RDF_FILE)]
    if require_completed: cmd.append("--require-completed")
    if require_checked:   cmd.append("--require-checked")
    if project_person and project_person != "Wszyscy":
        cmd += ["--project-person", project_person]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        output = result.stdout + ("\n--- stderr ---\n" + result.stderr if result.stderr else "")
        if result.returncode != 0:
            return f"✗ Konwersja nieudana:\n{output}"
        return f"✓ Konwersja zakończona:\n{output}\n\nKliknij 'Przeładuj dane' żeby zaktualizować apkę."
    except subprocess.TimeoutExpired:
        return "✗ Konwersja przekroczyła 2 minuty timeout."
    except Exception as e:
        return f"✗ Błąd: {e}"

def reload_data():
    global opus_letters, emlo_letters, rdf_graph, LETTER_IDS
    try:
        opus_letters = load_opus()
        emlo_letters = load_emlo()
        rdf_graph    = load_graph()
        LETTER_IDS   = sorted(opus_letters["letter_manifestation_ID"].dropna().tolist())
        return (f"✓ Przeładowano: {len(opus_letters)} listów OPUS, "
                f"{len(emlo_letters)} EMLO, {len(rdf_graph)} trójek RDF.")
    except Exception as e:
        return f"✗ Błąd przeładowania: {e}"

def add_blank_row(df):
    new_row = pd.DataFrame([{
        "entity": "letter", "emlo_column": "", "opus_field": "",
        "transform": "direct", "value": "", "editable": "tak",
        "rdf_predicate": "", "notes": ""
    }])
    return pd.concat([df, new_row], ignore_index=True)


# ── UI ────────────────────────────────────────────────────────────────────────

with gr.Blocks(title="OPUS Converter Inspector") as app:
    gr.Markdown(f"""
    # OPUS Converter Inspector
    OPUS: `{OPUS_FILE.name}` ({len(opus_letters)} listów) · EMLO: `{EMLO_FILE.name}` ({len(emlo_letters)} wierszy) · RDF: `{RDF_FILE.name}` ({len(rdf_graph)} trójek)
    """)

    with gr.Tabs():

        # ─── Mapowanie ─────────────────────────────────────────────────────────
        with gr.Tab("Mapowanie"):
            gr.Markdown("### Tabela mapowania OPUS → EMLO + RDF")
            cat = gr.Dropdown(
                choices=["Wszystkie", "letter", "person", "place", "institution"],
                value="Wszystkie", label="Filtruj po encji"
            )
            map_table = gr.Dataframe(
                value=mapping_df("Wszystkie"),
                headers=["Encja", "Pole OPUS", "Pole EMLO", "Predykat RDF", "Uwagi"],
                interactive=False, wrap=True
            )
            cat.change(mapping_df, inputs=cat, outputs=map_table)

        # ─── Edytor mapowania ──────────────────────────────────────────────────
        with gr.Tab("Edytor mapowania"):
            gr.Markdown(f"""
            ### Edycja mapowań OPUS → EMLO
            Plik konfiguracyjny: `{MAPPINGS_FILE.name}` ({len(load_mappings_config())} wpisów)

            **Workflow:** edytuj komórki w tabeli poniżej → *Zapisz* → *Uruchom konwersję* → *Przeładuj dane*.

            Transformacje:
            - **direct** — kopiowanie wartości 1:1
            - **hardcoded** — wartość stała (wpisz w kolumnie `value`)
            - **pipe_to_semi** — zamiana separatora `|` na `;`
            - **is_print_p** — `'P'` gdy wartość OPUS = `'print'`
            - **date_year / date_month / date_day** — wyciągnięcie składowych daty (ISO `YYYY-MM-DD`)
            - **cert_inferred / cert_uncertain / cert_approximate** — flaga `1` gdy certainty pasuje

            *Złożone transformacje (date_*, cert_*) wymagają odpowiednich kolumn — nie usuwaj ich bez zmiany kodu konwertera.*
            """)

            editor = gr.Dataframe(
                value=mappings_to_df(load_mappings_config()),
                headers=["entity", "emlo_column", "opus_field", "transform",
                         "value", "editable", "rdf_predicate", "notes"],
                interactive=True, wrap=True,
                row_count=(len(load_mappings_config()), "dynamic"),
            )

            gr.Markdown("**Filtr listów do konwersji** — ogranicza które listy trafią do EMLO/RDF (People/Places bez zmian):")
            with gr.Row():
                f_completed = gr.Checkbox(label="Tylko is_completed", value=False, scale=1)
                f_checked   = gr.Checkbox(label="Tylko is_checked",   value=False, scale=1)
                f_person    = gr.Dropdown(choices=PERSON_CHOICES, value="Wszyscy",
                                          label="project_person", scale=2)

            with gr.Row():
                add_row_btn   = gr.Button("➕ Dodaj wiersz", scale=1)
                save_btn      = gr.Button("💾 Zapisz",         variant="primary", scale=1)
                convert_btn   = gr.Button("⚙️ Uruchom konwersję", variant="primary", scale=1)
                reload_btn    = gr.Button("🔄 Przeładuj dane", scale=1)

            editor_status = gr.Textbox(label="Status", lines=4, interactive=False)

            add_row_btn.click(add_blank_row, inputs=editor, outputs=editor)
            save_btn.click(save_mappings, inputs=editor, outputs=editor_status)
            convert_btn.click(run_conversion, inputs=[f_completed, f_checked, f_person], outputs=editor_status)
            reload_btn.click(reload_data, outputs=editor_status)


        with gr.Tab("Inspekcja listu"):
            gr.Markdown("### Porównaj jak konkretny list został skonwertowany")
            letter_picker = gr.Dropdown(choices=LETTER_IDS, value=LETTER_IDS[0] if LETTER_IDS else None,
                                        label="Wybierz list (letter_manifestation_ID)",
                                        filterable=True)
            with gr.Row():
                with gr.Column():
                    gr.Markdown("**Źródło: OPUS**")
                    opus_view = gr.Dataframe(headers=["Pole", "Wartość"], interactive=False, wrap=True)
                with gr.Column():
                    gr.Markdown("**Wynik: EMLO**")
                    emlo_view = gr.Dataframe(headers=["Pole", "Wartość"], interactive=False, wrap=True)
            gr.Markdown("**Wynik: RDF (trójki dla tego listu, blank nodes rozwinięte)**")
            rdf_view = gr.Dataframe(headers=["Predykat", "Obiekt / wartość"], interactive=False, wrap=True)

            letter_picker.change(inspect_letter, inputs=letter_picker,
                                  outputs=[opus_view, emlo_view, rdf_view])
            # initial render
            if LETTER_IDS:
                opus_init, emlo_init, rdf_init = inspect_letter(LETTER_IDS[0])
                opus_view.value = opus_init
                emlo_view.value = emlo_init
                rdf_view.value  = rdf_init

        # ─── Graf RDF ──────────────────────────────────────────────────────────
        with gr.Tab("Graf RDF"):
            gr.Markdown("### Sieć powiązań wokół wybranego listu")
            with gr.Row():
                graph_picker = gr.Dropdown(choices=LETTER_IDS, value=LETTER_IDS[0] if LETTER_IDS else None,
                                            label="List", filterable=True, scale=3)
                max_nbr = gr.Slider(5, 100, value=30, step=5, label="Maks. sąsiadów", scale=1)
            graph_plot = gr.Plot()
            graph_picker.change(render_graph, inputs=[graph_picker, max_nbr], outputs=graph_plot)
            max_nbr.change(render_graph, inputs=[graph_picker, max_nbr], outputs=graph_plot)
            if LETTER_IDS:
                graph_plot.value = render_graph(LETTER_IDS[0], 30)


if __name__ == "__main__":
    app.launch(server_name="0.0.0.0", server_port=args.port, share=True)
