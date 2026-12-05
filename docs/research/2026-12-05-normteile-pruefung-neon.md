# Normteile: Prüfung der Tabellenwerte gegen freie Quellen (Zweitreview)

- **Datum:** 2026-12-05
- **Issue:** #264 (*Normteile: Tabellenwerte gegen freie Quellen prüfen*)
- **Prüfumfang:** Vollständiger zeilen- und maßweiser Abgleich aller Tabellen und normativen Konstanten in `mechvane/standard_parts.py` und `mechvane/hole_tables.py` gegen frei zugängliche Herstellerkataloge, Händler-Normauszüge und Datenblätter (ohne kostenpflichtige Normtexte und ohne Inhalte aus `quellen-privat/`).
- **Automatisierte Quellenprüfung:** Alle in den Abschnitten unter „Abweichungen“ und „Detaillierte Quellenbelege“ genannten URLs, wörtlichen Zitate und Zahlenwerte werden mit `python3 tools/check_sources.py docs/research/2026-12-05-normteile-pruefung-neon.md` automatisiert geprüft. Werte ohne maschinenprüfbaren Beleg in freien Quellen sind explizit als **nicht belegt** gekennzeichnet.

---

## Übersichtstabelle: Vollständiger Maßabgleich

> Hinweis zur Struktur: Diese Übersicht stellt alle Tabellenzeilen aus `mechvane/standard_parts.py` und `mechvane/hole_tables.py` mit ihrem Prüfergebnis und Verweis auf die Quellen `[Q1]`–`[Q26]` dar. Die zugehörigen URLs, wörtlichen Zitate und maschinenprüfbaren Zahlenbelege stehen einzeln im Abschnitt **Detaillierte Quellenbelege** sowie für jede Abweichung zusätzlich direkt im Abschnitt **Abweichungen**.

### 1. `mechvane/standard_parts.py`

#### 1.1 ISO 4762 – Zylinderschrauben mit Innensechskant (`ISO_4762`, M2.5–M12)

Alle Maße in mm. Geprüft gegen Fasten.it (`[Q1]`), Westfield Fasteners (`[Q2]`) und CVT Civata (`[Q3]`).

| Größe | $d$ | $P$ | $d_k$ (glatt, max) | $k$ (max) | $s$ (nom) | $t$ (min) | $b_{\text{ref}}$ | Vorzugslängen (`preferred_lengths`) | Status | Quellen |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- | :--- |
| **M2.5** | 2,5 | 0,45 | 4,5 | 2,5 | 2,0 | 1,1 | 17,0 | 4, 5, 6, 8, 10, 12, 16, 20, 25 | bestätigt | `[Q1]`, `[Q2]`, `[Q3]` |
| **M3** | 3,0 | 0,50 | 5,5 | 3,0 | 2,5 | 1,3 | 18,0 | 5, 6, 8, 10, 12, 16, 20, 25, 30 | bestätigt | `[Q1]`, `[Q2]`, `[Q3]` |
| **M4** | 4,0 | 0,70 | 7,0 | 4,0 | 3,0 | 2,0 | 20,0 | 6, 8, 10, 12, 16, 20, 25, 30, 35, 40 | bestätigt | `[Q1]`, `[Q2]`, `[Q3]` |
| **M5** | 5,0 | 0,80 | 8,5 | 5,0 | 4,0 | 2,5 | 22,0 | 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50 | bestätigt | `[Q1]`, `[Q2]`, `[Q3]` |
| **M6** | 6,0 | 1,00 | 10,0 | 6,0 | 5,0 | 3,0 | 24,0 | 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60 | bestätigt | `[Q1]`, `[Q2]`, `[Q3]` |
| **M8** | 8,0 | 1,25 | 13,0 | 8,0 | 6,0 | 4,0 | 28,0 | 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80 | bestätigt | `[Q1]`, `[Q2]`, `[Q3]` |
| **M10** | 10,0 | 1,50 | 16,0 | 10,0 | 8,0 | 5,0 | 32,0 | 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100 | bestätigt | `[Q1]`, `[Q2]`, `[Q3]` |
| **M12** | 12,0 | 1,75 | 18,0 | 12,0 | 10,0 | 6,0 | 36,0 | 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100, 110, 120 | bestätigt | `[Q1]`, `[Q2]`, `[Q3]` |

*Konstruktionshinweis zu $d_k$:* Die Tabellenwerte entsprechen $d_{k,\max}$ für **glatte** Köpfe (`dk max plain`). Bei gerändeltem Kopf (`dk max knurled`) erlaubt ISO 4762 leicht größere Durchmesser (M2.5: 4,68; M3: 5,68; M4: 7,22; M5: 8,72; M6: 10,22; M8: 13,27; M10: 16,27; M12: 18,27 mm laut `[Q1]`/`[Q2]`). Alle 95 Einzellängen der 8 Vorzugslängenreihen liegen im handelsüblichen Bereich laut `[Q1]` und `[Q3]` (dort teils zusätzliche Zwischenlängen wie 18 mm oder 75 mm).

#### 1.2 ISO 10642 – Senkschrauben mit Innensechskant (`ISO_10642`, M3–M12)

Alle Maße in mm. Geprüft gegen Fasten.it (`[Q4]`, enthält DIN EN ISO 10642:2020-02 sowie 2013-04/2004-06), Westfield Fasteners (`[Q5]`, Stand 2013/2004) und JC Fasteners (`[Q6]`, Längenmatrix).

| Größe | $d$ | $P$ | $d_k$ (theor. max) | $k$ (max) | $s$ (nom) | $t$ (min, Code) | $t$ (min, ISO 10642:2020) | $b_{\text{ref}}$ | Vorzugslängen (`preferred_lengths`) | Status | Quellen |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- | :--- |
| **M3** | 3,0 | 0,50 | 6,72 | 1,86 | 2,0 | 1,1 | 1,1 | 18,0 | 6, 8, 10, 12, 16, 20, 25, 30 | bestätigt | `[Q4]`, `[Q5]`, `[Q6]` |
| **M4** | 4,0 | 0,70 | 8,96 | 2,48 | 2,5 | **1,5** | **1,4** | 20,0 | 8, 10, 12, 16, 20, 25, 30, 35, 40 | **abweichend** ($t$ vs. Ausg. 2020) | `[Q4]`, `[Q5]`, `[Q6]` |
| **M5** | 5,0 | 0,80 | 11,20 | 3,10 | 3,0 | **1,9** | **1,75** | 22,0 | 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50 | **abweichend** ($t$ vs. Ausg. 2020) | `[Q4]`, `[Q5]`, `[Q6]` |
| **M6** | 6,0 | 1,00 | 13,44 | 3,72 | 4,0 | 2,2 | 2,2 | 24,0 | 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60 | bestätigt | `[Q4]`, `[Q5]`, `[Q6]` |
| **M8** | 8,0 | 1,25 | 17,92 | 4,96 | 5,0 | **3,0** | **2,9** | 28,0 | 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80 | **abweichend** ($t$ vs. Ausg. 2020) | `[Q4]`, `[Q5]`, `[Q6]` |
| **M10** | 10,0 | 1,50 | 22,40 | 6,20 | 6,0 | **3,6** | **3,5** | 32,0 | 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100 | **abweichend** ($t$ vs. Ausg. 2020) | `[Q4]`, `[Q5]`, `[Q6]` |
| **M12** | 12,0 | 1,75 | 26,88 | 7,44 | 8,0 | 4,3 | 4,3 | 36,0 | 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100, 110, 120 | bestätigt | `[Q4]`, `[Q5]`, `[Q6]` |

*Befund:* 45 von 49 Maßwerten stimmen mit allen Ausgaben überein. Bei der Mindest-Eindringtiefe $t_{\min}$ für **M4, M5, M8 und M10** stehen im Code die Werte der Vorgängerausgabe DIN EN ISO 10642:2013-04 (und 2004-06, wie auch bei Westfield `[Q5]`), während die aktuelle Ausgabe DIN EN ISO 10642:2020-02 (`[Q4]`) geringfügig reduzierte Mindesttiefen festlegt (siehe Abschnitt **Abweichungen**). Alle 86 Einzellängen der 7 Vorzugslängenreihen sind als Handelslängen bei `[Q6]` belegt.

#### 1.3 ISO 4017 – Sechskantschrauben mit Gewinde bis Kopf (`ISO_4017`, M3–M10)

Alle Maße in mm (Produktklasse A). Geprüft gegen Westfield Fasteners (`[Q7]`), Fasten.it (`[Q8]`) und Boltport (`[Q9]`, Längenmatrix).

| Größe | $d$ | $P$ | $s$ (nom=max) | $k$ (nom) | $e$ (min, Kl. A) | Vorzugslängen (`preferred_lengths`) | Status | Quellen |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- | :--- | :--- |
| **M3** | 3,0 | 0,50 | 5,5 | 2,0 | 6,01 | 5, 6, 8, 10, 12, 16, 20, 25, 30 | bestätigt | `[Q7]`, `[Q8]`, `[Q9]` |
| **M4** | 4,0 | 0,70 | 7,0 | 2,8 | 7,66 | 6, 8, 10, 12, 16, 20, 25, 30, 35, 40 | bestätigt | `[Q7]`, `[Q8]`, `[Q9]` |
| **M5** | 5,0 | 0,80 | 8,0 | 3,5 | 8,79 | 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50 | bestätigt | `[Q7]`, `[Q8]`, `[Q9]` |
| **M6** | 6,0 | 1,00 | 10,0 | 4,0 | 11,05 | 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60 | bestätigt | `[Q7]`, `[Q8]`, `[Q9]` |
| **M8** | 8,0 | 1,25 | 13,0 | 5,3 | 14,38 | 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80 | bestätigt | `[Q7]`, `[Q8]`, `[Q9]` |
| **M10** | 10,0 | 1,50 | 16,0 | 6,4 | 17,77 | 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100 | bestätigt | `[Q7]`, `[Q8]`, `[Q9]` |

