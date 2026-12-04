"""Sieć współwystąpień: dwa byty połączone, jeśli padają w tym samym liście.

Czyta neo4j/nodes.csv + rels.csv (ten sam eksport, który ładuje load.cypher),
pisze comentions.gexf (graf) + comentions_nodes.tsv (atrybuty węzłów) pod SciGraphs / Gephi.
Bez Neo4j i bez zależności.

SciGraphs 1.2 czyta z plików grafowych tylko GEXF, wagę bierze wyłącznie z atrybutu `weight`,
a atrybuty węzłów wczytuje osobno z TSV i tylko liczbowe — stąd dwa pliki i `kind` jako kod.

    python3 export_comentions.py [min_listów]

min_listów (domyślnie 1): zostaw tylko pary, które padają razem w co najmniej tylu listach;
węzły bez żadnej krawędzi po odsianiu wypadają.
"""
import csv
import random
import sys
from collections import defaultdict
from itertools import combinations
from xml.sax.saxutils import quoteattr

MIN_LETTERS = int(sys.argv[1]) if len(sys.argv) > 1 else 1
KINDS = {"Person", "Place", "PoliticalEntity"}

nodes = {n["uri"]: n for n in csv.DictReader(open("neo4j/nodes.csv", encoding="utf-8"))}
rels = list(csv.DictReader(open("neo4j/rels.csv", encoding="utf-8")))


def kind(uri):
    return next((l for l in nodes[uri]["labels"].split("|") if l in KINDS), None)


# ponytail: dublet osoba/byt polityczny zwijam do bytu politycznego — decyzja zespołu
# wciąż otwarta, ale w obrazie jeden byt = jeden węzeł.
alias = {r["end"]: r["start"] for r in rels if r["type"] == "SUPERSEDES"}

per_letter, broken = defaultdict(set), set()
for r in rels:
    if r["type"] != "MENTIONS":
        continue
    target = alias.get(r["end"], r["end"])
    if kind(target):
        per_letter[r["start"]].add(target)
    else:
        broken.add(r["end"])

def short(uri):
    # SciGraphs trzyma nazwy węzłów sklejone przecinkiem — pełne etykiety by go rozsadziły
    return uri.rsplit("/", 1)[-1]


year = {u: nodes[u]["dateCreated"][:4] for u in per_letter}
node_letters, edges = defaultdict(list), defaultdict(list)
strength = defaultdict(float)
node_ids = defaultdict(list)
for letter, ents in per_letter.items():
    y = year[letter]
    for e in ents:
        node_letters[e].append(y)
        node_ids[e].append(short(letter))
    for a, b in combinations(sorted(ents), 2):
        edges[a, b].append(y)
        # waga Newmana: list z 48 wzmiankami nie może ważyć tyle, co list o dwóch osobach
        strength[a, b] += 1 / (len(ents) - 1)


edges = {pair: ys for pair, ys in edges.items() if len(ys) >= MIN_LETTERS}
linked = {u for pair in edges for u in pair}
node_letters = {u: ys for u, ys in node_letters.items() if u in linked}


def span(ys):
    ys = sorted(y for y in ys if y)
    return (int(ys[0]), int(ys[-1])) if ys else (0, 0)


KIND_CODE = {"Person": 0, "Place": 1, "PoliticalEntity": 2}


def label(uri):
    n = nodes[uri]
    return n["label"] or n["name"] or n["prefLabel"] or short(uri)


out = ['<?xml version="1.0" encoding="UTF-8"?>',
       '<gexf xmlns="http://gexf.net/1.3" xmlns:viz="http://gexf.net/1.3/viz" version="1.3">',
       '<graph defaultedgetype="undirected">',
       '<attributes class="node">'
       '<attribute id="kind" title="kind" type="string"/>'
       '<attribute id="letters" title="letters" type="integer"/>'
       '<attribute id="first_year" title="first_year" type="integer"/>'
       '<attribute id="last_year" title="last_year" type="integer"/>'
       '<attribute id="wikidata" title="wikidata" type="string"/>'
       '<attribute id="letter_ids" title="letter_ids" type="string"/></attributes>',
       '<attributes class="edge">'
       '<attribute id="letters" title="letters" type="integer"/>'
       '<attribute id="first_year" title="first_year" type="integer"/>'
       '<attribute id="last_year" title="last_year" type="integer"/>'
       '<attribute id="years" title="years" type="string"/></attributes>',
       "<nodes>"]
tsv = ["id\tkind\tletters\tfirst_year\tlast_year"]


def attvalues(vals):
    return "<attvalues>" + "".join(
        f"<attvalue for={quoteattr(k)} value={quoteattr(str(v))}/>" for k, v in vals.items()
    ) + "</attvalues>"


# stałe pozycje startowe: bez nich SciGraphs losuje i każdy przebieg daje inny obraz
rng = random.Random(1604)
for uri, ys in sorted(node_letters.items()):
    x, y, z = (round(rng.uniform(-5, 5), 3) for _ in range(3))
    (y0, y1), sa = span(ys), nodes[uri]["sameAs"]
    vals = dict(kind=kind(uri), letters=len(ys), first_year=y0, last_year=y1,
                wikidata=sa if "wikidata" in sa else "", letter_ids=" ".join(sorted(node_ids[uri])))
    out.append(f"<node id={quoteattr(short(uri))} label={quoteattr(label(uri))}>{attvalues(vals)}"
               f'<viz:position x="{x}" y="{y}" z="{z}"/></node>')
    tsv.append(f"{short(uri)}\t{KIND_CODE[kind(uri)]}\t{len(ys)}\t{y0}\t{y1}")

out.append("</nodes><edges>")
for i, ((a, b), ys) in enumerate(sorted(edges.items())):
    y0, y1 = span(ys)
    vals = dict(letters=len(ys), first_year=y0, last_year=y1, years=" ".join(sorted(ys)))
    out.append(f'<edge id="{i}" source={quoteattr(short(a))} target={quoteattr(short(b))} '
               f'weight="{strength[a, b]:.4f}">{attvalues(vals)}</edge>')
out.append("</edges></graph></gexf>")

open("comentions.gexf", "w", encoding="utf-8").write("\n".join(out))
open("comentions_nodes.tsv", "w", encoding="utf-8").write("\n".join(tsv) + "\n")

print(f"{len(node_letters)} węzłów, {len(edges)} krawędzi, z {len(per_letter)} listów")
print(f"pominięte wzmianki z uszkodzonym ID ({len(broken)}):", *sorted(broken), sep="\n  ")
