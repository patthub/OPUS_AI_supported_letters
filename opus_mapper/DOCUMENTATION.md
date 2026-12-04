# OPUS → EMLO + RDF — dokumentacja techniczna

> Rejestr zmian — patrz sekcja **[9. Changelog](#9-changelog)** na końcu.


Konwerter danych korespondencji z modelu **OPUS** (Excel) na dwa formaty wyjściowe:
**EMLO** (`.xlsx` dla partnera projektu) oraz **RDF** (graf `.ttl`). Dołączona apka
Gradio służy do wizualnej weryfikacji i edycji mapowania.

---

## 1. Pliki

| Plik | Rola |
|------|------|
| `converter.py` | Cała logika konwersji: wczytanie OPUS → budowa RDF + budowa EMLO. |
| `mappings.json` | Konfiguracja mapowania **tylko listów** (OPUS → kolumny EMLO). Edytowalna bez ruszania kodu. |
| `app.py` | Apka Gradio (4 zakładki) do przeglądu, edycji mapowania i weryfikacji. |
| `OPUS_data_model 4-06-2026.xlsx` | Dane źródłowe (9 arkuszy). |
| `output_emlo.xlsx` / `output_graph.ttl` | Wyniki konwersji. |
| `README_app.md` | Instrukcja uruchomienia apki. |

---

## 2. Uruchomienie

```bash
# konwersja
python converter.py "OPUS_data_model 4-06-2026.xlsx" output_emlo.xlsx output_graph.ttl

# apka weryfikacyjna (http://127.0.0.1:7860)
python app.py
```

Zależności: `gradio pandas openpyxl rdflib networkx plotly` (w `.venv`).

---

## 3. Dane wejściowe (arkusze OPUS)

`load()` czyta 9 arkuszy; używane są:

- **Letter manifestations** (42 kolumny) — listy. Filtr: pomijane wiersze, gdzie
  `letter_manifestation_ID` jest puste **lub** kończy się na `:` (to nagłówki grup, nie listy).
- **People**, **Places**, **Institutions** — encje z własnymi ID.
- **Letter aggregations** — grupowanie manifestacji jednego listu (`letter_aggregation_id`).
- **People Forms** / **Places Forms** — formy nazwiska/nazwy użyte w konkretnym liście
  (indeksowane po `letter_manifestation_ID`).

### Pułapki nazw kolumn
- W OPUS kolumna `document_type` występuje **dwukrotnie** → pandas czyta drugą jako
  **`document_type.1`** (to ona zawiera `print` / `manuscript`; pierwsza = `letter`).
- Współrzędne bywają zanieczyszczone (np. `−0.0015∘` — unicode-minus + symbol stopnia);
  helper `dec()` je normalizuje, żeby RDF `xsd:decimal` się nie wysypał.

---

## 4. Ścieżka A — RDF (`build_rdf`)

Namespace bazowy: `https://opus-project.eu/{letter,person,place,institution,keyword,aggregation}/`.
Predykaty: `schema:`, `dcterms:`, `skos:`, `bibo:`, `geo:`, `owl:`, własny `opus:`.

**Encje:**
- *Place* → `schema:Place`, `rdfs:label`, `owl:sameAs` (wikidata), `geo:lat`/`geo:long` (przez `dec()`), `skos:note`.
- *Person* → `schema:Person`, `rdfs:label`, `owl:sameAs`, `schema:birthDate`/`deathDate` (`xsd:gYear`, tylko 4-cyfrowe), `schema:birthPlace`/`deathPlace`, `schema:jobTitle`, `skos:note`.
- *Institution* → `schema:Organization`, `schema:name`, `owl:sameAs`, `schema:location`.

**List** (`opus:LetterManifestation` + `schema:CreativeWork`):
- **data** — `parse_date()` rozbija ISO `YYYY[-MM[-DD]]` (z walidacją zakresu mies./dnia);
  `schema:dateCreated` jako `xsd:date` (pełna) lub `xsd:gYear` (sam rok);
  flagi `opus:dateIsInferred/Uncertain/Approximate` gdy certainty ≠ `certain`.
- **autor / odbiorca / origin / destination** — przez **blank node**:
  `list → predykat → [ opus:value <ID encji> ; opus:certainty "…" ]`.
  Nazwy „as marked" jako osobne literały (`opus:authorAsMarked` itd.).
  ⚠️ obecnie `origin/destinationAsMarked` biorą wartość z `origin/destination_place_name`
  (patrz decyzja Szymona pkt 7 poniżej).
- **keywords** — `keywords_manual ∪ keywords_aggregated`, każde → `skos:Concept`
  z `skos:prefLabel@en`, wpięte przez `dcterms:subject`.
- **mentions** — `people_mentioned_IDs` / `places_mentioned_IDs` → `schema:mentions`.
- **proste literały** — abstract, incipit, notes, transcription, print_information, shelfmark, languages (`schema:inLanguage`, split po `|`), letter_url, repository (`dcterms:isPartOf`).
- **formy nazwisk/nazw** — blank node `opus:hasNameAppearance` / `opus:hasPlaceAppearance`
  z `opus:nameAsUsed` / `opus:placeNameAsUsed`.

**Agregacje** → `opus:LetterAggregation` z `opus:hasManifestation`.

---

## 5. Ścieżka B — EMLO (`build_emlo`)

**Listy** są sterowane **`mappings.json`** — każda reguła to jeden wiersz:

```json
{ "entity": "letter", "emlo_column": "KEYWORDS", "opus_field": "keywords_manual",
  "transform": "pipe_to_semi", "value": null, "editable": true,
  "rdf_predicate": "dcterms:subject", "notes": "…" }
```

`apply_letter_mapping()` interpretuje pole `transform`:

| transform | działanie |
|-----------|-----------|
| `direct` | kopia 1:1 wartości z `opus_field` |
| `hardcoded` | stała z pola `value` (często `null` → pusta kolumna do uzupełnienia w EMLO) |
| `pipe_to_semi` | separator `\|` → `;`; dla `keywords_manual` fallback do `keywords_aggregated` |
| `is_print_p` | `"P"` gdy `document_type.1 == "print"`, inaczej puste |
| `date_year` / `date_month` / `date_day` | składowe daty z ISO |
| `cert_inferred` / `cert_uncertain` / `cert_approximate` | `1` gdy certainty pasuje |
| `emlo_id` | OPUS ID → `emlo_short` z `emlo_lookup.json`; listy `\|` → `;` z zachowaniem pustych slotów |

> Kolumny z `"editable": false` (date_*, cert_*, is_print_p) zależą od logiki kodu —
> nie usuwaj/nie zmieniaj ich transformu bez zmiany konwertera.

**People / Places / Repositories** — nadal zahardkodowane w `build_emlo()`
(nie przez `mappings.json`): reformat nazwiska do `Nazwisko, Imię`, ekstrakcja linku
GeoNames z notes, lookup miasta repozytorium po `location_ID`.

`write_emlo()` zapisuje 4 arkusze (`Letters`, `People`, `Places`, `Repositories`)
ze stylowaniem openpyxl (nagłówek granatowy, zebra, zawijanie).

---

## 5b. Ścieżka C — Neo4j (LPG) i przeglądarka grafu

Jeden model, trzy wyjścia. `graph_to_lpg()` tłumaczy graf RDF na węzły + krawędzie:
obiekt z naszej przestrzeni nazw → **relacja**, obcy URI (wikidata, contentUrl) lub literał
→ **właściwość węzła**. Węzły `opus:Assertion` nie trafiają do LPG — ich kwalifikatory
(`certainty`, `source`) lądują jako właściwości krawędzi, czyli tam, gdzie w LPG jest ich miejsce.
Odwrotności (`IN_LETTER`, `SUPERSEDED_BY`) są pomijane — w LPG relacja jest przechodzona
w obie strony sama z siebie.

```bash
python converter.py "OPUS_data_model 20-07-2026.xlsx"    # generuje wszystko naraz
docker compose up -d
docker compose exec neo4j cypher-shell -u neo4j -p opusgraph -f /var/lib/neo4j/import/load.cypher
```

`neo4j/load.cypher` używa `apoc.merge.node/relationship`, bo etykiety i typy relacji są dynamiczne
(zwykły Cypher nie umie etykiet z danych). APOC włącza `docker-compose.yml`.
`file:///` w `LOAD CSV` czyta **wyłącznie** z `server.directories.import` — stąd montowanie
`./neo4j` pod `/var/lib/neo4j/import`.

**Serwis** (`site/`, `http://localhost:8080`) — pisany od zera, bez frameworka i bez kroku
budowania: `index.html` + `style.css` + `app.js` + `i18n.js`, serwowane przez nginx
z `docker-compose.yml`.
**Neo4j jest backendem**: strona nie ma własnego serwera, rozmawia z bazą po bolcie
(`neo4j-driver-lite`, WebSocket na 7687). Stąd wymóg HTTP — `ws://` z `file://` jest blokowane.

```bash
docker compose up -d          # neo4j + nginx
# → http://localhost:8080
```

Pięć sposobów przeglądania, jeden wspólny arkusz listu:

| widok | co pokazuje |
|---|---|
| **Listy** | katalog prowadzony incipitem; szukanie po incipitach, nazwiskach, tematach; klik w temat filtruje |
| **Czas** | itinerarium — pas = miejsce nadania, oś pozioma = czas |
| **Ludzie** | **gwiazda** Wottona; kąt = rok pierwszego listu, odległość od środka = częstość |
| **Miejsca** | lista 36 miejsc + mapa rysowana na kanwie, oba klikalne, zoom i przesuwanie |
| **Zapytanie** | konsola Cypher z gotowymi zapytaniami; wynik jako tabela |

Decyzje projektowe, żeby nie odkręcać ich przypadkiem:

- **Paleta: kamień i ultramaryna.** Ultramarynę robiono z lapis lazuli sprowadzanego z Afganistanu,
  a Wenecja była portem, przez który pigment wchodził do Europy — stąd włoskie *oltremare*,
  „zza morza". Najdroższy kolor epoki, w mieście, w którym Wotton przesiedział dwadzieścia lat.
  Używany tak, jak go używano: oszczędnie i tylko tam, gdzie ma coś znaczyć — aktywna pozycja
  menu, odnośniki, zaznaczenie, morze na mapie.
- **Kolory kanw idą z tych samych zmiennych CSS co reszta strony** (`--c-*` w `:root`), bo inaczej
  paleta żyje w dwóch miejscach i przy każdej zmianie jedno zostaje w tyle. Podmiana palety to
  podmiana bloku `:root`, a nie polowanie na hexy w JS.
- **Niepewność datowania nie ma własnego koloru.** 323 z 526 dat ma zastrzeżenie redaktora
  (`dateIsInferred` / `dateIsUncertain` / `dateIsApproximate`) — przy takim udziale każdy kolor
  robi się szumem. Znacznik na osi czasu ma więc dwie właściwości tego samego atramentu:
  **szerokość** mówi, jak nieostra jest data, **jasność** — czy podał ją redaktor. W katalogu
  taka data ma kropkowane podkreślenie, nie barwę. Czerwień (`--alert`) została **wyłącznie**
  na prawdziwe błędy: zapytanie się nie wykonało, baza nie odpowiada.
- **Granice państw na mapie są współczesne** i to anachronizm — w 1600 r. biegły inaczej. Są
  wyłącznie po to, żeby było się czym orientować przy zbliżeniu, dlatego rysujemy je włosową
  kreską przerywaną, pod linią brzegową. Liczone jak `topojson.mesh`: łuk współdzielony przez
  dwa kraje to granica wewnętrzna, łuk użyty raz to wybrzeże.
- **Jeden krój: Lato.** Słowa samych listów — incipit, data zapisana ręką Wottona, streszczenie
  — odróżniają się kursywą, stopniem i lekkością (Lato 300 na linii tytułowej arkusza) oraz
  ultramarynową kreską przy incipicie, a **nie** osobną rodziną. IBM Plex Mono trzyma dane
  w kolumnach: daty ISO, identyfikatory, Cypher. Kanwy używają `--face-ui` / `--face-mono`,
  więc krój też ma jedno miejsce.
- **Menu i wyszukiwarka mają być widoczne.** Wyszukiwarka to pole z ramką na górze szyny, nie
  kreska przy prawej krawędzi nagłówka; menu to pozycje z pełnym kontrastem i litym blokiem na
  aktywnej, nie szara lista. Znikły też etykiety 10 px w wersalikach z rozstrzeloną spacją
  wszędzie — to najszybszy sposób, żeby interfejs wyglądał jak każdy inny.
- **Bohaterem arkusza jest `dateAsMarked`**, nie znormalizowana data: *„9th of December, CIↃIↃXC.
  Style of Rome."* Znormalizowane `1590-12-09` stoi pod spodem, drobne, w monospace. Cały projekt
  jest o tym napięciu i interfejs ma je pokazywać, a nie chować.
- **Data w bazie ma 4, 7 albo 10 znaków i to jest informacja**, nie bałagan — mówi, jak dokładnie
  dało się ją ustalić. Na osi czasu szerokość znacznika = szerokość niewiedzy.

**Widok Czas ma zoom**: kółko myszy przybliża wokół kursora, przeciąganie przesuwa, dwuklik
wraca do całości. Podziałka dopasowuje się do okna — dekady, lata, na końcu miesiące liczbami
rzymskimi. Bez tego Wenecja 1604–1610 jest litym blokiem, w którym nie da się niczego wskazać.

**Widok Ludzie to gwiazda, nie sieć — i tak ma wyglądać.** Przy każdym z 526 listów stoi Wotton
po którejś ze stron, żaden nie łączy dwóch innych osób, a na 71 osób dokładnie jedna (on) ma
więcej niż jednego partnera. Rysowanie „otoczenia" wybranej osoby dawało jedną krawędź, więc
widok pokazuje zawsze całą gwiazdę i podświetla wybrany promień, a obok stawia profil osoby.

**Mapa ma zoom i listę.** Ten sam język interakcji co oś czasu: kółko przybliża wokół kursora,
przeciąganie przesuwa, dwuklik wraca do całości. Siatka współrzędnych pojawia się dopiero po
przybliżeniu — w głębi lądu nie ma się czym orientować. Lista po lewej pokazuje wszystkie
36 miejsc wg liczby listów; kliknięcie na liście albo w pinezkę zaznacza miejsce, pokazuje ile
listów stamtąd wyszło i ile dotarło oraz w jakich latach, i prowadzi do tych listów.

**Mapa nie używa kafelków.** Linia brzegowa (Natural Earth 50m, przycięta do Europy algorytmem
Sutherlanda-Hodgmana, `site/coast.js`, ~74 kB / 26 kB po gzipie) jedzie razem z serwisem. Działa
offline, jest w palecie strony i nie opiera się o cudzy serwer — polityka OSM i tak nie
przewiduje publicznych serwisów, a CARTO wymaga dziś klucza API.

> **Wiszące referencje miejsc**: 48 listów wskazuje `LOCATION_CREATED` na `place_01`, którego
> nie ma w arkuszu *Places*. Cypher odsiewał je etykietą `:Place`, eksport snapshotu nie —
> i wychodziły w widoku Czas jako pas nazwany gołym identyfikatorem. Oba źródła dają teraz
> 34 miejsca nadania i 119 listów bez miejsca.

> **Google serwuje Lato tylko w podzbiorach `latin` i `latin-ext`.** Nie ma tam `Ↄ` (U+2183,
> archaiczna cyfra rzymska z zapisu apostrophus — `CIↃIↃXXCIX` to 1589) ani nawiasów
> redaktorskich `⟨ ⟩` (U+27E8/9), a tych korpus ma 228. Bez zapasu przeglądarka bierze je
> z przypadkowego fontu systemowego i w środku wyrazu widać inną grubość. W stosie stoi za Lato
> `Noto Sans Symbols 2` — ma `unicode-range`, więc schodzi tylko mikroskopijny podzbiór.
> Diagnoza wychodzi **z deklarowanych `unicode-range` w CSS Google**, a nie z mierzenia
> szerokości znaku w przeglądarce: pomiary metryczne i pikselowe dawały sprzeczne wyniki.

> Pułapka CSS, która kosztowała jeden cykl: `body` jako grid bez `grid-template-rows: minmax(0,1fr)`
> dostaje wiersz `auto`, ten rośnie do wysokości treści, `#stage` robi się wyższy niż okno
> i wszystkie kanwy dostają błędną wysokość.

> CARTO wymaga teraz klucza API — kafelki wracają ze znakiem wodnym „API KEY REQUIRED".
> Używamy `tile.openstreetmap.org` i tonujemy je filtrem CSS do palety.

### Polski i angielski

Jedna strona z przełącznikiem PL/EN w lewej szynie, nie dwie kopie serwisu. Wszystkie napisy
siedzą w `site/i18n.js`; **treść listów zostaje po angielsku zawsze** — to źródła, nie interfejs.
Wybór języka: `?lang=pl|en` (da się wysłać linkiem) → zapamiętany w `localStorage` → język
przeglądarki. Adresy widoków są neutralne: `#/letters`, `#/time`, `#/people`, `#/places`,
`#/query`, `#/letter/<id>`, `#/person/<id>`.

### Dwa źródła, jeden kształt danych

Serwis czyta albo z bazy, albo z **zamrożonego `site/opus.json`** — i reszta aplikacji nie wie,
które dostała. Snapshot pisze `converter.py` (`write_snapshot`) obok CSV-ek do Neo4j, więc nie
może się rozjechać z grafem.

```
cały korpus:  475 kB surowo,  ~90 kB po gzipie
```

Po co: **na statycznym hostingu (GitHub Pages) nie ma backendu ani hasła w kodzie**, a to zamknięty
korpus, nie żywy system — nie ma czego odpytywać na bieżąco. Lokalnie, z uruchomioną bazą, serwis
sam wybiera Neo4j i wtedy działa też konsola Cypher. Źródło jest wypisane na dole lewej szyny.

Wystawienie na GitHub Pages: skopiować `site/` (z `opus.json`) do repo z włączonym Pages. Nic
więcej — fonty i Leaflet idą z CDN po HTTPS. Strona po HTTPS w ogóle nie próbuje bolta, bo
przeglądarka i tak blokuje `ws://` ze strony szyfrowanej (mixed content).

> Sterownik Neo4j domyślnie ponawia próbę przez **30 s**, zanim odda błąd. Bez skrócenia limitów
> (`connectionTimeout`, `maxTransactionRetryTime`) i wyścigu z 3-sekundowym budzikiem odwiedzający
> gapiłby się pół minuty w ekran startowy, zanim wszedłby snapshot.

> `count(*)` po `OPTIONAL MATCH` liczy **wiersz, nie dopasowanie** — miejsca bez ani jednego listu
> wychodziły z liczbą 1 i lądowały na mapie. Było 111 pinezek, z czego 75 wyssanych z palca;
> prawdziwych miejsc z listami i współrzędnymi jest **36**. Wszędzie `count(DISTINCT x)`.

### Czytnik: skan obok transkrypcji

Każdy list może otworzyć czytnik — skan po lewej, tekst po prawej. Skan idzie przez **IIIF**,
bo w tym standardzie biblioteki wydają swoje zbiory: ten sam czytnik obsłuży nasz własny
materiał i manifest z Bodleian czy British Library, bez pisania czegokolwiek od nowa.
Obsługiwane są Presentation API **2 i 3** — biblioteki wystawiają jedno i drugie.

Cztery opcjonalne kolumny w arkuszu OPUS, wszystkie puste do czasu digitalizacji:

| kolumna | co trzyma |
|---|---|
| `iiif_manifest` | adres manifestu IIIF — naszego albo cudzego |
| `iiif_canvas` | która karta ma się otworzyć, licząc od 0; puste = pierwsza |
| `transcript_text` | transkrypcja jako tekst; dopiero to staje **obok** skanu |
| `scan` | zwykły adres obrazu, używany tylko gdy nie ma manifestu |

Kolumna `transcription` (link do dokumentu) działa dalej i otwiera się w nowej karcie, ale
linku nie da się pokazać obok obrazu — tylko `transcript_text`.

**Własne skany bez serwera obrazu**: `site/tools/make_iiif.py` tnie katalog skanów na
statyczne kafelki (IIIF Image API 3, profil `level0`), które serwuje dowolny hosting statyczny:

```bash
python3 tools/make_iiif.py ../scans      # scans/<letter_ID>/01.jpg, 02.jpg …
```

Wypisuje `iiif/<letter_ID>/manifest.json` i wartość do wpisania w `iiif_manifest`. Wynik to
zwykły IIIF, więc otworzy go też Mirador i Universal Viewer. Strona 300 dpi to ~2 MB kafelków;
przy kilkuset listach katalog `iiif/` lepiej wynieść na osobny hosting (R2, S3) i ustawić
`BASE` w skrypcie.

> **Sprawdzone 2026-09-02: numery stron w kolumnie `edition` nie pochodzą z pierwszego
> wydania Pearsall Smitha z 1907.** Porównanie z egzemplarzami w Internet Archive:
> t. I s. 271 → faktycznie s. 226, t. I s. 509 → s. 405, t. II s. 409 → s. 328. Różnice rosną
> w obrębie tomu, więc to inne złamanie tekstu, a nie przesunięcie o materiał wstępny.
> Automatycznego wiązania skanów wydania z tym polem **nie ma** — pokazywałoby złą kartę.
> Żeby je podpiąć, zespół musi ustalić, z którego druku pochodzą te numery.

**Zrzuty ekranu**: `node shot.mjs <url> <plik.png> [ms] [szer] [wys]` (zmienna `EVAL=<wyrażenie>`
dokłada odczyt ze strony). Zwykły `--screenshot` w Chrome strzela za wcześnie, a
`--virtual-time-budget` przewija zegar i zrywa połączenie po WebSocket.

---

## 6. Apka (`app.py`) — 4 zakładki

1. **Mapowanie** — statyczna, opisowa tabela `MAPPINGS` (letter/person/place/institution).
   ⚠️ To **osobna** lista niż `mappings.json` (bogatsza w opisy, obejmuje też person/place/inst).
   Służy jako dokumentacja poglądowa — może się rozjechać z realną konfiguracją.
2. **Edytor mapowania** — edycja **`mappings.json`** w tabeli → *Zapisz* → *Uruchom konwersję*
   (subprocess `converter.py`, timeout 120 s) → *Przeładuj dane*.
3. **Inspekcja listu** — wybór `letter_manifestation_ID`, obok siebie: OPUS ↔ EMLO ↔ RDF
   (trójki dla listu z rozwiniętymi blank node'ami). Główne narzędzie weryfikacji.
4. **Graf RDF** — sieć ego wokół listu (plotly + networkx spring layout), slider liczby sąsiadów.

---

## 7. Znane decyzje / ograniczenia

- **Dwa źródła prawdy o mapowaniu**: `MAPPINGS` w `app.py` (zakładka 1) ≠ `mappings.json`.
  Realną konwersją steruje tylko `mappings.json`.
- **OPUS ID → EMLO** — kolumny `EMLO ID of …` wypełnia `emlo_lookup.json` (transform `emlo_id`),
  tylko jednoznaczne trafienia. Brak pliku = kolumny puste, konwersja działa jak wcześniej.
  Dopasowania `name_ambiguous` / `name_too_generic` **nie** trafiają do EMLO — do ręcznej decyzji w CSV.
- **`people_mentioned_names` vs `people_mentioned_IDs`** — w 11/85 wierszach OPUS listy mają różną
  długość (rozjazd w źródle). `EMLO ID PERSON MENTIONED` trzyma pozycje względem `*_IDs`, nie nazw.
- **People/Places/Repositories** nie są konfigurowalne przez JSON (tylko listy są).
- `dec()` przy egzotycznym formacie (np. stopnie-minuty `48°51'`) degraduje do liczby bez
  separatora — w obecnych danych nie występuje, ale to znany sufit (patrz self-check w kodzie).

---

## 8. Workflow poprawek

1. Zmień regułę w zakładce *Edytor mapowania* (lub bezpośrednio w `mappings.json`).
2. *Zapisz* → *Uruchom konwersję* → *Przeładuj dane*.
3. Sprawdź konkretny list w *Inspekcja listu*.
4. Zmiany w RDF / w mapowaniu People/Places wymagają edycji `converter.py`.

---

## 9. Changelog

### 2026-09-02 (przykład do klikania + dwa ciche błędy)
- **Przykład na trzech listach**: puste, opisane karty (`PRZYKŁAD — miejsce na skan`), żeby dało
  się kliknąć czytnik przed digitalizacją. `demo_scans.json` + `site/iiif/`; konwerter nakłada
  je i na graf, i na snapshot, więc oba źródła mówią jedno. Do skasowania razem, gdy będą skany.
- **`load.cypher` nigdy nie aktualizował istniejących węzłów** — właściwości szły wyłącznie jako
  `onCreate`, więc ponowny import po zmianie danych dopasowywał węzły i nie zmieniał nic. Cicho,
  bez błędu. Teraz idą też jako `onMatch`.
- **GitHub Pages potrzebuje `.nojekyll`**, żeby wydać katalog `iiif/`: 381 plików leżało w repo
  i każdy zwracał 404.

### 2026-09-02 (czytnik skanów, IIIF)
- **Czytnik `skan | transkrypcja`** w arkuszu listu: OpenSeadragon + IIIF, obsługa
  Presentation API 2 i 3, kartkowanie strzałkami, Esc zamyka.
- **`site/tools/make_iiif.py`** — zamienia katalog skanów na statyczne IIIF (profil `level0`),
  bez serwera obrazu; działa z GitHub Pages i każdego innego hostingu statycznego.
- Cztery opcjonalne kolumny w OPUS: `iiif_manifest`, `iiif_canvas`, `transcript_text`, `scan`.
- **Naprawiona parzystość źródeł**: zapytanie Cypher nie zwracało `scan` ani `transcription`,
  więc w trybie żywej bazy tych pól po prostu nie było. Teraz oba źródła dają ten sam kształt.
- Ustalone, że numery stron w `edition` nie odpowiadają wydaniu z 1907 — patrz 5b.

### 2026-09-02 (publikacja, zoom, gwiazda)
- **Serwis wystawiony**: https://patthub.github.io/opus_letters_app/ — repo
  `patthub/opus_letters_app`, źródłem jest katalog `site/`, Pages z gałęzi `main`.
- **Zoom na osi czasu** — kółko, przeciąganie, dwuklik. Podziałka: dekady → lata → miesiące.
- **Widok Ludzie przerobiony na gwiazdę.** Korpus jest gwiazdą (zero listów bez Wottona po
  którejś ze stron), więc ego-graf dowolnej innej osoby był jedną krawędzią. Zamiast tego
  cała gwiazda + podświetlony promień + profil osoby.
- **Mapa bez Leafleta i bez kafelków** — własna kanwa i linia brzegowa w repo (`site/coast.js`).
- **`site/opus.json` odsiewa wiszące referencje miejsc** — patrz wyżej w 5b.

### 2026-09-02 (wersja angielska)
- **`site/i18n.js`** — PL/EN w jednej stronie, przełącznik w szynie, wybór trzymany
  w `localStorage` i przyjmowany z `?lang=`. Treść listów nietłumaczona.
- Adresy widoków zmienione na neutralne (`#/letters`, `#/time`, …) — były polskie slugi.
- Naprawione przy okazji: `dl()` i `clip()` były wołane w arkuszu listu, ale nigdzie
  nie zdefiniowane — rekord osoby wywalał się, gdy miała datę urodzenia.
- `chrome()` przewracał się przy zmianie języka, bo sięgał do `#boot`, którego już nie ma
  po załadowaniu danych; przełączał się wtedy tylko podtytuł.

### 2026-09-02 (snapshot — serwis działa bez backendu)
- **`converter.py` → `site/opus.json`** (`write_snapshot`): cały korpus w jednym pliku,
  475 kB / ~90 kB po gzipie. Zastąpił `write_viewer_data` i `viewer/graph-data.js` (1,9 MB)
  razem z liczeniem ForceAtlas2/betweenness — nic tego już nie czytało.
- **Serwis ma fallback**: żywa baza → pełna funkcjonalność z konsolą Cypher; brak bazy →
  snapshot, cztery widoki bez zmian, zakładka *Zapytanie* tłumaczy, czego brakuje.
  Ten sam kod, jedno źródło prawdy. Gotowe pod GitHub Pages.
- **Naprawiony błąd liczenia miejsc**: `count(*)` po `OPTIONAL MATCH` dawał 1 dla miejsc bez
  listów — mapa pokazywała 111 pinezek zamiast 36.
- Arkusz listu i rekord osoby nie robią już zapytania na klik — wszystko jest w rekordzie
  pobranym na starcie, więc arkusz otwiera się natychmiast i istnieje jedna ścieżka kodu.

### 2026-09-02 (własny serwis na Neo4j, koniec z NeoDash)
- **`site/` — serwis pisany od zera**, bez frameworka i bez builda; nginx w `docker-compose.yml`
  na `:8080`. NeoDash wyrzucony: logowanie do bazy w okienku, tryb tylko-do-odczytu przy
  auto-logowaniu, generyczny wygląd i status „not actively maintained".
- Pięć widoków: Listy (katalog incipitów), Czas (itinerarium wg miejsca nadania), Ludzie
  (układ promienisty, kąt = rok pierwszego listu), Miejsca (mapa), Zapytanie (Cypher).
- Kierunek wizualny opisany wyżej w 5b — paleta *carta azzurra*, czerwień wyłącznie na
  niepewność datowania, `dateAsMarked` jako bohater arkusza.
- Pierwsza wersja osi czasu była histogramem i leżała kreską przy dolnej krawędzi: 526 listów
  na 50 lat daje stosy po 10 sztuk, nie ma czym wypełnić pionu. Pion niesie teraz miejsce
  nadania i to samo w sobie jest wynikiem — widać grand tour, dwadzieścia lat Wenecji,
  Hagę 1614 i Eton do śmierci.

### 2026-09-02 (NeoDash — serwis do eksploracji)
- **NeoDash w `docker-compose.yml`** (`:5005`) — eksploracja i pisanie własnych zapytań bez
  budowania czegokolwiek od zera. Neo4j Browser (`:7474`) do surowego Cyphera.
- **`neo4j/dashboard.cypher`** — dashboard jako plik w repo, wgrywany jednym `cypher-shell -f`.
  Dwie zakładki: *Przegląd* i *Osoba* (parametr `$neodash_person_label`).
- `load.cypher` odzyskuje współrzędne: `point({latitude: toFloat(p.lat), …})` — LOAD CSV
  wpisuje wszystko jako string, więc mapa bez tego jest pusta.
- Zrzuty ekranu z apek na bolcie: `--screenshot` strzela za wcześnie, a `--virtual-time-budget`
  przewija zegar i zabija połączenie WebSocket („Failed to establish connection in 30000ms").
  Trzeba CDP z realnym czekaniem — `node shot.mjs <url> <plik.png> [ms] [w] [h]`.

### 2026-09-02 (Neo4j uruchomiony, przeglądarka na bolcie)
- **Import do Neo4j faktycznie przepuszczony** (wcześniej nigdy — brakowało Dockera):
  2533 węzły / 5825 relacji, zgodnie z tym, co liczy konwerter.
- **`viewer/viewer.html` czyta z bazy, nie z pliku** — `neo4j-driver-lite` przez bolt/WebSocket.
  `viewer/graph-data.js` (1,9 MB) nie jest już używany.
- Widok sieciowy (sigma) usunięty — układ siłowy był odrzucany wizualnie, a jego układ i metryki
  i tak liczył Python, więc nie dało się ich wziąć z Neo4j.
- Klik w łuk otwiera rekord listu (incipit, streszczenie, miejsce nadania i przeznaczenia,
  wzmiankowani) — dociągany zapytaniem, nie trzymany w pamięci.
- `EMLO`: dodana kolumna `RELATED RESOURCE NAME` w zakładkach **People** i **Repositories**
  (była tylko w Places).
- Daty `gYearMonth` też trafiają teraz na środek okresu — było tylko `gYear`, 61 listów
  zależało od tego, że V8 wybacza `1624-01T00:00:00Z`.

### 2026-09-01 (przeglądarka: widok osi czasu)
- **`viewer/viewer.html` przepisany** — główny widok to oś czasu (canvas 2D, zero bibliotek),
  wzorowany na tudornetworks.net: czerń, włosowe łuki, mikrotypografia, brak paneli.
  Sigma została jako drugi widok („sieć").
- `converter.py` emituje `letters` (499 listów: data, autor, odbiorca) i `people` do `graph-data.js`.
- Deep linki: `#p=<person_id>` (osoba) i `#net` (widok sieci).
- Sigma renderuje w WebGL i przyjmuje **wyłącznie hex** — `rgba()`/`hsl()` wychodzą na biało
  (kosztowało jeden cykl debugowania).

### 2026-09-01 (model pod LPG + OCR, Neo4j, przeglądarka)
- **Koniec z blank node'ami** (było 2694 na 1206 realnych węzłów): LPG nie umie ich zaadresować,
  a przy re-imporcie dostawały za każdym razem inne id.
  - kwalifikatory → `opus:Assertion` ze stabilnym URI, emitowane **tylko** gdy jest co powiedzieć
    (certainty ≠ certain lub proweniencja ≠ ręczna) — 586 zamiast 1780. Krawędź prosta jest zawsze
    (wzorzec Wikidaty: truthy + qualified).
  - formy nazw → `opus:Mention` z URI (1165) — kotwica, do której po OCR dopną się offsety
    i wystąpienia znalezione automatycznie, bez zmiany schematu.
- **Proweniencja**: `opus:source` na każdym Mention/Assertion (dziś `opus-manual`). Wyniki OCR/NER
  wchodzą jako `ocr-*`/`nlp-*` i **nie** dopisują krawędzi wprost — do weryfikacji przez człowieka.
- **Teksty**: `transcription` (71 linków do Google Docs) i nieużywana dotąd kolumna `scan` →
  węzły `opus:Document` z `schema:contentUrl` (72). Tekst nie wchodzi do grafu, tylko link.
- **Byty polityczne w grafie** (60 encji, 251 wystąpień, wzmianki w 71 listach) — wcześniej 0 obsługi.
- **Neo4j**: `graph_to_lpg()` + `write_lpg()` → `neo4j/nodes.csv`, `rels.csv`, `load.cypher`
  (2533 węzły / 5825 relacji) + `docker-compose.yml`. **Import nie był uruchomiony** — na maszynie
  nie było Dockera; zweryfikowana jest tylko spójność CSV (każda krawędź ma oba końce).
- **`viewer/`** — sigma.js 3 + graphology, układ i metryki z networkx. Zastępuje zakładkę
  *Graf RDF* w Gradio (plotly + spring layout), która przy tej wielkości już nie wyrabiała.
- **Walidacja**: `dangling()` raportuje wiszące referencje — 30 sztuk: nazwy zamiast ID
  („Republic of Venice"), ogony po ID („person_235,"), zero-padding („place_01"),
  literówki („entity__37") i agregacja `la_1` wskazująca na nieistniejące `lm_1..3`.
- **Znalezione w danych**: 21 bytów politycznych ma **dublet w arkuszu People** (`old_person_ID`),
  19 z nich jest nadal używanych w listach → jeden byt = dwa węzły. Oznaczone
  `opus:supersedes`/`supersededBy`, **nie scalone** — decyzja należy do zespołu.
- Nowa zależność: `scipy` (wymagana przez layouty networkx).

### 2026-09-01 (graf: nazwy zamiast ID)
- **`app.py`**: helper `entity_label()` — dla URI encji zwraca `rdfs:label` / `schema:name` /
  `skos:prefLabel` (czyli kolumnę B arkuszy People/Places/Institutions), fallback: skrócone URI.
  Użyty w *Inspekcji listu* i w *Grafie RDF* (etykiety węzłów). Pełne URI z ID zostaje
  w tooltipie węzła (`title`) i w kolumnie OPUS — nic nie ginie, tylko się nie wyświetla.
- Blank node'y (autor/odbiorca/origin/destination) w *Inspekcji listu* pokazują teraz
  `Nazwa (certainty)` zamiast hasha `na94de95f96…`.
- Sam graf `.ttl` **bez zmian** — URI encji dalej oparte na ID OPUS (stabilny identyfikator).

### 2026-09-01 (uwagi do arkusza EMLO)
- **`LETTER Number`** (kol. A): nowy transform **`row_number`** — kolejne 1,2,3… (1–526).
  Reguła `editable: false` (numer liczy kod, nie config).
- **`EMLO ID of …`** (kol. L/Q/V/AA/AK + `EMLO PERSON ID` / `EMLO place ID`):
  `load_emlo_lookup()` obcina `emlo_short` do **samego ID** (`22855` zamiast
  `https://emlo.bodleian.ox.ac.uk/p/22855`) — zgodnie z przykładem EMLO. Zapisywane jako tekst.
- **`NOTES ON LETTER`** (kol. AI): przestawione na `hardcoded: null` — OPUS `notes`
  zawiera notatki wewnętrzne projektu, nie trafiają do partnera.

### 2026-08-26 (podpiecie crosswalku pod konwerter)
- **`converter.py`**: `load_emlo_lookup()` (czyta `emlo_lookup.json` obok skryptu, brak pliku → `{}`)
  + nowy transform **`emlo_id`** w `apply_letter_mapping()`. Wpisywany jest **`emlo_short`**
  (`https://emlo.bodleian.ox.ac.uk/p/22855`), nie UUID.
- **`mappings.json`**: 5 regul `EMLO ID of AUTHOR/RECIPIENT/ORIGIN PLACE/DESTINATION PLACE` +
  `EMLO ID PERSON MENTIONED` przestawione z `hardcoded:null` na `emlo_id` (pola `author_ID`,
  `recipient_ID`, `origin_place_ID`, `destination_place_ID`, `people_mentioned_IDs`).
- **Arkusze People / Places / Repositories**: kolumny `EMLO PERSON ID` / `EMLO place ID`
  wypelniane z tego samego lookupu.
- **Pokrycie** (526 listow): AUTHOR 512, RECIPIENT 357, ORIGIN 395, DESTINATION 302,
  PERSON MENTIONED 69; People 87/394, Places 90/128, Repositories 0/3.
- Listy `mentioned` zachowuja puste sloty (`p/700487;;;;`) — pozycje zgadzaja sie z `*_IDs` z OPUS.
- Self-check transformu w `converter._selfcheck()` (odpala sie przy kazdym uruchomieniu CLI).
- `app.py`: `emlo_id` dopisany do listy transformacji w edytorze mapowania.

### 2026-08-26 (crosswalk OPUS -> EMLO)
- **`emlo_lookup.py`** — nowy skrypt budujacy tabele powiazan encji OPUS z rekordami EMLO
  na podstawie dumpow w rootcie repo (`emlo_people_extended.jsonl` 35 861,
  `emlo_locations_extended.jsonl` 7 712, `emlo_organizations_extended.jsonl` 1 518).
  Dwa poziomy dopasowania: **wikidata** (Q-id, pewne) → **name** (klucz: bez diakrytykow,
  bez dat `fl./c.`, bez interpunkcji, tokeny posortowane → „Imie Nazwisko" = „Nazwisko, Imie";
  miejsca po pierwszym segmencie, bo EMLO ma „Venice, Veneto, Italy").
  Nazwy jednotokenowe dla osob odrzucane (`name_too_generic`) — „James I"/„Browne" wpadaly
  w inicjaly EMLO. Wielokrotne trafienia → `name_ambiguous` + lista kandydatow (nic nie zgaduje).
- **Wynik** (`emlo_lookup.csv` / `emlo_lookup.json`, 524 wiersze):
  People 393 → 87 jednoznacznych (34 wikidata + 53 name), 11 ambiguous, 12 too_generic, 283 brak;
  Places 128 → 90 jednoznacznych (55 + 35), 1 ambiguous, 37 brak;
  Institutions 3 → 0 (BL/TNA/… to repozytoria, nie ma ich w dumpie organizacji EMLO).
- **Niepodpiete pod konwerter** — kolumny `EMLO ID of AUTHOR/RECIPIENT/ORIGIN/DESTINATION`
  dalej puste. Do zrobienia po weryfikacji tabeli (decyzja: czy wpisywac `emlo_short`).
- Daty OPUS nie sluza do rozstrzygania ambiguous — wypelnione tylko w 17/396 rekordach.
- Uruchomienie: `python emlo_lookup.py [OPUS.xlsx] [out.csv] [out.json]` (self-check w `__main__`).

### 2026-07-24 (filtr konwersji + publiczny link)
- **Filtr listów** (nowe flagi workflow): `converter.py` przyjmuje
  `--require-completed`, `--require-checked`, `--project-person NAME`
  (`load()` filtruje arkusz listów; People/Places bez zmian; kolumny opcjonalne —
  brak w starszym modelu = filtr pomijany). Helper `truthy()` uznaje
  `true/yes/1/tak/x/y` za spełnione.
- **GUI** (zakładka *Edytor mapowania*): dwa checkboxy (`Tylko is_completed`,
  `Tylko is_checked`) + dropdown `project_person` (Wszyscy/Elisa/Jonathan/Szymon,
  pobierane z danych). Przekazywane do `run_conversion()` → konwerter.
  Zweryfikowano: 526 → 25 (completed) / 12 (checked) / 169 (Szymon).
- **Publiczny link**: `app.launch(server_name="0.0.0.0", share=True)` — dostęp w sieci
  lokalnej (`http://<IP>:7860`) oraz tymczasowy publiczny tunel `*.gradio.live`
  (ważny ~1 tydzień). Trwały hosting: `gradio deploy` (Hugging Face Spaces).

### 2026-07-24 (nowy model danych `20-07-2026`)
- Podpięto `OPUS_data_model 20-07-2026.xlsx` (domyślny plik w `app.py`).
- **Struktura**: 9 arkuszy bez zmian. W `Letter manifestations` **3 nowe kolumny**:
  `is_completed`, `project_person`, `is_checked` — flagi workflow/QA, **nieużywane**
  przez konwerter (poprawnie ignorowane; to nie treść listu). Do rozważenia: czy filtrować
  konwersję po `is_checked`/`is_completed` — **decyzja PHK/Szymona**.
- **Wolumen**: listy 428→531 (**526** po filtrze, 5 pustych wierszy), People 322→394,
  Places 99→128, Political entities 40→60. RDF: 12 458 → **17 537** trójek.
- Konwersja czysta (bez ostrzeżeń): `dec()` dalej łapie `place_49 = −0.0015∘`,
  filtr wierszy działa, KEYWORDS 53→**89** listów.

### 2026-07-24
**Poprawki (`converter.py`):**
- **Współrzędne**: nowy helper `dec()` normalizuje wartości lat/long (unicode-minus `−`,
  symbole stopnia `°`/`∘`). Naprawia błąd `place_49 = −0.0015∘`, który powodował, że
  rdflib nie potrafił rzutować na `xsd:decimal` i wpisywał śmieciową wartość do grafu.
  Użyty w RDF (`geo:lat`/`geo:long`) i w EMLO (Places). Self-check w kodzie.
- **`load_mappings()`**: ścieżka do `mappings.json` liczona względem lokalizacji skryptu,
  nie CWD. Wcześniej odpalenie konwertera z innego katalogu cicho zwracało `[]`
  i generowało **pusty** arkusz Letters.

**Decyzje mapowania:**
- **LETTER ID from PARTNER PROJECT** (komentarz Szymona #1): **pozostaje** `letter_manifestation_ID`.
  Zweryfikowano: EMLO People/Places wpisują ID z tabeli głównej OPUS do kolumny
  „ID from partner project" → mapowanie listów jest z nimi **spójne**. Sporne wartości
  (`Smith1_letter_7`) to composite ID OPUS, **nie** `letter_in_collection`. `LETTER Number`
  zostaje pusty (EMLO generuje własną numerację). Stare ID Roberta/Cezarego są w `notes`
  (`„…in the old chart"`, 48/53 listów) — do EMLO tylko po decyzji + wskazaniu kolumny docelowej.

**Poprawki znalezione przy uruchomieniu apki:**
- **Filtr wierszy** (`converter.is_letter_row` + `app.load_opus`): odrzuca ID zawierające
  spację. Usuwa 2 śmieciowe wiersze z kolumny ID (`"Elisa until here"`,
  `"BASIC KEYWORDS: …"`) → **418** listów zamiast 420. Wcześniej trafiały do EMLO
  i psuły apkę (nieprawidłowy URI RDF). Filtr dokręcony w obu miejscach dla spójności.
- **`app.py --opus`**: domyślna ścieżka miała podkreślnik (`OPUS_data_model_4-06-2026.xlsx`),
  a plik ma spację (`OPUS_data_model 4-06-2026.xlsx`) → apka nie startowała bez jawnego `--opus`.

**Weryfikacje (bez zmian w kodzie):**
- **Keywords** (komentarz #7): `keywords_manual` **jest** obsługiwane, 53/53 listów w EMLO.
  `keywords_aggregated` puste (0) i **nie** nadpisuje — fallback to `manual OR aggregated`.
- **Certainty** (#2/#3): wszystkie wartości OPUS ∈ {certain, inferred, uncertain, approximate, puste};
  `certain`/puste = brak flagi (model domyślny). Nic nie ginie.
- **Political entities** (#6): 43 listy mają `political_entities_mentioned_names` —
  pomijane w EMLO (format nie przewiduje) **oraz w RDF** (0 obsługi). Do rozważenia dla RDF.

**Dokumentacja:** utworzono `DOCUMENTATION.md`.