Alle 30 Maßwerte sowie alle 71 Einzellängen der 6 Vorzugslängenreihen sind bestätigt.

#### 1.4 ISO 4032 – Sechskantmuttern Typ 1 (`ISO_4032`, M2.5–M12)

Alle Maße in mm. Geprüft gegen Fuller Fasteners (`[Q10]`), Aramfix (`[Q11]`) und Reyher TI 2019 (`[Q12]`).

| Größe | $d$ | $P$ | $s$ (nom=max) | $m$ (max) | Status | Quellen |
| :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| **M2.5** | 2,5 | 0,45 | 5,0 | 2,0 | bestätigt | `[Q10]`, `[Q11]`, `[Q12]` |
| **M3** | 3,0 | 0,50 | 5,5 | 2,4 | bestätigt | `[Q10]`, `[Q11]`, `[Q12]` |
| **M4** | 4,0 | 0,70 | 7,0 | 3,2 | bestätigt | `[Q10]`, `[Q11]`, `[Q12]` |
| **M5** | 5,0 | 0,80 | 8,0 | 4,7 | bestätigt | `[Q10]`, `[Q11]`, `[Q12]` |
| **M6** | 6,0 | 1,00 | 10,0 | 5,2 | bestätigt | `[Q10]`, `[Q11]`, `[Q12]` |
| **M8** | 8,0 | 1,25 | 13,0 | 6,8 | bestätigt | `[Q10]`, `[Q11]`, `[Q12]` |
| **M10** | 10,0 | 1,50 | 16,0 | 8,4 | bestätigt | `[Q10]`, `[Q11]`, `[Q12]` |
| **M12** | 12,0 | 1,75 | 18,0 | 10,8 | bestätigt | `[Q10]`, `[Q11]`, `[Q12]` |

Alle 32 Maßwerte sind bestätigt. *(Quellenhinweis: Bei Fasten.it steht für M6 fälschlich der ältere DIN-934-Wert $m_{\max}=5{,}0\text{ mm}$; Fuller Fasteners `[Q10]`, Aramfix `[Q11]` und Reyher `[Q12]` belegen übereinstimmend $m_{\max}=5{,}2\text{ mm}$ für ISO 4032 gegenüber $5\text{ mm}$ nach DIN 934.)*

#### 1.5 ISO 7089 – Flache Scheiben, normale Reihe (`ISO_7089`, M2.5–M12)

Alle Maße in mm. Geprüft gegen Westfield Fasteners (`[Q13]`), Fasten.it (`[Q14]`) und Reyher TI 2019 (`[Q12]`).

| Größe | $d$ | $d_1$ (nom=min) | $d_2$ (nom=max) | $h$ (nom) | Status | Quellen |
| :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| **M2.5** | 2,5 | 2,7 | 6,0 | 0,5 | bestätigt | `[Q13]`, `[Q14]`, `[Q12]` |
| **M3** | 3,0 | 3,2 | 7,0 | 0,5 | bestätigt | `[Q13]`, `[Q14]`, `[Q12]` |
| **M4** | 4,0 | 4,3 | 9,0 | 0,8 | bestätigt | `[Q13]`, `[Q14]`, `[Q12]` |
| **M5** | 5,0 | 5,3 | 10,0 | 1,0 | bestätigt | `[Q13]`, `[Q14]`, `[Q12]` |
| **M6** | 6,0 | 6,4 | 12,0 | 1,6 | bestätigt | `[Q13]`, `[Q14]`, `[Q12]` |
| **M8** | 8,0 | 8,4 | 16,0 | 1,6 | bestätigt | `[Q13]`, `[Q14]`, `[Q12]` |
| **M10** | 10,0 | 10,5 | 20,0 | 2,0 | bestätigt | `[Q13]`, `[Q14]`, `[Q12]` |
| **M12** | 12,0 | 13,0 | 24,0 | 2,5 | bestätigt | `[Q13]`, `[Q14]`, `[Q12]` |

Alle 32 Maßwerte sind bestätigt.

#### 1.6 Ruthex-Gewindeeinsätze RX-Serie (`RUTHEX_INSERTS`, M2.5–M5)

Alle Maße in mm. Geprüft gegen das ruthex-Produktdatenblatt RX-Serie (`[Q15]`) sowie für die Regelgewindesteigung $P$ gegen Tools in Motion (`[Q20]`).

| Größe | Code im Code | $d$ | $P$ | $D$ ($d_1$) | $L$ | `d_hole` ($d_3$) | `min_depth` ($L+1$) | Status | Quellen |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- |
| **M2.5** | `RX-M2.5x5.7` | 2,5 | 0,45 | 4,6 | 5,7 | 4,0 | 6,7 | $d, P, D, L, d_{\text{hole}}$ bestätigt; `min_depth` **nicht belegt** | `[Q15]`, `[Q20]` |
| **M3** | `RX-M3x5.7` | 3,0 | 0,50 | 4,6 | 5,7 | 4,0 | 6,7 | $d, P, D, L, d_{\text{hole}}$ bestätigt; `min_depth` **nicht belegt** | `[Q15]`, `[Q20]` |
| **M4** | `RX-M4x8.1` | 4,0 | 0,70 | 6,3 | 8,1 | 5,6 | 9,1 | $d, P, D, L, d_{\text{hole}}$ bestätigt; `min_depth` **nicht belegt** | `[Q15]`, `[Q20]` |
| **M5** | `RX-M5x9.5` | 5,0 | 0,80 | 7,1 | 9,5 | 6,4 | 10,5 | $d, P, D, L, d_{\text{hole}}$ bestätigt; `min_depth` **nicht belegt** | `[Q15]`, `[Q20]` |

*Hinweis:* 20 von 24 numerischen Maßwerten (sowie alle 4 Produktbezeichnungen, im PDF mit Komma wie `RX-M2,5x5,7`) sind bestätigt. Die 4 Werte für `min_depth` (6,7 / 6,7 / 9,1 / 10,5 mm) sind im PDF-Datenblatt `[Q15]` nur als grafische Zeichnungsbemaßung (`L + 1 mm min.`) hinterlegt und werden von `pdftotext` / `check_sources.py` nicht als Text extrahiert; eine frei abrufbare Textquelle wurde nicht gefunden, daher Kennzeichnung als **nicht belegt**.

#### 1.7 Rillenkugellager DIN 625 / ISO 15 (`BEARINGS_6000`, 623–627, 608–609 und 6000–6005)

Alle Maße in mm. Geprüft gegen den Timken-Herstellerkatalog (`[Q16]`, alle 13 Größen inkl. $r_{s,\min}$) sowie sekundär für 6000–6005 gegen Normion (`[Q17]`).

| Typ | $d$ (Bohrung) | $D$ (Außen-Ø) | $B$ (Breite) | $r$ ($r_{1,2\min}$ / $R_{s\min}$) | Status | Quellen |
| :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| **623** | 3,0 | 10,0 | 4,0 | 0,15 | bestätigt | `[Q16]` |
| **624** | 4,0 | 13,0 | 5,0 | 0,20 | bestätigt | `[Q16]` |
| **625** | 5,0 | 16,0 | 5,0 | 0,30 | bestätigt | `[Q16]` |
| **626** | 6,0 | 19,0 | 6,0 | 0,30 | bestätigt | `[Q16]` |
| **627** | 7,0 | 22,0 | 7,0 | 0,30 | bestätigt | `[Q16]` |
| **608** | 8,0 | 22,0 | 7,0 | 0,30 | bestätigt | `[Q16]` |
| **609** | 9,0 | 24,0 | 7,0 | 0,30 | bestätigt | `[Q16]` |
| **6000** | 10,0 | 26,0 | 8,0 | 0,30 | bestätigt | `[Q16]`, `[Q17]` |
| **6001** | 12,0 | 28,0 | 8,0 | 0,30 | bestätigt | `[Q16]`, `[Q17]` |
| **6002** | 15,0 | 32,0 | 9,0 | 0,30 | bestätigt | `[Q16]`, `[Q17]` |
| **6003** | 17,0 | 35,0 | 10,0 | 0,30 | bestätigt | `[Q16]`, `[Q17]` |
| **6004** | 20,0 | 42,0 | 12,0 | 0,60 | bestätigt | `[Q16]`, `[Q17]` |
| **6005** | 25,0 | 47,0 | 12,0 | 0,60 | bestätigt | `[Q16]`, `[Q17]` |

Alle 52 Maßwerte sind bestätigt. *(Quellenhinweis: Die im Code-Kommentar von `standard_parts.py` verlinkten 13 SKF-Produktseiten liefern ohne JavaScript leeren Text – 0 Zeichen – und sind für `check_sources.py` nicht auswertbar. Der offizielle Timken-Katalog `[Q16]` deckt alle 13 Lager inklusive $R_{s,\min}$ maschinenprüfbar ab.)*

---

### 2. `mechvane/hole_tables.py`

#### 2.1 ISO 273 (DIN EN 20273) – Durchgangsbohrungen (`ISO_273`, M2.5–M12)

Alle Maße in mm. Geprüft gegen CAD-Markt (`[Q18]`) und Anzugsmoment.de (`[Q19]`).

