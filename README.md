# Stromzähler

Webapp zum Erfassen von Zählerständen, mit Jahreshochrechnung und Diagrammen.

## Starten

```bash
echo "APP_PASSWORD=ein-gutes-passwort" > .env   # optional, empfohlen
docker compose up -d --build
```

Danach <http://localhost:8080> öffnen (Benutzer `admin`). Die App spricht nur HTTP;
für Zugriff aus dem Internet gehört ein Reverse-Proxy mit HTTPS davor.

## Daten aus APEX übernehmen

1. In APEX den Report mit den Ablesungen als Excel oder CSV herunterladen
   (*Aktionen → Herunterladen*).
2. In der App *Einstellungen → Import / Export* die Datei wählen.
3. Vorschau prüfen und importieren.

Erkannt werden Spalten wie `Datum`/`Ablesedatum` und `Stand`/`Zählerstand`/`Wert`
(optional `Notiz`/`Bemerkung`). Enthält der Export mehrere Zähler, je Zähler eine
Datei erstellen.

## Funktionen

- Ablesungen erfassen, bearbeiten, löschen; Plausibilitätsprüfung; Zählerwechsel
- Mehrere Zähler (Bezug und Einspeisung)
- Tarife mit Gültigkeitsdatum: Kosten, Abschläge, Nachzahlung/Guthaben
- Monats- und Summendiagramm im Vergleich zum Vorjahr
- Import aus Excel (.xlsx) und CSV, Export als CSV

## So wird gerechnet

- Eine Ablesung gilt am Ende ihres Tages: Der Jahresverbrauch ist die Differenz
  der Stände am 31.12. Zwischen zwei Ablesungen wird der Verbrauch gleichmäßig
  auf die Tage verteilt.
- Hochrechnung: Fehlende Tage werden aus dem Verbrauch desselben Tages im Vorjahr
  geschätzt, skaliert mit „dieses Jahr / Vorjahr“ im bisher gemessenen Zeitraum
  (ab 30 gemeinsamen Tagen, begrenzt auf 0,5 bis 1,5).
- Ohne Vorjahreswert gilt der Durchschnitt der letzten 365 gemessenen Tage. Im
  ersten Jahr ist die Prognose daher nicht saisonbereinigt.
- Kosten: Verbrauch × Arbeitspreis + Grundpreis; das Kalenderjahr muss nicht dem
  Abrechnungszeitraum deines Versorgers entsprechen.

## Sicherung

```bash
docker compose stop
docker compose cp stromzaehler:/data ./backup
docker compose start
```

## Entwicklung

```bash
pip install -r requirements.txt pytest
pytest
DB_PATH=./dev.db python -m app.main
```
