# Wohnkompass Schweiz

Eine Plattform, die Wohnungsinserate der grossen Schweizer Immobilienportale an einem Ort zusammenführt
und den Preis jeder Wohnung mit einem KI-Modell schätzt.

* **Aggregation:** Homegate, ImmoScout24, Comparis, Newhome und Flatfox über austauschbare Datenquellen-Adapter.
  Die gleiche Wohnung auf mehreren Plattformen wird erkannt und nur einmal angezeigt („auch inseriert auf …“).
* **KI-Preisschätzung:** Für jedes Inserat ein geschätzter Marktwert mit 80-%-Preisspanne und einer Bewertung
  (Schnäppchen / marktgerecht / über Marktwert). Dazu gibt es einen Rechner, der für beliebige Wohnungen den
  Preis schätzt und vergleichbare Angebote in der Nähe zeigt.
* **Tauschwohnungen ausblenden:** Tauschwohnungen werden im Inseratstext erkannt (DE/FR/IT/EN) und sind
  standardmässig ausgeblendet. Ein Schalter blendet sie wieder ein.
* **Filter:** Zimmer, Wohnfläche, Preis, Ausstattung (13 Merkmale), Ort/PLZ mit Umkreis, Kanton, Seesicht,
  ÖV-Anbindung (Distanz zur Haltestelle, Zug/Tram/Bus/Schiff, Reisezeit ins nächste Zentrum), Plattform und
  „nur Schnäppchen“.
* **Ansichten:** Liste und Karte (Leaflet/OpenStreetMap), Detailansicht mit Preisanalyse, Miete und Kauf.
  Filter werden in der URL gespeichert, damit sich eine Suche teilen lässt.

## Schnellstart

```bash
cd swiss-realestate
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

Dann <http://localhost:8000> öffnen. Beim ersten Start ist die Datenbank leer. Die App importiert dann die
konfigurierten Quellen (standardmässig **Demo-Daten**) und trainiert das Modell, was rund 30 Sekunden dauert.

Tests:

```bash
python -m pytest -q
```

### Container / OpenShift

```bash
podman build -f Containerfile -t wohnkompass .
podman run -p 8080:8080 -v wohnkompass-data:/opt/app-root/src/data wohnkompass
```

Auf OpenShift (das Image läuft mit beliebiger UID):

```bash
oc new-app https://github.com/<org>/DO180-apps --context-dir=swiss-realestate --strategy=docker --name=wohnkompass
oc set env deployment/wohnkompass ADMIN_TOKEN=<geheim>
oc expose service/wohnkompass
```

Für dauerhafte Daten ein PersistentVolume auf `/opt/app-root/src/data` mounten.

> Der Containerfile wurde in der Entwicklungsumgebung nicht gebaut, weil dort kein Container-Daemon lief.
> App und Tests wurden direkt mit Python geprüft.

## Datenquellen – wichtig

| Plattform    | Zugang                                                                                   |
|--------------|------------------------------------------------------------------------------------------|
| Flatfox      | Öffentliche Listing-API (`/api/v1/public-listing/`), Adapter `flatfox` ist eingebaut      |
| Homegate     | Kein offenes API: Zugang über Partner-/Datenlizenz → generischer Feed-Adapter             |
| ImmoScout24  | wie Homegate (beide gehören zur SMG Swiss Marketplace Group)                              |
| Comparis     | Kein offenes API → Feed-Adapter                                                           |
| Newhome      | Kein offenes API → Feed-Adapter                                                           |

Homegate, ImmoScout24, Comparis und Newhome verbieten das automatisierte Auslesen (Scraping) in ihren
Nutzungsbedingungen und schützen ihre Seiten technisch dagegen. Diese App enthält deshalb **keine HTML-Scraper**.
Für den produktiven Betrieb braucht es eine Datenvereinbarung mit den Portalen (oder mit Maklern, die ihre
Inserate z.B. per IDX-Export liefern). Der Feed-Adapter liest solche Exporte ein.

Solange keine echten Quellen konfiguriert sind, läuft die App mit **synthetischen Demo-Inseraten** für alle
26 Kantone. Sie sind realistisch verteilt (Preisniveau pro Ort, Seesicht, ÖV, Duplikate über Plattformen,
Tauschwohnungen) und werden in der Oberfläche deutlich als Demo gekennzeichnet.

### Quellen konfigurieren

```bash
# Nur Flatfox (öffentliche API) + ÖV-Anreicherung über transport.opendata.ch
SOURCES=flatfox TRANSIT_ENRICH=true python -m app.ingest