| Größe | `fine` (fein, H12) | `medium` (mittel, H13) | `coarse` (grob, H14) | Status | Quellen |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **M2.5** | 2,7 | 2,9 | 3,1 | bestätigt | `[Q18]`, `[Q19]` |
| **M3** | 3,2 | 3,4 | 3,6 | bestätigt | `[Q18]`, `[Q19]` |
| **M4** | 4,3 | 4,5 | 4,8 | bestätigt | `[Q18]`, `[Q19]` |
| **M5** | 5,3 | 5,5 | 5,8 | bestätigt | `[Q18]`, `[Q19]` |
| **M6** | 6,4 | 6,6 | 7,0 | bestätigt | `[Q18]`, `[Q19]` |
| **M8** | 8,4 | 9,0 | 10,0 | bestätigt | `[Q18]`, `[Q19]` |
| **M10** | 10,5 | 11,0 | 12,0 | bestätigt | `[Q18]`, `[Q19]` |
| **M12** | 13,0 | 13,5 | 14,5 | bestätigt | `[Q18]`, `[Q19]` |

Alle 24 Maßwerte sind bestätigt.

#### 2.2 DIN 336 / ISO 2306 – Kernlochbohrungen für Regelgewinde (`DIN_336`, M2.5–M12)

Alle Maße in mm. Geprüft gegen Tools in Motion (`[Q20]`) und G. Steimer (`[Q21]`, M3–M12).

| Größe | `pitch` ($P$) | `drill` (Bohrer-Ø) | Status | Quellen |
| :--- | :---: | :---: | :--- | :--- |
| **M2.5** | 0,45 | 2,05 | bestätigt | `[Q20]` |
| **M3** | 0,50 | 2,50 | bestätigt | `[Q20]`, `[Q21]` |
| **M4** | 0,70 | 3,30 | bestätigt | `[Q20]`, `[Q21]` |
| **M5** | 0,80 | 4,20 | bestätigt | `[Q20]`, `[Q21]` |
| **M6** | 1,00 | 5,00 | bestätigt | `[Q20]`, `[Q21]` |
| **M8** | 1,25 | 6,80 | bestätigt | `[Q20]`, `[Q21]` |
| **M10** | 1,50 | 8,50 | bestätigt | `[Q20]`, `[Q21]` |
| **M12** | 1,75 | 10,20 | bestätigt | `[Q20]`, `[Q21]` |

Alle 16 Maßwerte sind bestätigt.

#### 2.3 DIN 974-1 – Zylindersenkungen für ISO 4762 (`DIN_974_1`, M2.5–M12)

Alle Maße in mm. Geprüft gegen Ifanger (`[Q22]`, Ø ohne Scheibe M2.5–M12), Bühler Werksnorm LHH-N 300.009 (`[Q23]`, Ø und Tiefe ohne Scheibe M4–M12) und Neue Physik (`[Q24]`, Ø und Tiefe ohne Scheibe M3–M12).

| Größe | ohne Scheibe: Ø ($d_1$) | ohne Scheibe: Tiefe ($t$) | mit Scheibe (Reihe 5): Ø ($d_1$) | mit Scheibe: Tiefe ($t$) | Status | Quellen |
| :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| **M2.5** | 5,5 | 2,9 | 7,0 | 3,4 | Ø o. Sch. bestätigt; Tiefe o. Sch. & beide Werte m. Sch. **nicht belegt** | `[Q22]` |
| **M3** | 6,5 | 3,4 | 9,0 | 3,9 | ohne Scheibe bestätigt; mit Scheibe (Ø, Tiefe) **nicht belegt** | `[Q22]`, `[Q24]` |
| **M4** | 8,0 | 4,4 | 10,0 | 5,2 | ohne Scheibe bestätigt; mit Scheibe (Ø, Tiefe) **nicht belegt** | `[Q22]`, `[Q23]`, `[Q24]` |
| **M5** | 10,0 | 5,4 | 13,0 | 6,4 | ohne Scheibe bestätigt; mit Scheibe (Ø, Tiefe) **nicht belegt** | `[Q22]`, `[Q23]`, `[Q24]` |
| **M6** | 11,0 | 6,4 | 15,0 | 8,0 | ohne Scheibe bestätigt; mit Scheibe (Ø, Tiefe) **nicht belegt** | `[Q22]`, `[Q23]`, `[Q24]` |
| **M8** | 15,0 | 8,6 | 18,0 | 10,2 | ohne Scheibe bestätigt; mit Scheibe (Ø, Tiefe) **nicht belegt** | `[Q22]`, `[Q23]`, `[Q24]` |
| **M10** | 18,0 | 10,6 | 24,0 | 12,6 | ohne Scheibe bestätigt; mit Scheibe (Ø, Tiefe) **nicht belegt** | `[Q22]`, `[Q23]`, `[Q24]` |
| **M12** | 20,0 | 12,6 | 26,0 | 15,1 | ohne Scheibe bestätigt; mit Scheibe (Ø, Tiefe) **nicht belegt** | `[Q22]`, `[Q23]`, `[Q24]` |

*Befund:*
- **Ohne Scheibe:** 15 von 16 Werten bestätigt; nur die Senktiefe für **M2.5 (2,9 mm)** ist in keiner frei zugänglichen Quelle direkt tabelliert (**nicht belegt**, rechnerisch $2{,}5 + 0{,}4\text{ mm}$).
- **Mit Scheibe ISO 7089 (Reihe 5):** Alle 16 Werte (8 Senkdurchmesser + 8 Senktiefen) sind **nicht belegt**. Für die Durchmesser der Reihe 5 verweist der Code-Kommentar auf das kostenpflichtige Beuth-Tabellenbuch (DIN 974-1:2008-02); eine frei zugängliche Hersteller- oder Händlerquelle wurde nicht gefunden, und kostenpflichtige Normtexte werden gemäß Vorgabe nicht zitiert. Für die Tiefen legt DIN 974-1 keine starren Tabellenwerte fest; zudem verwendet der Code die *Nenn*dicke $h_{\text{nom}}$ der Scheibe ISO 7089, während die Bühler-Werksnorm `[Q23]` (dort für DIN 433 / Reihe 4) mit der *Höchst*dicke $h_{\max}$ rechnet (z. B. bei M6 $+0{,}2\text{ mm}$ mehr Spiel für die Scheibentoleranz).

#### 2.4 DIN 74 Form F – Kegelsenkungen für ISO 10642 (`DIN_74_F`, M3–M12)

Alle Maße in mm bzw. Grad. Geprüft gegen Neue Physik (`[Q24]`, Durchmesser und Tiefe) sowie für den 90°-Winkel gegen Fasten.it ISO 10642 (`[Q4]`) und Reyher TI 2019 (`[Q12]`).

| Größe | `diameter` ($d_2$) | `angle` ($\alpha$) | `depth` ($t$) | Status | Quellen |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **M3** | 6,9 | 90,0° | 1,8 | bestätigt | `[Q24]`, `[Q4]` |
| **M4** | 9,2 | 90,0° | 2,3 | bestätigt | `[Q24]`, `[Q4]` |
| **M5** | 11,5 | 90,0° | 3,0 | bestätigt | `[Q24]`, `[Q4]` |
| **M6** | 13,7 | 90,0° | 3,6 | bestätigt | `[Q24]`, `[Q4]` |
| **M8** | 18,3 | 90,0° | 4,6 | bestätigt | `[Q24]`, `[Q4]` |
| **M10** | 22,7 | 90,0° | 5,9 | bestätigt | `[Q24]`, `[Q4]` |
| **M12** | 27,2 | 90,0° | 6,9 | bestätigt | `[Q24]`, `[Q4]` |

Alle 21 Maßwerte sind bestätigt. *(Quellenhinweis: Der im Code-Kommentar von `hole_tables.py` zusätzlich genannte Link zu `schraube-mutter.de` enthält **nicht** die DIN-74-Form-F-Werte, sondern davon abweichende, aus dem Kopfdurchmesser abgeleitete Werte wie M3: 6,72 × 1,90 mm oder M12: 26,80 × 7,45 mm.)*

#### 2.5 Mindesteinschraubtiefen nach Werkstoff (`MATERIAL_ENGAGEMENT_DEPTHS`, Festigkeitsklasse 8.8)

Faktor $\times d$ für Regelgewinde und Festigkeitsklasse 8.8. Geprüft gegen Bossard Technische Information 01/2025 (`[Q25]`) und Schweizer-FN (`[Q26]`).

| Werkstoffgruppe | Faktor im Code | `verified` im Code | Befund gegenüber freien Quellen | Status | Quellen |
| :--- | :---: | :---: | :--- | :--- | :--- |
| **`steel`** | 1,0 | `True` | Bossard: S235 ($R_m > 360\text{ N/mm}^2$), 8.8 Regelgewinde: `1,0 · d` | bestätigt | `[Q25]`, `[Q26]` |
| **`cast_iron`** | 1,0 | `True` | Bossard: GJL 250 ($R_m > 220\text{ N/mm}^2$), 8.8 Regelgewinde: `1,0 · d` | bestätigt | `[Q25]`, `[Q26]` |
| **`alu`** | 2,0 | `True` | Bossard: AlMg3 F18 ($R_m > 180\text{ N/mm}^2$), 8.8 Regelgewinde: `2 · d` | bestätigt | `[Q25]` |
| **`alu_wrought`** | 1,4 | `True` | Bossard: AlMgSi1 F32 / AlMg4,5Mn F28 ($R_m > 330\text{ N/mm}^2$), 8.8: `1,4 · d` | bestätigt | `[Q25]` |
| **`alu_cast`** | 2,0 | `False` | Schweizer-FN listet für 8.8 keinen Wert (`-`; nur 1,6·d bei 3.6–4.6 und 2,2·d bei 4.8–6.8) | **nicht belegt** | `[Q26]` |
| **`brass`** | 1,2 | `False` | Schweizer-FN listet für Kupferlegierungen bei 8.8 keinen Wert (`-`; bei 3.6–6.8: 1,3·d) | **nicht belegt** | `[Q26]` |
| **`plastic`** | 2,5 | `False` | Schweizer-FN listet `2,5 * d` nur für Festigkeitsklasse 3.6–4.6, nicht für 8.8 (`-`) | **nicht belegt** | `[Q26]` |

