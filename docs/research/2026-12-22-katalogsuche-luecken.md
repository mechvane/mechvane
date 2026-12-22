# Lückenerkennung der Katalogsuche (#383), 2026-12-22

Katalog: 367 Einträge nach der Vollprüfung (#380). Ziel aus #383: `empty_ok` ≥ 0,5 auf den unabhängigen Sätzen ohne größeren Verlust bei hit@5.

## Vorgehen

- Neuer Entwicklungssatz `tests/knowledge/fragen_entwicklung.jsonl`: 120 Fragen (60 mit, 60 ohne Antwort, je zur Hälfte de/en), geschrieben von einem
  Agenten, der weder Suchcode noch Glossar noch vorhandene Fragen kannte. Fragen ohne Antwort in drei Gruppen: `fern` (fremdes Thema), `nah`
  (Nachbarthema, gleiche Wörter), `wert` (bekanntes Thema, Größe oder Werkstoff fehlt).
- Eingestellt nur auf `fragen`, `fragen_holdout` und dem Entwicklungssatz. Die unabhängigen Sätze wurden zweimal gemessen: einmal nach dem Festlegen der
  ersten Fassung, einmal nach dem Umbau aus dem Review (unten). Der Umbau folgt einem Entwurfsgrund, nicht einer Feineinstellung, trotzdem sind die
  Sätze damit nicht mehr ganz unberührt.

## Befund

Die Trefferstärke trennt fremde Themen von beantworteten Fragen, aber nicht fehlende Werte zu bekannten Themen (Median im alten Maß: Antwort 13,1;
fern 4,5; nah 7,6; wert 10,4). Wer nach einem fehlenden Werkstoff fragt, benutzt dieselben Wörter wie jemand, dessen Antwort da ist. Ohne verlorene
Antworten im Entwicklungssatz erkennt eine Schwelle dort höchstens rund ein Viertel der Lücken. **0,5 ist mit gemeinsamen Wörtern nicht erreichbar.**

**Verworfen: solche Fragen leer beantworten.** Die erste Fassung tat das und brachte `empty_ok` auf 0,4 (Neon) und 0,2 (Sonnet). Der Preis: 14 von 255
beantwortbaren Fragen bekamen „nothing in the catalog“ (vorher 1), hit@5 fiel auf 0,85 und 0,825. Ein verschwiegener Treffer ist schlimmer als ein
markierter.

## Änderung

1. Rangfolge: K1 1,2 → 1,6, Abdeckung mit Exponent 0,5 statt 1, Gewicht des Geltungsbereichs 2,0 → 1,2.
2. Jeder Treffer nennt mit `missing` die Wörter der Frage, die er **nicht** enthält (statt `matched`). Wortteile und einzelne Ziffern gelten nicht als
   enthalten: „blech“ belegt kein „Kupferblech“, 6 und 4 kein „Ti-6Al-4V“.
3. Enthält der beste Treffer weniger als 40 % der Fragebegriffe und bleibt unter 8,5 Punkten, trägt die Antwort `weak: true` und der Hinweis beginnt mit
   „probably a gap“.
4. Der Hinweistext verlangt `knowledge_gap`, wenn das Gefragte fehlt, und verbietet, einen Nachbarwert zu übertragen. Das Urteil fällt der Agent.

## Ergebnis (Katalog mit 367 Einträgen)

| Satz | hit@5 alt → neu | Fragen ohne Antwort: leer, `weak` oder fehlendes Wort genannt | mit Antwort: leer |
|---|---|---|---|
| Entwicklung (60+60) | 0,933 → 0,95 | 8 leer, 52 mit fehlendem Wort | 1 |
| Bewertung (61+9) | 0,934 → 0,918 | 6 leer, 3 mit fehlendem Wort | 1 |
| Holdout (54+14) | 0,87 → 0,926 | 5 leer, 9 mit fehlendem Wort | 0 |
| unabhängig Neon (40+10) | 0,875 → 0,90 | 1 leer, 9 mit fehlendem Wort | 0 |
| unabhängig Sonnet (40+10) | 0,875 → 0,875 | 1 leer, 8 mit fehlendem Wort | 1 |

## Grenzen

- `missing` nennt auch Wörter, die der Eintrag sinngemäß enthält („Alu“ gegen Aluminium, „tief“ gegen Einschraubtiefe), im Schnitt zwei je Treffer. Zahlen aus
  `werte` stehen nicht im Index und erscheinen als fehlend. Folge kann sein, dass Agenten unnötig Lücken melden. Umgekehrt ist ein fehlendes `missing` kein
  Beweis; der Hinweistext sagt das.
- Ob Agenten den Hinweis beachten, prüfen die Praxistests (Sonderwoche, Paket 6).
- `empty_ok` bleibt Anzeige, keine Schwelle in `check.py`.
- Weiter käme man nur mit Bedeutung statt Wörtern (Embeddings oder ein Modell als Richter), das kostet eine Abhängigkeit oder Kontingent: nicht jetzt.
