# Messung der unabhängigen Fragensätze (#378, #332 Teil 2), 2026-12-21

Katalog auf `main` (57f10b8): 358 Einträge, Suche `mechvane.katalog_suche.suche`, k = 5, ohne private Einträge.

## Regel für Mehrfach-Erwartungen

**Ein Treffer auf eine der erwarteten IDs genügt** (so steht es seit #285 in `tests/knowledge/eval.py`: „any one of them
counts“; Rang = erste erwartete ID in der Liste). „Alle“ würde Paraphrasen und gleichwertige Zweitquellen bestrafen
(9 Paraphrasen-Paare zwischen den Sätzen, Mehrfach-Erwartungen: Neon 4, Sonnet 10). Die Regel gilt für alle Sätze.

## Kodierung der Negativfragen

Beide unabhängigen Sätze markieren Fragen ohne Antwort mit `erwartet: []`, aber `art` ist `wert`/`regel`, nicht `keine`.
`eval.py` zählt sie dann als verfehlte Antwortfragen (Neon hit@5 0,72 statt 0,90). Gemessen wurde deshalb mit
`erwartet == []` ⇒ `art = "keine"`. Die Dateien selbst bleiben bis zum PR unverändert (eingefroren); dort `art` auf
`keine` setzen oder `eval.py` leere Erwartungen als „keine“ werten lassen.

## Ergebnis

hit@5 / MRR / empty_ok (n Antwortfragen + n keine):

| Satz | alle | de | en |
|---|---|---|---|
| `fragen` (Bewertung, getuned) | 0,918 / 0,712 / 0,778 (61+9) | 0,935 / 0,799 / 1,0 (31+4) | 0,9 / 0,622 / 0,6 (30+5) |
| `fragen_holdout` | 0,907 / 0,76 / 0,429 (54+14) | 0,962 / 0,869 / 0,714 (26+7) | 0,857 / 0,658 / 0,143 (28+7) |
| `fragen_unabhaengig_neon` | **0,9 / 0,779 / 0,0** (40+10) | 0,95 / 0,86 / 0,0 (20+5) | 0,85 / 0,698 / 0,0 (20+5) |
| `fragen_unabhaengig_sonnet` | **0,85 / 0,662 / 0,1** (40+10) | 0,9 / 0,671 / 0,0 (20+5) | 0,8 / 0,654 / 0,2 (20+5) |

## Befund

1. **Treffer halten:** Auf zwei Sätzen, die die Suche nie gesehen hat, liegt hit@5 bei 0,85–0,90 (de 0,90–0,95,
   en 0,80–0,85), MRR 0,66–0,78. Das ist nahe am Holdout; die Suche ist für Antwortfragen nicht nennenswert überangepasst.
2. **Lückenerkennung funktioniert nicht:** `empty_ok` 0,0 (Neon) und 0,1 (Sonnet). Fast jede Frage ohne Antwort bekommt
   einen Treffer, meist einen thematisch benachbarten (Passfeder → Sicherungsring, O-Ring 5,3 → O-Ring-Nut 2 mm,
   42CrMo4-Härtetemperatur → Werkstoffeintrag 42CrMo4). Die 0,5-Schwelle aus #324 war auf Bewertungs- und Holdout-Satz
   eingestellt; mit wachsendem Katalog (Dauerauftrag, 358 Einträge) fällt auch dort der Holdout auf 0,429, deshalb ist
   `check.py` (`katalog_suche … empty_ok >= 0.5`) spätestens seit dem Torlauf in der Nacht auf 2026-12-21 auf `main` rot.
3. Mehrere Fehlschläge sind Nachbarn mit gleichem Thema, aber anderem Wert (u42, n46, u49): Ein Score-Schwellwert allein
   kann das nicht trennen. Für Agenten heißt das: Ein Treffer der Katalogsuche ist ein Kandidat, keine Antwort; das
   Werkzeug muss es so sagen, bis die Lückenerkennung messbar trägt.

## Folgerungen (Vorschlag)

- Die blockierende `empty_ok`-Schwelle in `check.py` durch eine reine Anzeige ersetzen und die Treffer-Schwellen auf den
  unabhängigen Sätzen als neue Regression aufnehmen (z. B. hit@5 ≥ 0,80). Braucht PR (Testlogik).
- #332 Teil 2 (Rangabstand 1. zu 2. Treffer, Idee aus PR #356) gegen die unabhängigen Sätze messen, nicht gegen die
  getunten. Ziel empty_ok ≥ 0,5 ohne hit@5-Verlust > 0,05.
- Neue Fragen für Tuning nur aus Bewertungssatz und Holdout; die unabhängigen Sätze bleiben Messlatte.

Skript: einmalig, `eval.evaluate` mit obiger Normalisierung (nicht eingecheckt).