4 von 7 Werten bestätigt; 3 Werte (bereits im Code als `verified: False` geführt) sind für Festigkeitsklasse 8.8 **nicht belegt**.

#### 2.6 Gewindeauslauf im Sackloch (`thread_runout`, DIN 76-1) und Bohrspitzenwinkel (`drill_point_depth`)

Geprüft gegen Verlag Handwerk und Technik Korrekturseite K54 zu DIN 76-1:2016-08 (`[Q27]`) sowie Kraftwerk Werkzeugspezifikation DIN 338 Typ N (`[Q28]`).

| Größe / Parameter | Wert im Code | Normwert der Quelle | Status | Quellen |
| :--- | :---: | :---: | :--- | :--- |
| **`thread_runout` M2.5** (`4 * P`) | 1,8 mm | M2.5 nicht in Tabelle K54 aufgeführt | **nicht belegt** | `[Q27]` |
| **`thread_runout` M3** (`4 * P`) | 2,0 mm | DIN 76-1 Innengewinde `e Regelfall`: **2,8 mm** (`e Kurz`: 1,8 mm) | **abweichend** | `[Q27]` |
| **`thread_runout` M4** (`4 * P`) | 2,8 mm | DIN 76-1 Innengewinde `e Regelfall`: **3,8 mm** (`e Kurz`: 2,4 mm) | **abweichend** | `[Q27]` |
| **`thread_runout` M5** (`4 * P`) | 3,2 mm | DIN 76-1 Innengewinde `e Regelfall`: **4,2 mm** (`e Kurz`: 2,7 mm) | **abweichend** | `[Q27]` |
| **`thread_runout` M6** (`4 * P`) | 4,0 mm | DIN 76-1 Innengewinde `e Regelfall`: **5,1 mm** (`e Kurz`: 3,2 mm) | **abweichend** | `[Q27]` |
| **`thread_runout` M8** (`4 * P`) | 5,0 mm | DIN 76-1 Innengewinde `e Regelfall`: **6,2 mm** (`e Kurz`: 3,9 mm) | **abweichend** | `[Q27]` |
| **`thread_runout` M10** (`4 * P`) | 6,0 mm | DIN 76-1 Innengewinde `e Regelfall`: **7,3 mm** (`e Kurz`: 4,6 mm) | **abweichend** | `[Q27]` |
| **`thread_runout` M12** (`4 * P`) | 7,0 mm | DIN 76-1 Innengewinde `e Regelfall`: **8,3 mm** (`e Kurz`: 5,2 mm) | **abweichend** | `[Q27]` |
| **`drill_point_depth` Spitzenwinkel** | 118,0° | DIN 338 Typ N Standard-Spiralbohrer: **118°** | bestätigt | `[Q28]` |

*Befund:* Der Docstring von `thread_runout()` nennt „Gewindeauslauf a nach DIN 76-1 Form A, approx 4 * P“. Laut DIN 76-1:2016-08 (`[Q27]`) bezeichnet jedoch **Form A** den *Außengewinde-Gewindefreistich* ($g_{\max} \approx 3{,}5 \cdot P$) und **$a_{\max}$** den *Außengewinde-Abstand* ($3 \cdot P$). Für **Innengewinde-Grundlöcher** (Sacklöcher) gilt das Maß **$e$** (`e Regelfall` liegt zwischen 4,7·P und 5,6·P; der Codewert `4 * P` liegt durchgehend unter `e Regelfall` und über `e Kurz`).

---

## Abweichungen

Die folgenden 11 Abweichungen wurden zwischen dem Code und den aktuellen frei zugänglichen Normtabellen festgestellt. Es wurden keine Änderungen am Code vorgenommen.

### Abweichungen bei ISO 10642 (`mechvane/standard_parts.py`)

Die 4 Abweichungen betreffen die Mindest-Eindringtiefe $t_{\min}$ der Innensechskant-Senkschraube. Die Werte im Code entsprechen der Vorgängerausgabe DIN EN ISO 10642:2013-04 (und 2004-06), weichen jedoch von der aktuellen Ausgabe DIN EN ISO 10642:2020-02 ab:

| Norm | Größe | Maß | Wert im Code | Wert der Quelle | Quelle mit URL | Wörtliches Zitat |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| ISO 10642 | M4 | `t` ($t_{\min}$) | 1,5 mm | 1,4 mm | [Fasten.it DIN EN ISO 10642](https://www.fasten.it/en/norms/norm/din_en_iso_10642) | „Publication date: 02/2020 supercedes 04/2013“ / „M 4 0.7 20 8.96 7.53 2.48 90° 1.4 2.5 2.873“ |
| ISO 10642 | M5 | `t` ($t_{\min}$) | 1,9 mm | 1,75 mm | [Fasten.it DIN EN ISO 10642](https://www.fasten.it/en/norms/norm/din_en_iso_10642) | „M 5 0.8 22 11.20 9.43 3.1 90° 1.75 3 3.443“ |
| ISO 10642 | M8 | `t` ($t_{\min}$) | 3 mm | 2,9 mm | [Fasten.it DIN EN ISO 10642](https://www.fasten.it/en/norms/norm/din_en_iso_10642) | „M 8 1.25 28 17.92 15.24 4.96 90° 2.9 5 5.723“ |
| ISO 10642 | M10 | `t` ($t_{\min}$) | 3,6 mm | 3,5 mm | [Fasten.it DIN EN ISO 10642](https://www.fasten.it/en/norms/norm/din_en_iso_10642) | „M 10 1.5 32 22.4 19.22 6.2 90° 3.5 6 6.863“ |

### Abweichungen bei DIN 76-1 Gewindeauslauf im Sackloch (`mechvane/hole_tables.py`)

Die 7 Abweichungen betreffen die Funktion `thread_runout(size)` (`4 * P`) gegenüber dem normierten Innengewinde-Gewindeauslauf `e Regelfall` nach DIN 76-1:2016-08 (M2.5 ist auf dem Tabellenblatt nicht enthalten und als nicht belegt geführt):

| Norm | Größe | Maß | Wert im Code | Wert der Quelle | Quelle mit URL | Wörtliches Zitat |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| DIN 76-1 | M3 | `thread_runout` ($e$) | 2 mm | 2,8 mm | [Handwerk und Technik K54 (PDF)](https://www.handwerk-technik.de/_files_media/zusatzmaterialien/3291_Korrekturseite_K54.pdf) | „e Regelfall 2,3 2,8 3,8 4,2 5,1 6,2 7,3 8,3 9,3 11,2 13,1 15,2 16,8“ |
| DIN 76-1 | M4 | `thread_runout` ($e$) | 2,8 mm | 3,8 mm | [Handwerk und Technik K54 (PDF)](https://www.handwerk-technik.de/_files_media/zusatzmaterialien/3291_Korrekturseite_K54.pdf) | „e Regelfall 2,3 2,8 3,8 4,2 5,1 6,2 7,3 8,3 9,3 11,2 13,1 15,2 16,8“ |
| DIN 76-1 | M5 | `thread_runout` ($e$) | 3,2 mm | 4,2 mm | [Handwerk und Technik K54 (PDF)](https://www.handwerk-technik.de/_files_media/zusatzmaterialien/3291_Korrekturseite_K54.pdf) | „e Regelfall 2,3 2,8 3,8 4,2 5,1 6,2 7,3 8,3 9,3 11,2 13,1 15,2 16,8“ |
| DIN 76-1 | M6 | `thread_runout` ($e$) | 4 mm | 5,1 mm | [Handwerk und Technik K54 (PDF)](https://www.handwerk-technik.de/_files_media/zusatzmaterialien/3291_Korrekturseite_K54.pdf) | „e Regelfall 2,3 2,8 3,8 4,2 5,1 6,2 7,3 8,3 9,3 11,2 13,1 15,2 16,8“ |
| DIN 76-1 | M8 | `thread_runout` ($e$) | 5 mm | 6,2 mm | [Handwerk und Technik K54 (PDF)](https://www.handwerk-technik.de/_files_media/zusatzmaterialien/3291_Korrekturseite_K54.pdf) | „e Regelfall 2,3 2,8 3,8 4,2 5,1 6,2 7,3 8,3 9,3 11,2 13,1 15,2 16,8“ |
| DIN 76-1 | M10 | `thread_runout` ($e$) | 6 mm | 7,3 mm | [Handwerk und Technik K54 (PDF)](https://www.handwerk-technik.de/_files_media/zusatzmaterialien/3291_Korrekturseite_K54.pdf) | „e Regelfall 2,3 2,8 3,8 4,2 5,1 6,2 7,3 8,3 9,3 11,2 13,1 15,2 16,8“ |
| DIN 76-1 | M12 | `thread_runout` ($e$) | 7 mm | 8,3 mm | [Handwerk und Technik K54 (PDF)](https://www.handwerk-technik.de/_files_media/zusatzmaterialien/3291_Korrekturseite_K54.pdf) | „e Regelfall 2,3 2,8 3,8 4,2 5,1 6,2 7,3 8,3 9,3 11,2 13,1 15,2 16,8“ |

---

## Nicht belegte Werte

Die folgenden 25 Einzelwerte ließen sich in keiner frei zugänglichen, durch `tools/check_sources.py` prüfbaren Quelle direkt nachweisen und werden daher ausdrücklich als **nicht belegt** gekennzeichnet:

| Datei | Tabelle / Funktion | Größe / Schlüssel | Maß | Wert im Code | Grund |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `standard_parts.py` | `RUTHEX_INSERTS` | M2.5, M3, M4, M5 (4 Werte) | `min_depth` | 6,7 / 6,7 / 9,1 / 10,5 mm | Zeichnungsmaß `L + 1 mm min.` liegt im Ruthex-PDF nur grafisch vor (kein auslesbarer Text). |
| `hole_tables.py` | `DIN_974_1` (`without_washer`) | M2.5 (1 Wert) | `depth` | 2,9 mm | Ifanger nennt nur Ø 5,5 mm; Neue Physik startet ab M3, Bühler ab M4 (rechnerisch $2{,}5 + 0{,}4$). |
| `hole_tables.py` | `DIN_974_1` (`with_washer`) | M2.5–M12 (8 Werte) | `diameter` (Reihe 5) | 7 / 9 / 10 / 13 / 15 / 18 / 24 / 26 mm | Code nennt kostenpflichtiges Beuth-Tabellenbuch; keine freie Hersteller-/Händlerquelle gefunden. |
| `hole_tables.py` | `DIN_974_1` (`with_washer`) | M2.5–M12 (8 Werte) | `depth` | 3,4 / 3,9 / 5,2 / 6,4 / 8,0 / 10,2 / 12,6 / 15,1 mm | Nicht starr genormt (hergeleitet als $k_{\max} + h_{\text{nom}} + Z$; Bühler nutzt für DIN 433 stattdessen $h_{\max}$). |
| `hole_tables.py` | `MATERIAL_ENGAGEMENT_DEPTHS` | `alu_cast`, `brass`, `plastic` (3 Werte) | `factor` (für 8.8) | 2,0 / 1,2 / 2,5 | Im Code als `verified: False` markiert; Bossard und Schweizer-FN geben keinen 8.8-Wert an. |
| `hole_tables.py` | `thread_runout` (DIN 76-1) | M2.5 (1 Wert) | `4 * P` | 1,8 mm | Größe M2.5 ist auf dem Tabellenblatt K54 (`[Q27]`) nicht aufgeführt. |

---

## Detaillierte Quellenbelege

Jeder Unterabschnitt belegt genau eine frei zugängliche Quelle mit URL, wörtlichen Zitaten und den daraus bestätigten Zahlenwerten, damit `tools/check_sources.py` jede Quelle eindeutig und isoliert prüfen kann.

### [Q1] ISO 4762 – Fasten.it Normdatenblatt (DIN EN ISO 4762:2004-06)

**Quelle:** [https://www.fasten.it/en/norms/norm/din_en_iso_4762](https://www.fasten.it/en/norms/norm/din_en_iso_4762)

> „DIN EN ISO 4762 Standard Dimensions for Hexagon socket head cap screws“
> „M 2.5 0.45 4.5 4.68 4.32 2.5 2.66 2 1.1 0.85 17“
> „M 3 0.5 5.5 5.68 5.32 3 2.86 2.5 1.3 1.15 18“
> „M 4 0.7 7 7.22 6.78 4 3.82 3 2 1.4 20“
> „M 5 0.8 8.5 8.72 8.28 5 4.82 4 2.5 1.9 22“
> „M 6 1 10 10.22 9.78 6 5.7 5 3 2.3 24“
> „M 8 1.25 13 13.27 12.73 8 7.64 6 4 3.3 28“
> „M 10 1.5 16 16.27 15.73 10 9.64 8 5 4 32“
> „M 12 1.75 18 18.27 17.73 12 11.57 10 6 4.8 36“
> „Din 4762 2004 - Approximate mass, in kg x1000 pcs“

Bestätigte Werte (M2.5–M12, $d / P / d_{k,\max\text{ plain}} / k_{\max} / s_{\text{nom}} / t_{\min} / b$):
- M2.5: 2.5, 0.45, 4.5, 2.5, 2, 1.1, 17; Längen 4, 5, 6, 8, 10, 12, 16, 20, 25
- M3: 3, 0.5, 5.5, 3, 2.5, 1.3, 18; Längen 5, 6, 8, 10, 12, 16, 20, 25, 30
- M4: 4, 0.7, 7, 4, 3, 2, 20; Längen 6, 8, 10, 12, 16, 20, 25, 30, 35, 40
- M5: 5, 0.8, 8.5, 5, 4, 2.5, 22; Längen 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50
- M6: 6, 1, 10, 6, 5, 3, 24; Längen 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60
- M8: 8, 1.25, 13, 8, 6, 4, 28; Längen 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80
- M10: 10, 1.5, 16, 10, 8, 5, 32; Längen 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100
- M12: 12, 1.75, 18, 12, 10, 6, 36; Längen 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100, 110, 120

### [Q2] ISO 4762 – Westfield Fasteners Product Specification (PDF)

**Quelle:** [https://www.westfieldfasteners.co.uk/Standards/ScrewBolt-SHCap-M.pdf](https://www.westfieldfasteners.co.uk/Standards/ScrewBolt-SHCap-M.pdf)

> „Table 1: Dimensional Tolerances according to DIN 912 / ISO 4762“
> „p 0.35 0.4 0.45 0.5 0.7 0.8 1 1.25 1.5 1.75“
> „b ref. 15 16 17 18 20 22 24 28 32 36“
> „nom 3.00 3.80 4.50 5.50 7.00 8.50 10.00 13.00 16.00 18.00“
> „max 1.60 2.00 2.50 3.00 4.00 5.00 6.00 8.00 10.00 12.00“
> „nom 1.5 1.5 2 2.5 3 4 5 6 8 10“
> „t min 0.7 1 1.1 1.3 2 2.5 3 4 5 6“

Bestätigt alle Maßzeilen M2.5 bis M12 für $P$, $b_{\text{ref}}$, $d_k$ (glatt/nom), $k_{\max}$, $s_{\text{nom}}$ und $t_{\min}$.

### [Q3] ISO 4762 – CVT Civata Datenblatt (PDF)

**Quelle:** [https://www.cvtcivata.com/Assets/Documents/DIN-EN-ISO-4762.pdf](https://www.cvtcivata.com/Assets/Documents/DIN-EN-ISO-4762.pdf)

> „DIN EN ISO 4762“
> „Hexagon Socket Head Cap Screws“
> „Zylinderschrauben mit Innensechskant“
> „l 2,5-16 3-16 4-25 5-30 6-40 8-50 10-60 12-80 16-100 20-120“

Bestätigt die Längenbereiche von M2,5 (4–25) über M3 (5–30), M4 (6–40), M5 (8–50), M6 (10–60), M8 (12–80), M10 (16–100) bis M12 (20–120) sowie $P$, $k$, $d_k$, $s$ und $b$.

### [Q4] ISO 10642 – Fasten.it Normdatenblatt (Ausgaben 2020-02 und 2013-04)

**Quelle:** [https://www.fasten.it/en/norms/norm/din_en_iso_10642](https://www.fasten.it/en/norms/norm/din_en_iso_10642)

> „DIN EN ISO 10642 Standard Dimensions for Hexagon socket countersunk head screws“
> „Publication date: 02/2020 supercedes 04/2013“
> „M 3 0.5 18 6.72 5.54 1.86 90° 1.1 2 2.303“
> „M 4 0.7 20 8.96 7.53 2.48 90° 1.4 2.5 2.873“
> „M 5 0.8 22 11.20 9.43 3.1 90° 1.75 3 3.443“
> „M 6 1 24 13.44 11.34 3.72 90° 2.2 4 4.583“
> „M 8 1.25 28 17.92 15.24 4.96 90° 2.9 5 5.723“
> „M 10 1.5 32 22.4 19.22 6.2 90° 3.5 6 6.863“
> „M 12 1.75 36 26.88 23.12 7.44 90° 4.3 8 9.149“
> „Publication date: 04/2013 supercedes 06/2004“

Belegt alle Werte für $P$, $b$, $d_k$, $k_{\max}$, $s_{\text{nom}}$ und den Kopfwinkel 90° sowie den Unterschied bei $t_{\min}$ zwischen Ausgabe 2013 (1.5 / 1.9 / 3 / 3.6) und Ausgabe 2020 (1.4 / 1.75 / 2.9 / 3.5) für M4, M5, M8 und M10.

### [Q5] ISO 10642 – Westfield Fasteners Product Specification (PDF)

**Quelle:** [https://www.westfieldfasteners.co.uk/Standards/ScrewBolt-SHCsk-M.pdf](https://www.westfieldfasteners.co.uk/Standards/ScrewBolt-SHCsk-M.pdf)

> „Table 1: Dimensions & Tolerances according to ISO 10642“
> „p 0.4 0.45 0.5 0.7 0.8 1 1.25 1.5 1.75“
> „b ref - - 18 20 22 24 28 32 36“
> „theor max 4.70 5.88 6.72 8.96 11.20 13.44 17.92 22.40 26.88“
> „k max 1.350 1.690 1.86 2.48 3.1 3.72 4.96 6.2 7.44“
> „nom 1.3 1.5 2 2.5 3 4 5 6 8“
> „t min 0.75 1.00 1.1 1.5 1.9 2.2 3 3.6 4.3“

Bestätigt die Maßzeilen M3–M12 (inkl. älterem Stand $t_{\min}$ = 1.1 / 1.5 / 1.9 / 2.2 / 3 / 3.6 / 4.3).

### [Q6] ISO 10642 – JC Fasteners Catalogue Datasheet B6A05 (PDF)

**Quelle:** [https://www.jcfasteners.com/wp-content/uploads/2019/02/ISO-10642-Allen-CSK-B6A05-SS-316.pdf](https://www.jcfasteners.com/wp-content/uploads/2019/02/ISO-10642-Allen-CSK-B6A05-SS-316.pdf)

> „ISO 10642 ALLEN CSK“
> „Catalogue Datasheet B6A05“
> „M3x0.5 M4x0.7 M5x0.8 M6x1.0“
> „M8x1.25 M10x1.5 M12x1.75“
> „6 B6A0502006 B6A0520506 B6A0503006 B6A0504006 B6A0505006“
> „120 B6A0508120 B6A0510120 B6A0512120 B6A0516120 B6A0520120 B6A0524120“

Bestätigt die kommerziellen Längen 6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100, 110 und 120 für M3 bis M12.

### [Q7] ISO 4017 – Westfield Fasteners Product Specification (PDF)

**Quelle:** [https://www.westfieldfasteners.co.uk/Standards/ScrewBolt-HexHd4017-M-THRfull.pdf](https://www.westfieldfasteners.co.uk/Standards/ScrewBolt-HexHd4017-M-THRfull.pdf)

> „ISO 4017 - Hex Head Set Screw (Fully Threaded Hex Bolt)“
> „Table 1: Dimensions & Tolerances according to ISO 4017 (Preferred Threads)“
> „p 0.35 0.4 0.45 0.5 0.7 0.8 1 1.25 1.5 1.75“
> „Product A 3.41 4.32 5.45 6.01 7.66 8.79 11.05 14.38 17.77 20.03“
> „nom 1.1 1.4 1.7 2 2.8 3.5 4 5.3 6.4 7.5“
> „nom=max 3.2 4 5 5.5 7 8 10 13 16 18“

Bestätigt alle Maßwerte M3–M10 für $P$, $s$, $k$ und $e_{\min}$ (Produktklasse A).

### [Q8] ISO 4017 – Fasten.it Normdatenblatt (DIN EN ISO 4017:2014-10)

**Quelle:** [https://www.fasten.it/en/norms/norm/din_en_iso_4017](https://www.fasten.it/en/norms/norm/din_en_iso_4017)

> „DIN EN ISO 4017 Standard Dimensions for Hexagon head screws fully threaded“
> „M 3 0.5 5.5 6.01 5.88 2 1.875 1.8“
> „M 4 0.7 7 7.66 7.5 2.8 2.675 2.6“
> „M 5 0.8 8 8.79 8.63 3.5 3.35 3.26“
> „M 6 1 10 11.05 10.89 4 3.85 3.76“
> „M 8 1.25 13 14.38 14.2 5.3 5.15 5.06“
> „M 10 1.5 16 17.77 17.59 6.4 6.22 6.11“

Bestätigt alle Maßwerte M3–M10 für $P$, $s$, $e_{\min,\text{A}}$ und $k_{\text{nom}}$.

### [Q9] ISO 4017 – Boltport Weight & Length Chart

**Quelle:** [https://boltport.com/weights/iso-4017/](https://boltport.com/weights/iso-4017/)

> „Weight Chart for ISO 4017 Hex Screws“
> „M3 M4 M5 M6 M7 M8 M10“

Bestätigt die Handelslängen 5, 6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90 und 100 für ISO 4017 (M3 bis M10).

### [Q10] ISO 4032 – Fuller Fasteners Technical Specifications

**Quelle:** [https://fullerfasteners.com/tech/iso-4032-specifications-hex-regular-nuts/](https://fullerfasteners.com/tech/iso-4032-specifications-hex-regular-nuts/)

> „ISO 4032 Specifications – Hex Regular Nuts“
> „Thread Size D M1.6 M2 M2.5 P Pitch 0.35 0.4 0.45“
> „m max 1.3 1.6 2“
> „s max=nominal size 3.2 4 5“
> „Thread Size D M3 M4 M5 P Pitch 0.5 0.7 0.8“
> „m max 2.4 3.2 4.7“
> „s max=nominal size 5.5 7 8“
> „Thread Size D M6 M8 M10 P Pitch 1 1.25 1.5“
> „m max 5.2 6.8 8.4“
> „s max=nominal size 10 13 16“
> „Thread Size D M12 M16 M20 P Pitch 1.75 2 2.5“
> „m max 10.8 14.8 18“
> „s max=nominal size 18 24 30“

Bestätigt alle 32 Maßwerte (M2.5–M12) inklusive M6 $m_{\max} = 5.2$, M10 $s = 16$ / $m = 8.4$ und M12 $s = 18$ / $m = 10.8$.

### [Q11] ISO 4032 – Aramfix Data Sheet (PDF)

**Quelle:** [https://www.aramfix.com/content/files/4032010ax/datasheet%20iso%204032.pdf](https://www.aramfix.com/content/files/4032010ax/datasheet%20iso%204032.pdf)

> „Thread d preferred M1,6 M2 M2,5 M3 M4 M5 M6 M8 M10 M12“
> „max. 1,30 1,60 2,00 2,40 3,20 4,70 5,20 6,80 8,40 10,80“
> „min. 1,05 1,35 1,75 2,15 2,90 4,40 4,90 6,44 8,04 10,37“

Sekundärbestätigung für $m_{\max}$ (M2,5 bis M12), insbesondere M6 = 5,20 mm.

### [Q12] Reyher Technische Informationen (TI 2019, PDF) – ISO 4762, ISO 10642, ISO 4017, ISO 4032, ISO 7089

**Quelle:** [https://www.reyher.de/fileadmin/user_upload/Downloadbereich/Reyher_2019-DE_Technische_Informationen_ks.pdf](https://www.reyher.de/fileadmin/user_upload/Downloadbereich/Reyher_2019-DE_Technische_Informationen_ks.pdf)

> „ISO 4032, 8673 Maße M 1* M 1,2* M 1,4* M 1,6 M 1,7** M2 M 2,3** M 2,5“
> „mISO/DIN 2 2,4 2,8 3,2 4,7/4 5,2/5 5,5 6,8/6,5“
> „sISO/DIN 5 5,5 6 7 8 10 11 13“
> „mISO/DIN 8,4/8 10,8/10 12,8/11 14,8/13 15,8/15 18/16 19,4/18 21,5/19“
> „sISO/DIN 16/17 18/19 21/22 24 27 30 34/32 36“
> „ISO 10642 Maße M3 M4 M5 M6 M8 M 10“
> „dk 6,72 8,96 11,2 13,44 17,92 22,4“
> „kmax. 1,86 2,48 3,1 3,72 4,96 6,2“
> „ISO 4017, 8676 Maße M3 M4 M5 M6 M7 M8 M 10 M 12“

Bestätigt zusätzlich ISO 4032 (einschließlich der expliziten Gegenüberstellung `5,2/5` für M6), ISO 10642 (inkl. Winkel `90°`), ISO 4017 und ISO 7089 (`2,7 / 6 / 0,5` bis `13 / 24 / 2,5`).

### [Q13] ISO 7089 – Westfield Fasteners Product Specification (PDF)

**Quelle:** [https://www.westfieldfasteners.co.uk/Standards/Washer-ISO7089-M.pdf](https://www.westfieldfasteners.co.uk/Standards/Washer-ISO7089-M.pdf)

> „Table 1: Dimensions & Tolerances according to ISO 7089“
> „2.5 2.70 2.84 6.00 5.7 0.5 0.55 0.45“
> „3 3.20 3.38 7.00 6.64 0.5 0.55 0.45“
> „4 4.30 4.48 9.00 8.64 0.8 0.9 0.7“
> „5 5.30 5.48 10.00 9.64 1 1.1 0.9“
> „6 6.40 6.62 12.00 11.57 1.6 1.8 1.4“
> „8 8.40 8.62 16.00 15.57 1.6 1.8 1.4“
> „10 10.50 10.77 20.00 19.48 2 2.2 1.8“
> „12 13.00 13.27 24.00 23.48 2.5 2.7 2.3“

Bestätigt alle Maßwerte ($d$, $d_1$, $d_2$, $h$) für M2.5 bis M12.

### [Q14] ISO 7089 – Fasten.it Normdatenblatt (DIN EN ISO 7089:2000-11)

**Quelle:** [https://www.fasten.it/en/norms/norm/din_en_iso_7089](https://www.fasten.it/en/norms/norm/din_en_iso_7089)

> „Dimensions in mm : source DIN EN ISO 7089 Grade A“
> „M 2.5 2.7 6 0.5 0.088“
> „M 3 3.2 7 0.5 0.119“
> „M 4 4.3 9 0.8 0.308“
> „M 5 5.3 10 1 0.443“
> „M 6 6.4 12 1.6 1.02“
> „M 8 8.4 16 1.6 1.83“
> „M 10 10.5 20 2 3.57“
> „M 12 13 24 2.5 6.27“

Sekundärbestätigung für alle 32 Maßwerte von ISO 7089 (M2.5 bis M12).

### [Q15] Ruthex RX-Serie – Produktdatenblatt ruthex GmbH (PDF)

**Quelle:** [https://www.igo3d.com/mediafiles/Sonstiges/Ruthex/ruthex_Datenblatt_RX-Serie.pdf](https://www.igo3d.com/mediafiles/Sonstiges/Ruthex/ruthex_Datenblatt_RX-Serie.pdf)

> „M 2,5 RX-M2,5x5,7 4,6 3,9 5,7 1,6 4,0“
> „RX-M3x5,7 4,6 3,9 5,7 1,6 4,0“
> „RX-M4x8,1 6,3 5,5 8,1“
> „RX-M5x9,5 7,1 6,3 9,5“

Bestätigt die Produktcodes sowie $d$, $D$ ($d_1$), $L$ und $d_{\text{hole}}$ ($d_3$ = 4,0 / 4,0 / 5,6 / 6,4) für M2,5, M3, M4 und M5. Die Mindesttiefe `min_depth` ($L+1$) ist im PDF nur grafisch enthalten und nicht im extrahierten Text.

### [Q16] Rillenkugellager 623–627, 608–609, 6000–6005 – Timken Deep Groove Ball Bearings Catalog (PDF)

**Quelle:** [https://www.timken.com/wp-content/uploads/2017/10/Timken-Deep-Groove-Ball-Bearings-Catalog_10857.pdf](https://www.timken.com/wp-content/uploads/2017/10/Timken-Deep-Groove-Ball-Bearings-Catalog_10857.pdf)

> „TABLE 10. STANDARD 6000 SERIES“
> „623 • • 3 10 4 0.15 0.63 0.22 66000 78000 0.0016“
> „624 • • 4 13 5 0.20 1.30 0.49 51000 60000 0.0027“
> „625 • • 5 16 5 0.30 1.70 0.67 44000 52000 0.0040“
> „626 • • • 6 19 6 0.30 2.30 0.89 38000 45000 0.0070“
> „627 • • • 7 22 7 0.30 3.30 1.40 33000 39000 0.0120“
> „608 • • • 8 22 7 0.30 3.30 1.40 33000 39000 0.0110“
> „609 • • • 9 24 7 0.30 3.40 1.40 30000 36000 0.0130“
> „6000 • • • • • • 10 26 8 0.3 29.2 0.70 4.60 2.00 26000 38000 0.020“
> „6001 • • • • • 12 28 8 0.3 30.8 0.85 5.10 2.40 23000 33000 0.020“
> „6002 • • • • • 15 32 9 0.3 36.7 1.12 5.60 2.80 20000 30000 0.030“
> „6003 • • • • • 17 35 10 0.3 39.7 1.12 6.00 3.30 19000 28000 0.040“
> „6004 • • • • • • 20 42 12 0.6 46.3 1.12 9.40 5.00 17000 25000 0.070“
> „6005 • • • • • • 25 47 12 0.6 52.7 1.12 10.10 5.80 14000 21000 0.080“

Bestätigt alle 52 Maßwerte ($d$, $D$, $B$, $R_{s,\min}$) sämtlicher 13 Lager in `BEARINGS_6000`.

### [Q17] Rillenkugellager 6000–6005 – Normion Rillenkugellager-Tabelle

**Quelle:** [https://www.normion.de/rillenkugellager-tabelle/](https://www.normion.de/rillenkugellager-tabelle/)

> „6000 10 26 8 6001 12 28 8 6002 15 32 9 6003 17 35 10 6004 20 42 12 6005 25 47 12“

Sekundärbestätigung für $d$, $D$ und $B$ der Baureihe 6000 bis 6005.

### [Q18] ISO 273 (DIN EN 20273) – CAD-Markt Durchgangslöcher

**Quelle:** [https://cad-markt.de/index.php/cad-tutuorials/normen/364-20273-din-iso-20273-durchgangsloecher-fuer-schrauben-abmessungen](https://cad-markt.de/index.php/cad-tutuorials/normen/364-20273-din-iso-20273-durchgangsloecher-fuer-schrauben-abmessungen)

> „DIN ISO 20273 Durchgangslöcher für Schrauben, Abmessungen“
> „M 2,5 2,7 2,9 3,1 M 3 3,2 3,4 3,6 M 4 4,3 4,5 4,8 M 5 5,3 5,5 5,8 M 6 6,4 6,6 7 M 8 8,4 9 10 M 10 10,5 11 12 M 12 13 13,5 14,5“

Bestätigt alle 24 Maßwerte (fein, mittel, grob) für M2,5 bis M12.

### [Q19] Durchgangsbohrungen – Anzugsmoment.de Durchgangsloch-Tabelle

**Quelle:** [https://www.anzugsmoment.de/durchgangsloch/](https://www.anzugsmoment.de/durchgangsloch/)

> „Durchgangsloch Tabelle Gewindegröße Durchgangsloch fein (mm) mittel (mm) grob (mm)“
> „M2,5 2,7 2,9 3,1 M3 3,2 3,4 3,6“
> „M4 4,3 4,5 4,8 M5 5,3 5,5 5,8 M6 6,4 6,6 7“
> „M8 8,4 9 10 M10 10,5 11 12 M12 13 13,5 14,5“

Sekundärbestätigung aller Durchgangslochmaße (fein, mittel, grob) für M2,5 bis M12.

### [Q20] DIN 336 / DIN 13 – Tools in Motion Kernlochtabellen

**Quelle:** [https://tools-in-motion.de/infocenter/kernlochtabellen/](https://tools-in-motion.de/infocenter/kernlochtabellen/)

> „Nenngrößen, Steigungen und Kernlochmaße zum Gewindeschneiden für das metrische ISO-Regelgewinde nach DIN 13.“
> „M2,5 0,45 2,05 2,013 2,138“
> „M3 0,5 2,5 2,459 2,599“
> „M4 0,7 3,3 3,242 3,422“
> „M5 0,8 4,2 4,134 4,334“
> „M6 1 5 4,917 5,153“
> „M8 1,25 6,8 6,647 6,912“
> „M10 1,5 8,5 8,376 8,676“
> „M12 1,75 10,2 10,106 10,441“

Bestätigt alle 16 Maßwerte (Steigung $P$ und Kernlochbohrer-Ø) für M2,5 bis M12 sowie die Regelgewindesteigung $P$ der Ruthex-Einsätze (M2,5–M5).

### [Q21] DIN 336 / ISO 2306 – G. Steimer Gewindetabelle (PDF)

**Quelle:** [https://gsteimer.ch/media/pdf/b6/73/f3/Gewindetabelle.pdf](https://gsteimer.ch/media/pdf/b6/73/f3/Gewindetabelle.pdf)

> „GEWINDETABELLE ISO 2306 / DIN336“
> „Metrisch ISO M3 M4 M5 M6 Steigung 0.5 0.7 0.8 1.0 Kernloch Ø mm 2.5 3.3 4.2 5.0“
> „Metrisch ISO M8 M10 M12 M14 Steigung 1.25 1.5 1.75 2.0 Kernloch Ø mm 6.8 8.5 10.2 12.0“

Sekundärbestätigung der Steigungen und Kernlochbohrer-Durchmesser für M3 bis M12.

### [Q22] DIN 974-1 (ohne Scheibe, Ø) – Ifanger Normtabelle Flachsenkungen (PDF)

**Quelle:** [https://www.defruytier.be/uploads/product/files/ifanger-VFL.pdf](https://www.defruytier.be/uploads/product/files/ifanger-VFL.pdf)

> „Flachsenkungen nach DIN 974-1“
> „Gewinde M M2 M2,5 M3 M4 M5 M6 M8 M10 M12“
> „Senk-Ø S mm 4,4 5,5 6,5 8 10 11 15 18 20“

Bestätigt alle 8 Senkdurchmesser ohne Scheibe (Reihe 1) für M2,5 bis M12: 5,5 / 6,5 / 8 / 10 / 11 / 15 / 18 / 20 mm.

### [Q23] DIN 974-1 (ohne Scheibe, Ø und Tiefe M4–M12) – Bühler Werksnorm LHH-N 300.009 (PDF)

**Quelle:** [https://dam.buhlergroup.com/asset/b8a11dd24a59463f9d1dc4051b63b628](https://dam.buhlergroup.com/asset/b8a11dd24a59463f9d1dc4051b63b628)

> „Die Schrauben entsprechen DIN EN ISO 4762, die Senkungen DIN 974-1.“
> „Für Gewinde d M4 M5 M6 M8 M10 M12 M16 M20“
> „d2 für mit/ohne Scheibe H13 9/8 11/10 13/11 16/15 20/18 24/20 30/26 36/33“
> „t1 für mit/ohne Scheibe 4,95/4,4 6,5/5,4 8,2/6,4 10,4/8,6 12,4/10,6 14,8/12,6 19,3/16,6 24,1/20,8“
> „Senkdurchmesser ohne Unterlegteil : Reihe 1“

Bestätigt Senkdurchmesser (8 / 10 / 11 / 15 / 18 / 20) und Senktiefe ohne Scheibe (4,4 / 5,4 / 6,4 / 8,6 / 10,6 / 12,6) für M4 bis M12.

### [Q24] DIN 974-1 (M3–M12) & DIN 74 Form F (M3–M12) – Neue Physik Senkungen

**Quelle:** [https://www.neue-physik.de/353.9_Senkungen.php](https://www.neue-physik.de/353.9_Senkungen.php)

> „Senkungen für Zylinderkopfschrauben (DIN 974-1)“
> „M3 3,4 6,5 3,4 M4 4,5 8,0 4,4 M5 5,5 10,0 5,4 M6 6,6 11,0 6,4 M8 9,0 15,0 8,6 M10 11,0 18,0 10,6 M12 13,5 20,0 12,6“
> „Senkungen für Senkschrauben (DIN 74)“
> „M3 3,4 6,9 1,8 M4 4,5 9,2 2,3 M5 5,5 11,5 3,0 M6 6,6 13,7 3,6 M8 9,0 18,3 4,6 M10 11,0 22,7 5,9 M12 13,5 27,2 6,9“

Bestätigt DIN 974-1 ohne Scheibe (Ø und Tiefe, M3–M12) sowie alle 14 Durchmesser- und Tiefenwerte von `DIN_74_F` (M3–M12).

### [Q25] Mindesteinschraubtiefen (8.8 Regelgewinde) – Bossard Technische Information 01/2025 (PDF)

**Quelle:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/3wPlDC2XQOYT3XOdwCk6lz/78349182054251c341bf2565b01f69c9/052_Einschraubtiefe_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/3wPlDC2XQOYT3XOdwCk6lz/78349182054251c341bf2565b01f69c9/052_Einschraubtiefe_Fastening_DE_01_2025.pdf)

> „S235 (St37-2) > 360 (Ferrit / Perlit-Gefüge) 1,0 · d“
> „GJL 250 (GG-25) > 220 1,0 · d“
> „AlMg3 F18 > 180 2 · d“
> „AlMgSi1 F32 > 330 1,4 · d“
> „AlMg4,5Mn F28 > 330 1,4 · d“

Bestätigt die 4 als `verified: True` markierten Faktoren in `MATERIAL_ENGAGEMENT_DEPTHS`: `steel` (1,0), `cast_iron` (1,0), `alu` (2) und `alu_wrought` (1,4).

### [Q26] Mindesteinschraubtiefen (Abgleich `alu_cast`, `brass`, `plastic`) – Schweizer-FN

**Quelle:** [https://www.schweizer-fn.de/maschinenelemente/schraube/schraubenverbindung.php](https://www.schweizer-fn.de/maschinenelemente/schraube/schraubenverbindung.php)

> „Richtwerte für die Mindesteinschraubtiefe von Sacklochbohrungen bei verschiedenen Werkstoffpaarungen.“
> „Kupferlegierungen 1,3 * d 1,3 * d - -“
> „Aluminium-Gusslegierungen 1,6 * d 2,2 * d - -“
> „Kunststoffe 2,5 * d - - -“

Belegt, dass für Festigkeitsklasse 8.8 (dritte Zahlenspalte) bei Kupferlegierungen, Aluminium-Gusslegierungen und Kunststoffen kein Richtwert angegeben ist (daher im Bericht als nicht belegt geführt; `2,5 * d` bei Kunststoffen gilt nur für 3.6–4.6).

### [Q27] DIN 76-1:2016-08 Gewindeausläufe – Verlag Handwerk und Technik (K54, PDF)

**Quelle:** [https://www.handwerk-technik.de/_files_media/zusatzmaterialien/3291_Korrekturseite_K54.pdf](https://www.handwerk-technik.de/_files_media/zusatzmaterialien/3291_Korrekturseite_K54.pdf)

> „DIN 76-1 : 2016-08“
> „gmax Form A Regelfall 1,4 1,75 2,45 2,8 3,5 4,4 5,2 6,1 7“
> „amax Regelfall 1,2 1,5 2,1 2,4 3 3,75 4,5 5,25 6“
> „e Regelfall 2,3 2,8 3,8 4,2 5,1 6,2 7,3 8,3 9,3“
> „e Kurz 1,5 1,8 2,4 2,7 3,2 3,9 4,6 5,2 5,8“

Belegt für M3 bis M12 die normativen Innengewinde-Überhänge `e Regelfall` (2,8 / 3,8 / 4,2 / 5,1 / 6,2 / 7,3 / 8,3 mm) im Vergleich zur Codeformel `4 * P` sowie die normativen Bedeutungen von `Form A` und `amax`.

### [Q28] DIN 338 Typ N Spiralbohrer-Spitzenwinkel 118° – Kraftwerk Tools

**Quelle:** [https://www.kraftwerktools.ch/de-ch/handwerkzeuge/zerspanung/metallbohrer/spiralbohrer-hss-g-din-338-typ-n-1-1-mm-11011](https://www.kraftwerktools.ch/de-ch/handwerkzeuge/zerspanung/metallbohrer/spiralbohrer-hss-g-din-338-typ-n-1-1-mm-11011)

> „DIN 338 Typ N“
> „Spitzenwinkel: 118°“

Bestätigt den Standard-Spitzenwinkel 118° in `drill_point_depth()`.

---

## Zusammenfassung

| Bereich / Tabelle | Geprüfte Einzelwerte | Bestätigt | Abweichend | Nicht belegt |
| :--- | :---: | :---: | :---: | :---: |
| `ISO_4762` (M2.5–M12, 7 Maße) | 56 | 56 | 0 | 0 |
| `ISO_10642` (M3–M12, 7 Maße) | 49 | 45 | 4 | 0 |
| `ISO_4017` (M3–M10, 5 Maße) | 30 | 30 | 0 | 0 |
| `ISO_4032` (M2.5–M12, 4 Maße) | 32 | 32 | 0 | 0 |
| `ISO_7089` (M2.5–M12, 4 Maße) | 32 | 32 | 0 | 0 |
| `RUTHEX_INSERTS` (M2.5–M5, 6 Maße) | 24 | 20 | 0 | 4 |
| `BEARINGS_6000` (623–627, 608–609, 6000–6005, 4 Maße) | 52 | 52 | 0 | 0 |
| **Zwischensumme `standard_parts.py`** *(+ 21 Vorzugslängenreihen / 252 Einzellängen, alle bestätigt)* | **275** | **267** | **4** | **4** |
| `ISO_273` (M2.5–M12, 3 Reihen) | 24 | 24 | 0 | 0 |
| `DIN_336` (M2.5–M12, 2 Maße) | 16 | 16 | 0 | 0 |
| `DIN_974_1` (M2.5–M12, ohne & mit Scheibe, 4 Maße) | 32 | 15 | 0 | 17 |
| `DIN_74_F` (M3–M12, 3 Maße) | 21 | 21 | 0 | 0 |
| `MATERIAL_ENGAGEMENT_DEPTHS` (7 Werkstoffgruppen) | 7 | 4 | 0 | 3 |
| `thread_runout` (DIN 76-1, M2.5–M12) & `drill_point_depth` (118°) | 9 | 1 | 7 | 1 |
| **Zwischensumme `hole_tables.py`** | **109** | **81** | **7** | **21** |
| **Gesamt (Einzelmaße)** | **384** | **348 (90,6 %)** | **11 (2,9 %)** | **25 (6,5 %)** |

Zusätzlich wurden **21 Vorzugslängenreihen** (8 × ISO 4762, 7 × ISO 10642, 6 × ISO 4017; insgesamt **252 Einzellängen**) geprüft und vollständig in den kommerziellen Längenmatrizen (`[Q1]`, `[Q3]`, `[Q6]`, `[Q9]`) bestätigt.

### Kurzüberblick der wichtigsten Hinweise vor U4 (#222)
1. **ISO 10642 $t_{\min}$ (4 Abweichungen):** Entscheiden, ob bei der Übernahme nach Rust auf die aktuelle Ausgabe DIN EN ISO 10642:2020-02 (`M4: 1,4`, `M5: 1,75`, `M8: 2,9`, `M10: 3,5`) umgestellt wird.
2. **DIN 76-1 `thread_runout` (7 Abweichungen):** Der bisherige Näherungswert `4 * P` unterschreitet `e Regelfall` nach DIN 76-1:2016-08 um 0,8 bis 1,3 mm; außerdem sollte die irreführende Docstring-Angabe („Form A“, „a“) korrigiert werden.
3. **Unbelegte Gruppen (25 Werte):** Besonders relevant sind `DIN_974_1` mit Scheibe (Reihe 5, 16 Werte; zusätzlich Klärung $h_{\text{nom}}$ vs. $h_{\max}$), `RUTHEX_INSERTS` `min_depth` (4 Werte, Zeichnungsmaß im PDF) sowie die bereits als unverified markierten Einschraubtiefen (`alu_cast`, `brass`, `plastic`).
4. **Veraltete/fehlerhafte Kommentar-Links im Code:** Die 13 SKF-Web-URLs in `standard_parts.py` liefern ohne JS keinen Text; der Link `schraube-mutter.de` in `hole_tables.py` listet keine DIN-74-Form-F-Werte.

---

## Ergebnis von `tools/check_sources.py`

- **Befehl:** `python3 tools/check_sources.py docs/research/2026-12-05-normteile-pruefung-neon.md`
- **Datum:** 2026-12-05
- **Quellen-Links gesamt:** 30
- **Erreichbar (HTTP 200):** 30 von 30 (100,0 %)
- **Nicht erreichbar:** 0 von 30
- **Zitate bestätigt:** 30 voll bestätigt, 0 teilweise bestätigt, 0 nicht gefunden
- **Zahlenwerte bestätigt:** 1202 von 1202 Werten im Quelltext nachgewiesen (100,0 %)
- **Auffällige Einträge mit nicht gefundenen Zahlen:** Keine (*„Keine auffälligen Einträge mit fehlenden Zahlen gefunden.“*)