# Lizenzierter Homegate-Feed (JSON) mit Feld-Mapping
export FEED_HOMEGATE_URL=https://partner.example/export.json
export FEED_HOMEGATE_TOKEN=...            # wird als "Authorization: Bearer" gesendet
export FEED_HOMEGATE_RECORDS_PATH=data.items
export FEED_HOMEGATE_MAPPING='{"source_id":"id","price":"prices.rent.gross","area_m2":"characteristics.livingSpace"}'
SOURCES=flatfox,homegate python -m app.ingest
```

Das kanonische Feed-Format zeigt `examples/feed-example.json`. Felder, die im Mapping fehlen, werden unter
ihrem kanonischen Namen gesucht. CSV geht ebenfalls (`FEED_<NAME>_FORMAT=csv`). Eine neue Plattform braucht
nur eine `FEED_<NAME>_URL`. Für eine echte API schreibt man eine Unterklasse von `SourceAdapter`
(siehe `app/sources/flatfox.py`).

Hinweis: Der Flatfox-Adapter folgt der öffentlichen API, konnte in der Entwicklungsumgebung aber nicht live
getestet werden (kein Netzzugang). Das Parsen ist defensiv geschrieben und mit einem Beispiel-Datensatz getestet.

## Konfiguration

| Variable               | Standard                | Bedeutung                                                      |
|------------------------|-------------------------|----------------------------------------------------------------|
| `SOURCES`              | `demo`                  | Kommagetrennte Quellen: `demo`, `flatfox`, `homegate`, …       |
| `DATABASE_PATH`        | `data/listings.db`      | SQLite-Datenbank                                               |
| `MODEL_DIR`            | `data/models`           | Gespeicherte Modelle                                           |
| `AUTO_SEED`            | `true`                  | Bei leerer DB beim Start importieren und trainieren            |
| `DEMO_LISTINGS`        | `2500`                  | Anzahl Demo-Wohnungen (plus Duplikate auf anderen Plattformen) |
| `TRANSIT_ENRICH`       | `false`                 | Nächste ÖV-Haltestelle und Reisezeit via transport.opendata.ch |
| `TRANSIT_MAX_LOOKUPS`  | `500`                   | Max. ÖV-Abfragen pro Import (Ergebnisse werden gecacht)        |
| `FLATFOX_MAX_PAGES`    | `20`                    | Seiten à 100 Inserate (davon sind nur ca. 8 % Wohnungen)       |
| `FLATFOX_PARAMS`       | leer                    | Zusätzliche API-Filter, z.B. `object_category=APARTMENT`       |
| `REQUEST_DELAY_S`      | `1.0`                   | Pause zwischen API-Anfragen                                    |
| `ADMIN_TOKEN`          | leer                    | Schützt `POST /api/admin/refresh`; **in Produktion setzen**    |

Regelmässige Aktualisierung, z.B. per Cronjob/OpenShift CronJob: `python -m app.ingest`
(importiert alle Quellen, entfernt nicht mehr vorhandene Inserate und trainiert das Modell neu).
Läuft der Server bereits, lädt er das neue Modell nach `POST /api/admin/refresh`.

## Architektur

```
Quellen-Adapter ─► Normalisierung & Anreicherung ─► SQLite ─► Duplikaterkennung ─► KI-Training ─► Bewertung
 (demo, flatfox,     • Tauschwohnung erkennen                                         (pro Miete/Kauf)
  Feeds)             • Seesicht erkennen                                                     │
                     • Ausstattung (Text + Attribute)                                         ▼
                     • Kanton/Koordinaten                         FastAPI  ◄──────────  Modelle (joblib)
                     • ÖV (transport.opendata.ch)                    │
                                                                    ▼
                                                        Web-Frontend (Vanilla JS + Leaflet)
```

| Datei                         | Inhalt                                                               |
|-------------------------------|----------------------------------------------------------------------|
| `app/sources/`                | Adapter: `demo.py`, `flatfox.py`, `feed.py` (lizenzierte Feeds)      |
| `app/enrichment.py`           | Erkennung von Tauschwohnungen, Seesicht und Ausstattung (DE/FR/IT/EN) |
| `app/dedup.py`                | Plattformübergreifende Duplikaterkennung                             |
| `app/transit.py`              | ÖV-Anreicherung mit Cache                                            |
| `app/ml/price_model.py`       | KI-Preismodell                                                       |
| `app/search.py`               | Filter → SQL, Ergebnisformat                                         |
| `app/main.py`                 | REST-API und Auslieferung des Frontends                              |
| `static/`                     | Frontend (ohne Build-Schritt)                                        |

## Das KI-Modell

* **Algorithmus:** Gradient Boosting (`HistGradientBoostingRegressor`, scikit-learn) auf dem logarithmierten
  Preis, getrennt für Miete und Kauf.
* **Merkmale:** Zimmer, Fläche, Stockwerk, Gebäudealter, Koordinaten, Kanton, 13 Ausstattungsmerkmale, Seesicht,
  befristet, Distanz zur ÖV-Haltestelle, Verkehrsmittel, Reisezeit ins nächste Zentrum. Fehlende Werte verarbeitet
  das Modell direkt.
* **Saubere Trainingsdaten:** Tauschwohnungen sind ausgeschlossen, weil ihre Mieten meist auf alten Verträgen
  beruhen. Von plattformübergreifenden Duplikaten zählt nur ein Exemplar, ebenso werden Ausreisser beim Preis
  pro m² entfernt.
* **Ehrliche Kennzahlen:** 60 % Training, 20 % Kalibrierung, 20 % Test. Die angezeigten Werte (Ø Abweichung,
  R², Trefferquote der Spanne) stammen aus dem Testdatensatz.
* **Preisspanne:** Quantil-Modelle (10 %/90 %) mit konformer Kalibrierung, damit die 80-%-Spanne wirklich
  rund 80 % der Fälle trifft.
* **Deal-Bewertung ohne Selbstbetrug:** Inserate, mit denen trainiert wurde, werden mit
  5-fach-Kreuzvalidierung (Out-of-Fold) bewertet. Ein Modell, das ein Inserat bereits kennt, würde dessen
  Preis bestätigen und Schnäppchen verdecken. Als Schnäppchen gilt ein Preis unter der 80-%-Spanne, d.h.
  eine Abweichung, die über die Modellunsicherheit hinausgeht.

Auf den Demo-Daten erreicht das Mietmodell R² ≈ 0.86 bei ±11 % durchschnittlicher Abweichung. Die Demo-Daten
enthalten absichtlich Rauschen sowie Schnäppchen und überteuerte Angebote. Wie gut das Modell mit echten
Daten ist, hängt von deren Menge und Qualität ab. Die Kennzahlen zeigt die Seite „KI-Modell“.

## API

| Methode & Pfad              | Beschreibung                                                                 |
|-----------------------------|------------------------------------------------------------------------------|
| `GET /api/listings`         | Suche. Parameter: `offer_type`, `rooms_min/max`, `area_min/max`, `price_min/max`, `features` (kommagetrennt, alle müssen zutreffen), `cantons`, `location`, `radius_km`, `lake_view`, `hide_swap` (Standard `true`), `transit_max_m`, `transit_types`, `travel_max_min`, `sources`, `deal_only`, `sort`, `page`, `page_size` |
| `GET /api/listings/{id}`    | Detail inkl. Beschreibung und allen Plattformen                              |
| `GET /api/map`              | Kartenpunkte für dieselben Filter                                            |
| `GET /api/meta`             | Filteroptionen, Plattformen mit Anzahl, Kantone, Modellkennzahlen            |
| `GET /api/locations`        | Orte für die Autovervollständigung                                           |
| `POST /api/predict`         | Preisschätzung: `{"rooms":3.5,"area_m2":85,"location":"Zürich","features":["balkon"],"lake_view":true}` |
| `GET /api/model`            | Kennzahlen und Einflussfaktoren der Modelle                                  |
| `POST /api/admin/refresh`   | Quellen neu importieren und Modell neu trainieren (Header `X-Admin-Token`)   |

Interaktive Doku: <http://localhost:8000/docs>

## Grenzen

* **Kanton:** Er wird aus der Postleitzahl bestimmt. Eingebaut ist eine grobe Bereichstabelle (PLZ-Gebiete
  halten sich nicht exakt an Kantonsgrenzen). Für exakte Werte `python scripts/build_plz.py` ausführen: Das
  Skript lädt die GeoNames-Daten und schreibt `app/data/plz_canton.json`, die die App dann bevorzugt.
* **Unsichere Schätzungen:** Inserate mit ungewöhnlichem Verhältnis von Fläche zu Zimmerzahl (unter 10 oder über
  60 m² pro Zimmer) oder mit einer Fläche ausserhalb des Trainingsbereichs bekommen keine KI-Bewertung. Sie
  gehen auch nicht ins Training ein.

* Seesicht und Tauschwohnungen werden aus dem Inseratstext erkannt, ausser die Plattform liefert ein eigenes
  Merkmal. Inserate ohne entsprechende Angabe können nicht erkannt werden.
* Die Kartenkacheln kommen von OpenStreetMap. Für viel Verkehr einen eigenen Kachel-Anbieter verwenden
  (OSM Tile Usage Policy).
* SQLite reicht für einige 100'000 Inserate. Für mehr Last eignet sich PostgreSQL/PostGIS.
