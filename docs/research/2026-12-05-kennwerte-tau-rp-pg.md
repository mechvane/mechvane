# Recherchebericht: Kennwerte $\tau_B$, $R_{p0,2}$ und $p_G$ für die Katalog-Werkstoffe (#265)

- **Datum:** 2026-12-05
- **Bezug:** Issue #265; Vorarbeit #14 (`docs/research/2026-10-29-regeln-aus-kennwerten-flash.md`); Abgleich mit `MATERIAL_ENGAGEMENT_DEPTHS` in `mechvane/hole_tables.py`
- **Umfang:** Alle 35 Werkstoffe unter `katalog/eintraege/werkstoffe/*.json` (nur Bericht; keine Änderungen an `katalog/` oder Python-Code)

---

## Methodik und Einordnung der Kennwerte

1. **Scherfestigkeit $\tau_B$ [MPa = N/mm²]:**
   - Gesucht wurden **direkt in frei zugänglichen Primär- oder Sekundärquellen bezifferte** Scherfestigkeitswerte (Herstellerdatenblätter, Verbände wie Deutsches Kupferinstitut, VDI-2230-Auswertungstabellen von Ing.-Büro Hanke, sowie Kunststoff-Prüfwerte nach ASTM D732).
   - Für Werkstoffe, zu denen in den geprüften freien Quellen nur Gruppenverhältnisse $\tau_B / R_m$ (z. B. SFS/Hoffmann oder VDI 2230) vorliegen, wird kein selbst errechneter Zahlenwert als $\tau_B$ ausgegeben; dort bleibt $\tau_B$ mit **„nicht belegt“** (nicht gefunden) stehen.
2. **Dehngrenze $R_{p0,2}$ bzw. Ersatzkennwerte bei Gusseisen und Kunststoffen [MPa = N/mm²]:**
   - Bei duktilen Metallen (Stähle, Aluminium-, Kupfer-, Titanlegierungen) wird die 0,2-%-Dehngrenze $R_{p0,2}$ bzw. obere Streckgrenze $R_{eH}$ (Baustähle) angegeben.
   - **Hinweis Gusseisen (`en_gjl_250`):** Grauguss mit Lamellengraphit bricht spröde ohne ausgeprägte 0,2-%-Dehngrenze; angegeben werden daher die Zugfestigkeit $R_m$ und die 0,1-%-Dehngrenze $R_{p0,1}$.
   - **Hinweis Kunststoffe / Elastomere:** Thermoplaste besitzen keine metallische $R_{p0,2}$-Dehngrenze; je nach Norm (ISO 527 / ISO 37 / ASTM D638) werden die Streckspannung (*Yield stress*) bzw. bei spröden oder additiven Werkstoffen ohne Streckpunkt die Zugfestigkeit $R_m$ ausgewiesen.
3. **Grenzflächenpressung $p_G$ [MPa = N/mm²] und Belastungsart:**
   - Die aus Bossard Blatt 053–056 (Referenz: VDI 2230 Ausgabe 2015 bzw. Ausgabe 1986) stammenden $p_G$-Werte gelten als **statische Kurzzeitwerte beim Anziehen bei Raumtemperatur** (Bohrung ohne Fase). Für den Betriebszustand ohne bleibende Eindrückung empfiehlt die Quelle maximal `70 %` des Tabellenrichtwertes; bei motorischem (dynamischem/maschinellem) Anziehen kann $p_G$ bis zu `25 %` kleiner ausfallen.
   - Wo ein Katalog-Werkstoff nicht wörtlich mit Werkstoffnummer oder Kurzname in einer freien $p_G$-Tabelle geführt wird (z. B. `1.4301`, `1.4404`, `11SMnPb30`, Kupferlegierungen, Kunststoffe), bleibt $p_G$ als **„nicht belegt“** stehen. Druckspannungen nach ISO 604 oder ASTM D695 (Kunststoffe) bzw. Gleitlager-/Zahnkontaktpressungen werden nicht mit $p_G$ unter dem Schraubenkopf gleichgesetzt, sondern gesondert als ergänzender Hinweis vermerkt.

---

## Übersichtstabelle aller 35 Katalog-Werkstoffe

| Nr. | Werkstoff (`id`) | Gruppe | $\tau_B$ [MPa] | $R_{p0,2}$ (bzw. $R_m$ / Strecksp.) [MPa] | $p_G$ [MPa] | Belastungsart ($p_G$) |
| :---: | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `11smnpb30` | Automatenstahl | nicht belegt | min. 375 (+C, 16–40 mm; 245–440) | nicht belegt | – |
| 2 | `16mncr5_einsatzgehaertet` | Einsatzstahl | nicht belegt | 635 (d=11) / 590 (d=30) / 440 (d=63) | 1300 (VDI 2230:2015) | statisch (Kurzzeit Anzug, RT) |
| 3 | `1_4301` | Austenit. Edelstahl | nicht belegt | >= 190 (d <= 160 mm) | nicht belegt | – |
| 4 | `1_4305` | Automaten-Edelstahl | nicht belegt | >= 190 (d <= 160 mm) | nicht belegt | – |
| 5 | `1_4404` | Austenit. Edelstahl | nicht belegt | >= 200 (d <= 160 mm) | nicht belegt | – |
| 6 | `1_4571` | Austenit. Edelstahl | nicht belegt | >= 200 (d <= 160 mm) | nicht belegt | – |
| 7 | `42crmo4_verguetet` | Vergütungsstahl | 488 (VDI 2230, Hanke) | min. 900 (+QT, d <= 16 mm) | 850 (VDI 2230:1986) | statisch (Kurzzeit Anzug, RT) |
| 8 | `abs` | Thermoplast / FDM | 41,1 (ASTM D732, Platte) | 45 (Strecksp. ISO 527; FDM $R_m$: 49) | nicht belegt | – |
| 9 | `asa` | Thermoplast / FDM | 30,6 (ASTM D732, ASA/ABS) | 42–45 (Strecksp. ISO 527-1, FDM) | nicht belegt | – |
| 10 | `c45_verguetet` | Vergütungsstahl | nicht belegt | min. 490 (+QT, d <= 16 mm) | 770 (2015) / 700 (1986) | statisch (Kurzzeit Anzug, RT) |
| 11 | `cu_etp` | Reinkupfer | 152–200 (Flachpr., je Zust.) | 120–260 (R200–R300, EN 13601) | nicht belegt | – |
| 12 | `cusn12_c` | Guss-Zinnbronze | 195–240 (je Gießverf.) | 140 (GS) / 150 (GM/GC/GZ) | nicht belegt | – |
| 13 | `cusn8` | Knet-Zinnbronze | nicht belegt | 160 bis >= 700 (Weich bis R740) | nicht belegt | – |
| 14 | `cuzn39pb3` | Automatenmessing | 390 (Zustand hart) | >= 220 (R430) / 460 (hart) | nicht belegt | – |
| 15 | `en_ac_42100` | Al-Gusslegierung | 205 (A356-T6) / 83,0 (F) | 190 (Sandguss T6) / 210 (Kokille T6) | 310 (GK-AlSi7Mg wa, 2015) | statisch (Kurzzeit Anzug, RT) |
| 16 | `en_aw_2007` | Al-Automatenleg. | nicht belegt | >= 240 bis >= 250 (T3/T351) | nicht belegt | – |
| 17 | `en_aw_5083_h111` | Al-Knetlegierung | 175 (O/H111) | >= 110 (O/H111, t <= 20 mm) | 325 (VDI 2230:2015) | statisch (Kurzzeit Anzug, RT) |
| 18 | `en_aw_6060_t6` | Al-Knetlegierung | 139–162 (T6) | >= 160 (T6, t <= 20 mm) | nicht belegt | – |
| 19 | `en_aw_6082_t6` | Al-Knetlegierung | 210 (T6) | >= 255 (T6, t <= 5 mm) | 360 (VDI 2230:2015) | statisch (Kurzzeit Anzug, RT) |
| 20 | `en_aw_7075_t6` | Al-Knetlegierung | 331 (T6) | >= 485 (T6/T651, t <= 80 mm) | 540 (VDI 2230:2015) | statisch (Kurzzeit Anzug, RT) |
| 21 | `en_gjl_250` | Grauguss | 290 (Castfast) | $R_m$ 200–250 min. / $R_{p0,1}$ 165–228 | 850 (2015) / 800 (1986) | statisch (Kurzzeit Anzug, RT) |
| 22 | `pa12_sls` | Polyamid / SLS | 57–59 (ASTM D732, PA12 DAM) | 48 ($R_m$ XY/Z, SLS) | nicht belegt | – |
| 23 | `pa6_gf30` | PA6-GF30 | 85 (ASTM D732, trocken) | 85 (Strecksp. ISO 527) | nicht belegt | – |
| 24 | `pa6_trocken` | PA6 trocken | 69–76 (ASTM D732) | 80 (Strecksp. ISO 527, trocken) | nicht belegt | – |
| 25 | `pa_cf` | PA-CF / FDM | nicht belegt | 102 (X-Y) / 48 (Z) ($R_m$, ISO 527) | nicht belegt | – |
| 26 | `pc` | Polycarbonat | 63–69 (ASTM D732) | 65 (Strecksp. ISO 527) | nicht belegt | – |
| 27 | `petg` | Thermoplast / FDM | 62,1 (ASTM D732, Platte) | 43 (XY) / 48 (Z) (Strecksp. ISO 527-1) | nicht belegt | – |
| 28 | `petg_cf` | PETG-CF / FDM | nicht belegt | 35 (X-Y) / 29 (Z) ($R_m$); 59 (Extrudr) | nicht belegt | – |
| 29 | `pla` | Thermoplast / FDM | nicht belegt | 51 (XY) / 59 (Z) (Strecksp. ISO 527-1) | nicht belegt | – |
| 30 | `pom_c` | Polyacetal | 55 (ASTM D732) | 66 (Strecksp. ISO 527-1/-2) | nicht belegt | – |
| 31 | `pp` | Polypropylen / FDM | nicht belegt | 33 (PP-H Strecksp.); 11,9/8,9 (FDM $R_m$) | nicht belegt | – |
| 32 | `s235jr` | Baustahl | 264 (VDI 2230, Hanke) | min. 235 ($R_{eH}$, t <= 16 mm) | 490 (2015) / 260 (1986) | statisch (Kurzzeit Anzug, RT) |
| 33 | `s355j2` | Baustahl | 360 (VDI 2230, Hanke) | 355 ($R_{eH}$, t <= 16 mm) | 760 (VDI 2230:2015) | statisch (Kurzzeit Anzug, RT) |
| 34 | `ti_6al_4v` | Titanlegierung | 480–690 (gegl.) / 760 (STA) | 828–862 min. / 910 typ. | 1340 (VDI 2230:2015) | statisch (Kurzzeit Anzug, RT) |
| 35 | `tpu_95a` | Elastomer / FDM | nicht belegt | 26,6–41,4 ($R_m$ ISO 37, keine $R_{p0,2}$) | nicht belegt | – |

---

## Einzelnachweise je Werkstoff (Tabelle, Quelle, URL und wörtliches Zitat)

### 1. `11smnpb30`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | N/mm² | Kein direkter Tabellenwert für 11SMnPb30 in freien Quellen (SFS/Hoffmann nennt nur pauschal Baustahl `0,8 bis 0,85` für $\tau_B / R_m$). | – |
| $R_{p0,2}$ | min. 375 | N/mm² | Kaltgezogen (+C), `16 < d <= 40 mm` (gesamter Bereich je Abmessung: min. 245 bis min. 440; $R_m$ +C: 460–710, +SH: 380–570) | Beleg I |
| $p_G$ | nicht belegt | N/mm² | In Bossard Blatt 053–056 (VDI 2230) nicht aufgeführt. | – |

#### Beleg I: Saarstahl-Datenblatt 11SMnPb30 (Rp0,2 und Rm)

- **URL:** [https://en.saarstahl.com/app/uploads/2024/03/20200618100734-11SMnPb30-englisch.pdf](https://en.saarstahl.com/app/uploads/2024/03/20200618100734-11SMnPb30-englisch.pdf)
- **Stelle:** Seite 1, Mechanical properties (+SH und +C)
- **Wörtliches Zitat:**
  > „0,2% proof stress Rp0,2 [N/mm²] min. 440 min. 410 min. 375 min. 305 min. 245“
  > „Tensile strength Rm [N/mm²] 510 - 810 490 - 760 460 - 710 400 - 650 360 - 630“

---

### 2. `16mncr5_einsatzgehaertet`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | N/mm² | Kein direkter $\tau_B$-Wert für 16MnCr5 in freien Quellen (SFS/Hoffmann nennt nur Gruppenverhältnis `0,85 bis 1,0` für Einsatzstahl). | – |
| $R_{p0,2}$ | 635 / 590 / 440 | MPa | Kernstreckgrenze blindgehärtet (Anhaltswerte nach früherer DIN 17210) für d = 11 / 30 / 63 mm; nach Vergüten bei 200 °C $R_m$ min. 1000 N/mm² (d <= 16 mm) | Beleg I, Beleg II |
| $p_G$ | 1300 | N/mm² | `16 MnCr 5` (`1.7131`, $R_m$ min 1000 N/mm², VDI 2230:2015); **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur (motorisch bis 25 % kleiner; ohne bleibende Eindrückung max. 70 %) | Beleg III |

#### Beleg I: thyssenkrupp Materials Austria Werkstoffdatenblatt 1.7131 / 1.7139 (Rp0,2)

- **URL:** [https://ucpcdn.thyssenkrupp.com/_legacy/UCPthyssenkruppBAMXAustria/assets.files/download/baustahl_datenblatt_tk_7131_7139.pdf](https://ucpcdn.thyssenkrupp.com/_legacy/UCPthyssenkruppBAMXAustria/assets.files/download/baustahl_datenblatt_tk_7131_7139.pdf)
- **Stelle:** Seite 2, Anhaltswerte im blindgehärteten Zustand
- **Wörtliches Zitat:**
  > „11 635 880 – 1180 9 35“
  > „Bei Raumtemperatur im 30 590 780 – 1080 10 40 blindgehärteten Zustand 1) 63 440 640 – 940 11 40“

#### Beleg II: Saarstahl-Datenblatt 16MnCr5 / 16MnCrS5 (Rm vergütet)

- **URL:** [https://www.saarstahl.com/app/uploads/2024/03/20160318114954-16MnCr5-16MnCrS5-.pdf](https://www.saarstahl.com/app/uploads/2024/03/20160318114954-16MnCr5-16MnCrS5-.pdf)
- **Stelle:** Seite 1, Zugfestigkeit nach dem Vergüten bei 200 °C
- **Wörtliches Zitat:**
  > „Zugfestigkeit Rm [N/mm²] min. 1000 min. 900 min. 700“

#### Beleg III: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230, Ausgabe 2015)
- **Wörtliches Zitat:**
  > „16 MnCr 5 1.7131 1000 1300“
  > „Anmerkung: Alle Zahlenwerte sind Kurzzeitwerte bei Raumtemperatur“
  > „als Richtwerte zu verstehen!“

---

### 3. `1_4301`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Kein direkter $\tau_B$-Wert für 1.4301 in freien Herstellerdatenblättern (SFS/Hoffmann nennt nur pauschal `0,8` für lösungsgeglühten Austenit). | – |
| $R_{p0,2}$ | >= 190 | MPa | Lösungsgeglüht, d <= 160 mm ($R_m$: 500–700 MPa) | Beleg I |
| $p_G$ | nicht belegt | N/mm² | `1.4301` ist in Bossard Blatt 053 nicht namentlich geführt (dort nur verwandter Austenit `1.4303`: 630 N/mm² nach VDI 2230:2015 bzw. `X 5 CrNiMo 18 10`: 210 N/mm² nach VDI 2230:1986). | – |

#### Beleg I: Swiss Steel Datenblatt 1.4301 (Rp0,2 und Rm)

- **URL:** [https://swisssteel-group.com/content-media/documents/_import/1.4301_de.pdf](https://swisssteel-group.com/content-media/documents/_import/1.4301_de.pdf)
- **Stelle:** Seite 2, Mechanische Eigenschaften bei Raumtemperatur (längs)
- **Wörtliches Zitat:**
  > „≤ 160 ≤ 215 ≥ 190 ≥ 225 500 - 700 ≥ 45“

---

### 4. `1_4305`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Kein direkter $\tau_B$-Wert für 1.4305 in freien Quellen. | – |
| $R_{p0,2}$ | >= 190 | MPa | Lösungsgeglüht, d <= 160 mm ($R_m$: 500–750 MPa) | Beleg I |
| $p_G$ | nicht belegt | N/mm² | In Bossard Blatt 053 (VDI 2230) nicht aufgeführt. | – |

#### Beleg I: Swiss Steel Datenblatt 1.4305 (Rp0,2 und Rm)

- **URL:** [https://swisssteel-group.com/content-media/documents/_import/1.4305_de.pdf](https://swisssteel-group.com/content-media/documents/_import/1.4305_de.pdf)
- **Stelle:** Seite 2, Mechanische Eigenschaften bei Raumtemperatur
- **Wörtliches Zitat:**
  > „≤ 160 ≤ 230 ≥ 190 ≥ 225 500 - 750 ≥ 35“

---

### 5. `1_4404`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Kein direkter $\tau_B$-Wert für 1.4404 in freien Herstellerdatenblättern. | – |
| $R_{p0,2}$ | >= 200 | MPa | Lösungsgeglüht, d <= 160 mm ($R_m$: 500–700 MPa) | Beleg I |
| $p_G$ | nicht belegt | N/mm² | `1.4404` ist in Bossard Blatt 053 nicht namentlich geführt (dort nur `X5 CrNiMo 17 12 2` / `1.4401`: 630 N/mm² nach VDI 2230:2015). | – |

#### Beleg I: Swiss Steel Datenblatt 1.4404 (Rp0,2 und Rm)

- **URL:** [https://swisssteel-group.com/content-media/documents/_import/1.4404_de.pdf](https://swisssteel-group.com/content-media/documents/_import/1.4404_de.pdf)
- **Stelle:** Seite 2, Mechanische Eigenschaften bei Raumtemperatur
- **Wörtliches Zitat:**
  > „≤ 160 ≤ 215 ≥ 200 ≥ 235 500 - 700 ≥ 40“

---

### 6. `1_4571`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Kein direkter $\tau_B$-Wert für 1.4571 in freien Herstellerdatenblättern. | – |
| $R_{p0,2}$ | >= 200 | MPa | Lösungsgeglüht, d <= 160 mm ($R_m$: 500–700 MPa) | Beleg I |
| $p_G$ | nicht belegt | N/mm² | In Bossard Blatt 053 (VDI 2230) nicht namentlich geführt. | – |

#### Beleg I: Swiss Steel Datenblatt 1.4571 (Rp0,2 und Rm)

- **URL:** [https://swisssteel-group.com/content-media/documents/_import/1.4571_de.pdf](https://swisssteel-group.com/content-media/documents/_import/1.4571_de.pdf)
- **Stelle:** Seite 2, Mechanische Eigenschaften bei Raumtemperatur
- **Wörtliches Zitat:**
  > „≤ 160 ≤ 215 ≥ 200 ≥ 235 500 - 700 ≥ 40“

---

### 7. `42crmo4_verguetet`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 488 | N/mm² | VDI 2230-1:2015 Tabellenzeile `42CrMo4` bei $\tau_B / R_m = 0,65$ | Beleg I |
| $R_{p0,2}$ | min. 900 | N/mm² | Vergütet (+QT), d <= 16 mm ($R_m$: 1100–1300 N/mm²; dickere Querschnitte bis min. 500 N/mm²) | Beleg II |
| $p_G$ | 850 | N/mm² | `42 CrMo 4` ($R_m$ 1000 N/mm², VDI 2230:1986; in VDI 2230:2015 bei Bossard nicht gelistet); **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur | Beleg III |

#### Beleg I: Ing.-Büro Hanke VDI 2230-1:2015 Vergütungsstahl (tau_B)

- **URL:** [https://www.ing-hanke.de/wp-content/uploads/2019/10/Mindesteinschraubtiefe-hochfester-Schrauben-mit-metrischem-Regelgewinde-nach-VDI-2230-Blatt-1-Verg%C3%BCtungsstahl-Scherfestigkeitsverh%C3%A4ltnis0.65.pdf](https://www.ing-hanke.de/wp-content/uploads/2019/10/Mindesteinschraubtiefe-hochfester-Schrauben-mit-metrischem-Regelgewinde-nach-VDI-2230-Blatt-1-Verg%C3%BCtungsstahl-Scherfestigkeitsverh%C3%A4ltnis0.65.pdf)
- **Stelle:** Seite 1, Tabelle (Zeile 488 (42CrMo4))
- **Wörtliches Zitat:**
  > „Mindesteinschraubtiefen nach VDI 2230-1:2015 für Innengewinde in Vergütungsstahl (Scherfestigkeitsverhältnis τB / Rm = 0.65)“
  > „488 (42CrMo4) 10.9 3.5 4.5 5.5 6.4“

#### Beleg II: Saarstahl-Datenblatt 42CrMo4 / 42CrMoS4 (Rp0,2 und Rm)

- **URL:** [https://en.saarstahl.com/app/uploads/2024/03/20160323013851-42CrMo4-42CrMoS4.pdf](https://en.saarstahl.com/app/uploads/2024/03/20160323013851-42CrMo4-42CrMoS4.pdf)
- **Stelle:** Seite 1, Mechanical properties Quenched and tempered +QT
- **Wörtliches Zitat:**
  > „Rp0,2 [N/mm²] min. 900 min. 750 min. 650 min. 550 min. 500“
  > „Tensile strength Rm [N/mm²] 1100 - 1300 1000 - 1200 900 - 1100 800 - 950 750 - 900“

#### Beleg III: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230, Ausgabe 1986)
- **Wörtliches Zitat:**
  > „Nach VDI 2230, Ausgabe 1986 mit bewährten Grenzwerten“
  > „42 CrMo 4 1000 850“

---

### 8. `abs`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 41,1 | MPa | ASTM D732 (extrudierte ABS-Platte ALLEN 6000; für FDM-gedrucktes ABS ohne direkten ASTM-D732-Beleg) | Beleg I |
| Streckspannung / $R_m$ | 45 / 49 | MPa | Hinweis Kunststoff: Streckspannung 45 MPa (ISO 527, Halbzeug Kern); FDM-Zugfestigkeit $R_m$ 49 MPa (ASTM D638, Extrudr DuraPro ABS) | Beleg II, Beleg III |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert für Schraubenkopfauflage (ergänzender Druckwert: Compressive Strength yield 50,5 MPa nach ASTM D695 in ALLEN 6000; Ensinger ISO 604 1 % / 2 % Stauchung: 15 / 26 MPa). | – |

#### Beleg I: SEKISUI KYDEX ALLEN 6000 ABS Datenblatt (tau_B)

- **URL:** [https://mpfs.io/kydex/docs/technical-data-sheet/tds-allen-6000.pdf](https://mpfs.io/kydex/docs/technical-data-sheet/tds-allen-6000.pdf)
- **Stelle:** Seite 1, Mechanical Properties (Shear Strength, ASTM D732)
- **Wörtliches Zitat:**
  > „Shear Strength ASTM D732 41.1 MPa 5,960 psi“
  > „Compressive Strength, yield ASTM D695 50.5 MPa 7,330 psi“

#### Beleg II: Kern GmbH Datenblatt ABS Nr. 2110 (Streckspannung)

- **URL:** [https://www.kern.de/de/technisches-datenblatt/acrylnitril-butadien-styrol-abs?n=2110_1](https://www.kern.de/de/technisches-datenblatt/acrylnitril-butadien-styrol-abs?n=2110_1)
- **Stelle:** Mechanische Eigenschaften, Streckspannung ISO 527
- **Wörtliches Zitat:**
  > „Streckspannung ISO 527 45 MPa“

#### Beleg III: Extrudr DuraPro ABS TDS (Rm FDM)

- **URL:** [https://3d.nice-cdn.com/upload/file/durapro-abs-TDS-en.pdf](https://3d.nice-cdn.com/upload/file/durapro-abs-TDS-en.pdf)
- **Stelle:** Section 1, Mechanical properties
- **Wörtliches Zitat:**
  > „Tensile strength ASTM D638 MPa 49“

---

### 9. `asa`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 30,6 | MPa | ASTM D732 an ASA-beschichtetem ABS-Plattenmaterial (ALLEN 5100WMG; für reines FDM-ASA direkt nicht belegt) | Beleg I |
| Streckspannung | 42 ± 1 / 45 ± 2 | MPa | Hinweis Kunststoff: *Tensile Yield Strength* ISO 527-1 (XY: 42 ± 1 MPa; Z: 45 ± 2 MPa; Filament: 40 ± 1 MPa) | Beleg II |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert (ergänzender Druckwert: Compressive Strength yield 48,8 MPa nach ASTM D695 an ALLEN 5100WMG). | – |

#### Beleg I: SEKISUI KYDEX ALLEN 5100WMG ASA/ABS Datenblatt (tau_B)

- **URL:** [https://mpfs.io/kydex/docs/technical-data-sheet/tds-allen-5100wmg.pdf](https://mpfs.io/kydex/docs/technical-data-sheet/tds-allen-5100wmg.pdf)
- **Stelle:** Seite 1, Mechanical Properties (Shear Strength, ASTM D732)
- **Wörtliches Zitat:**
  > „Co-extruded, High Impact ASA/ABS, Medium Gloss Sheet“
  > „Shear Strength ASTM D732 30.6 MPa 4,440 psi“
  > „Compressive Strength, yield ASTM D695 48.8 MPa 7,080 psi“

#### Beleg II: Prusament ASA Technical Data Sheet (Streckspannung FDM)

- **URL:** [https://prusament.com/wp-content/uploads/2022/10/ASA_Prusament_TDS_2022_16_EN.pdf](https://prusament.com/wp-content/uploads/2022/10/ASA_Prusament_TDS_2022_16_EN.pdf)
- **Stelle:** Seite 1–2, Mechanical properties of 3D printed testing specimens
- **Wörtliches Zitat:**
  > „Tensile Yield Strength for Filament [MPa] 40 ± 1 ISO 527“
  > „Tensile Yield Strength [MPa] 42 ± 1 45 ± 2 ISO 527-1“

---

### 10. `c45_verguetet`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | N/mm² | Kein direkter $\tau_B$-Wert für C45+QT in freien Quellen (Hanke listet nur C22E und 42CrMo4; SFS/Hoffmann nennt nur Gruppenverhältnis `0,65 bis 0,85` für Vergütungsstahl). | – |
| $R_{p0,2}$ | min. 490 | N/mm² | Vergütet (+QT), d <= 16 mm ($R_m$: 700–850 N/mm²) | Beleg I |
| $p_G$ | 770 / 700 | N/mm² | `Cq 45` (`1.1192`, $R_m$ min 700, VDI 2230:2015): 770 N/mm²; `C 45` ($R_m$ 800, VDI 2230:1986): 700 N/mm²; **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur | Beleg II |

#### Beleg I: Saarstahl-Datenblatt C45 (Rp0,2 und Rm)

- **URL:** [https://en.saarstahl.com/app/uploads/2024/03/20160401102929-0503_C45.pdf](https://en.saarstahl.com/app/uploads/2024/03/20160401102929-0503_C45.pdf)
- **Stelle:** Seite 1, Mechanical properties Quenched and tempered +QT
- **Wörtliches Zitat:**
  > „Rp0,2 [N/mm²] min. 490 min. 430 min. 370“
  > „Tensile strength Rm [N/mm²] 700 - 850 650 - 800 630 - 780“

#### Beleg II: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230:2015 und 1986)
- **Wörtliches Zitat:**
  > „Cq 45 1.1192 700 770“
  > „C 45 800 700“

---

### 11. `cu_etp`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 152–200 | MPa | C11000 / Cu-ETP Flachprodukte (weichgeglüht: 152 MPa, H02 halbhart: 172 MPa, hart: 193–200 MPa) | Beleg I, Beleg II |
| $R_{p0,2}$ | 120–260 | MPa | Stangen/Drähte nach EN 13601 (R200 max. 120 MPa; R250 min. 180–200 MPa; R300 min. 260 MPa) | Beleg III |
| $p_G$ | nicht belegt | N/mm² | In Bossard Blatt 053 (VDI 2230) nicht aufgeführt. | – |

#### Beleg I: AZoM C11000 Flat Products (tau_B)

- **URL:** [https://www.azom.com/article.aspx?ArticleID=6871](https://www.azom.com/article.aspx?ArticleID=6871)
- **Stelle:** Mechanical Properties Table (Soft Annealed bis Spring Temper)
- **Wörtliches Zitat:**
  > „221MPa (32ksi) 69MPa (10ksi)“
  > „152MPa (22ksi)“
  > „393MPa (57ksi) 365MPa (53ksi)“
  > „200MPa (29ksi)“

#### Beleg II: Alcavil Technical Data Sheet TDS-C11000-R02 (tau_B H02)

- **URL:** [https://www.alcavil.com.mx/fichas-tecnicas/en/electrolytic-copper-c11000.pdf](https://www.alcavil.com.mx/fichas-tecnicas/en/electrolytic-copper-c11000.pdf)
- **Stelle:** Seite 1, Mechanical Properties — H02 Half Hard
- **Wörtliches Zitat:**
  > „Electrolytic Tough Pitch Copper (Cu-ETP)“
  > „Shear Strength ~25 ksi (172 MPa)“

#### Beleg III: Wieland K18–K32 Datenblatt (Rp0,2)

- **URL:** [https://www.wieland.com/cn/content/download/18989/file/K18-K32_EN.pdf](https://www.wieland.com/cn/content/download/18989/file/K18-K32_EN.pdf)
- **Stelle:** Seite 2, Mechanical properties according to EN 13601
- **Wörtliches Zitat:**
  > „R200 2 160 1 40 5 200 200 – 120 25 35“
  > „R300 2 20 1 10 5 120 300 260 – 5 8“

---

### 12. `cusn12_c`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 195–240 | N/mm² | Bei 20 °C je nach Gießverfahren | Beleg I |
| $R_{p0,2}$ | 140 / 150 | N/mm² | Mindestwerte nach DIN EN 1982: Sandguss (GS) 140 N/mm²; Kokillen-/Strang-/Schleuderguss (GM/GC/GZ) 150 N/mm² | Beleg I |
| $p_G$ | nicht belegt | N/mm² | Kein VDI-2230-$p_G$-Wert für Schraubenkopfauflage. (Hinweis: DKI schätzt den örtlichen maximalen Bauteil-Flächendruck auf ca. `7.500 N/cm²` = `75 N/mm²` ab.) | Beleg I |

#### Beleg I: Deutsches Kupferinstitut Datenblatt CuSn12-C (tau_B und Rp0,2)

- **URL:** [https://kupfer.de/wp-content/uploads/2019/11/CuSn12-C.pdf](https://kupfer.de/wp-content/uploads/2019/11/CuSn12-C.pdf)
- **Stelle:** Seite 4, Abschnitt 4.1.1 (DIN EN 1982) und 4.1.2 (Scherfestigkeit, Flächendruck)
- **Wörtliches Zitat:**
  > „CuSn12-C – GS Sandguss 260 140 7 80“
  > „CuSn12-C – GC Strangguss 2) 300 150 6 90“
  > „a) Scherfestigkeit Sie beträgt bei 20 °C je nach Gießverfahren ca. 195 bis 240 N/mm².“
  > „Der örtliche maximale Flächendruck wird mit ca. 7.500 N/cm² abgeschätzt.“

---

### 13. `cusn8`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Weder DKI CuSn8 noch Wieland B18 nennen einen Scherfestigkeitswert. | – |
| $R_{p0,2}$ | 160 bis >= 700 | MPa | Bänder nach EN 1652 bzw. ASTM B888 (Weich* min. 160 MPa; H03* min. 485 MPa; R740 min. 700 MPa) | Beleg I |
| $p_G$ | nicht belegt | N/mm² | Kein VDI-2230-$p_G$-Wert für Schraubenkopfauflage (SGT FB09 nennt nur zulässige Gleitlager-Radiallast, keinen $p_G$-Wert). | – |

#### Beleg I: Wieland B18 Datenblatt CuSn8 (Rp0,2)

- **URL:** [https://www.wieland.com/de/content/download/9886/file/B18_RP_DE.pdf](https://www.wieland.com/de/content/download/9886/file/B18_RP_DE.pdf)
- **Stelle:** Seite 1, Mechanische Eigenschaften bei Raumtemperatur
- **Wörtliches Zitat:**
  > „R370 370-450 54-65 ≤ 300 ≤ 44 ≥ 50“
  > „R740 ≥ 740 ≥ 107 ≥ 700 ≥ 102“
  > „Weich* 385-450 56-65 ≥ 160 ≥ 23 ≥ 60“

---

### 14. `cuzn39pb3`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 390 | N/mm² | Zustand hart (bei $R_m$ 540 N/mm², $R_{p0,2}$ 460 N/mm²) | Beleg I |
| $R_{p0,2}$ | >= 220 bis 460 | MPa | R430 min. 220 MPa (R360 max. 350 MPa) laut Wieland Z32; Zustand hart 460 N/mm² laut Gemmel | Beleg I, Beleg II |
| $p_G$ | nicht belegt | N/mm² | In Bossard Blatt 053 (VDI 2230) nicht aufgeführt. | – |

#### Beleg I: Gemmel Metalle Legierungsbeschreibung CuZn39Pb3 (tau_B und Rp0,2 hart)

- **URL:** [https://www.gemmel-metalle.de/downloads/Legierungsbeschreibung_CuZn39Pb3.pdf](https://www.gemmel-metalle.de/downloads/Legierungsbeschreibung_CuZn39Pb3.pdf)
- **Stelle:** Seite 1, Festigkeitseigenschaften für Zustand hart
- **Wörtliches Zitat:**
  > „Festigkeitseigenschaften für Zustand hart“
  > „Zugfestigkeit Rm N/mm² 540“
  > „Streckgrenze Rp02 460“
  > „Scherfestigkeit in N/mm² 390“

#### Beleg II: Wieland Z32–Z33 Datenblatt CuZn39Pb3 (Rp0,2)

- **URL:** [https://www.wieland.com/hu/content/download/9842/file/Z32-Z33_EX_EN.pdf](https://www.wieland.com/hu/content/download/9842/file/Z32-Z33_EX_EN.pdf)
- **Stelle:** Seite 1, Rod / bar according to EN 12164
- **Wörtliches Zitat:**
  > „R360 6 80 5 60 360 – 350“
  > „R430 2 60 2 40 430 220 –“

---

### 15. `en_ac_42100`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 205 (T6) / 83,0 (F) | MPa | A356-T6 nach ASTM B769: 205 MPa; Sandguss unbehandelt (356.0-F, berechnet): 83,0 MPa | Beleg I, Beleg II |
| $R_{p0,2}$ | 190 / 210 | N/mm² | Mindestwerte T6: Sandguss 190 N/mm², Kokillenguss 210 N/mm² | Beleg III |
| $p_G$ | 310 | N/mm² | `GK-AlSi7Mg wa` (`3.2371.62`, $R_m$ min 250 N/mm², VDI 2230:2015); **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur | Beleg IV |

#### Beleg I: A356-T6 Properties Guide (tau_B T6)

- **URL:** [https://www.nbyichou.com/news/a356--a356-t6-aluminum-alloy-the-complete-guide-to-properties-machining-and-applications.html](https://www.nbyichou.com/news/a356--a356-t6-aluminum-alloy-the-complete-guide-to-properties-machining-and-applications.html)
- **Stelle:** Comprehensive Property Table (A356 As-Cast und A356-T6)
- **Wörtliches Zitat:**
  > „Shear Strength 165 MPa (24 ksi) 205 MPa (30 ksi) ASTM B769“

#### Beleg II: CastRite Metal Aluminum 356.0-F Specification (tau_B unbehandelt)

- **URL:** [https://castritemetal.com/PDF/356_specs.pdf](https://castritemetal.com/PDF/356_specs.pdf)
- **Stelle:** Seite 1, Mechanical Properties (356.0-F, Sand Cast)
- **Wörtliches Zitat:**
  > „Aluminium 356.0-F; UNS A03560; ISO 3522 and R2147 AlSi7Mg; AA356.0-F“
  > „Shear Strength 83.0 MPa 12000 psi Calculated“

#### Beleg III: Hegi Technisches Merkblatt AlSi7Mg (Rp0,2)

- **URL:** [https://hegi.ch/media/1199/technisches-merkblatt-alsi7mg.pdf](https://hegi.ch/media/1199/technisches-merkblatt-alsi7mg.pdf)
- **Stelle:** Seite 1, Mechanische Eigenschaften Sandguss und Kokillenguss T6
- **Wörtliches Zitat:**
  > „Zugfestigkeit min. T6 Rm N/mm2 230 290“
  > „0.2 %-Dehngrenze min. T6 Rp 0.2 N/mm2 190 210“

#### Beleg IV: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230:2015)
- **Wörtliches Zitat:**
  > „GK-AlSi7Mg wa 3.2371.62 250 310“

---

### 16. `en_aw_2007`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Kein direkter $\tau_B$-Wert in offenen Quellen ohne Bot-Sperre (SFS/Hoffmann nennt nur Gruppenverhältnis `0,6` für Al-Knetlegierungen). | – |
| $R_{p0,2}$ | >= 240 bis 325 | MPa | T3 / T351 gezogen min. 240 MPa (`<= 80 mm`, thyssenkrupp); kaltausgehärtet 250–325 N/mm² (Gemmel) | Beleg I, Beleg II |
| $p_G$ | nicht belegt | N/mm² | In Bossard Blatt 053 (VDI 2230) nicht aufgeführt. | – |

#### Beleg I: thyssenkrupp Schweiz Datenblatt EN AW-2007 (Rp0,2)

- **URL:** [https://datenblaetter.thyssenkrupp.ch/en_aw_2007_0618.pdf](https://datenblaetter.thyssenkrupp.ch/en_aw_2007_0618.pdf)
- **Stelle:** Seite 1, Mechanische Eigenschaften gezogen (T3 / T351)
- **Wörtliches Zitat:**
  > „T351 ≤ 80 ≤ 80 ≥ 240 ≥ 370 ≥5 ≥3 105“

#### Beleg II: Gemmel Metalle Datenblatt EN AW-2007 (Rp0,2 Bereich)

- **URL:** [https://www.gemmel-metalle.de/informationen/datenblatt-en-aw-2007.pdf](https://www.gemmel-metalle.de/informationen/datenblatt-en-aw-2007.pdf)
- **Stelle:** Seite 1, Kennwerttabelle
- **Wörtliches Zitat:**
  > „Zugfestigkeit Rm N/mm² 370-470“
  > „0,2-Streckgrenze N/mm² 250-325“

---

### 17. `en_aw_5083_h111`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 175 | MPa | thyssenkrupp Materials UK (bei Proof Strength 145 MPa, Tensile Strength 300 MPa) | Beleg I |
| $R_{p0,2}$ | >= 110 | MPa | Zustand O/H111, t <= 20 mm ($R_m$: 270–350 MPa) | Beleg II |
| $p_G$ | 325 | N/mm² | `AlMg4.5Mn F27 (AW-5083)` (`3.3547.08`, $R_m$ min 260 N/mm², VDI 2230:2015); **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur | Beleg III |

#### Beleg I: thyssenkrupp Materials UK Aluminium 5083 (tau_B)

- **URL:** [https://www.thyssenkrupp-materials.co.uk/aluminium-5083.html](https://www.thyssenkrupp-materials.co.uk/aluminium-5083.html)
- **Stelle:** Mechanical properties at room temperature
- **Wörtliches Zitat:**
  > „Proof Strength 145 MPa Tensile Strength 300 MPa Elongation 23% Shear Strength 175 MPa“

#### Beleg II: thyssenkrupp Schweiz Datenblatt EN AW-5083 (Rp0,2)

- **URL:** [https://datenblaetter.thyssenkrupp.ch/en_aw_5083_0717.pdf](https://datenblaetter.thyssenkrupp.ch/en_aw_5083_0717.pdf)
- **Stelle:** Seite 1, Mechanische Eigenschaften O/H111
- **Wörtliches Zitat:**
  > „O/H111 ≤ 80 ≤ 60 ≤ 20 ≥ 110 270–350“

#### Beleg III: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230:2015)
- **Wörtliches Zitat:**
  > „AlMg4.5Mn F27 3.3547.08 260 325“
  > „(AW-5083)“

---

### 18. `en_aw_6060_t6`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 139–162 | MPa | 6060-T6 Strangpress-/Allgemeinwerte | Beleg I |
| $R_{p0,2}$ | >= 160 | MPa | Zustand T6, t <= 20 mm ($R_m$ >= 215 MPa) | Beleg II |
| $p_G$ | nicht belegt | N/mm² | In Bossard Blatt 053 (VDI 2230) nicht aufgeführt. | – |

#### Beleg I: Modulus Metal Aluminum 6060-T6 Mechanical Properties (tau_B)

- **URL:** [https://www.modulusmetal.com/aluminum-6060-t6-mechanical-properties/](https://www.modulusmetal.com/aluminum-6060-t6-mechanical-properties/)
- **Stelle:** Mechanical Properties Table (6060-T6)
- **Wörtliches Zitat:**
  > „Yield strength (elastic limit) 150 – 175 MPa Tensile strength 190 – 222“
  > „Shear strength 139 – 162 MPa“

#### Beleg II: thyssenkrupp Schweiz Datenblatt EN AW-6060 (Rp0,2)

- **URL:** [https://datenblaetter.thyssenkrupp.ch/en_aw_6060_0717.pdf](https://datenblaetter.thyssenkrupp.ch/en_aw_6060_0717.pdf)
- **Stelle:** Seite 1, Mechanische Eigenschaften T6
- **Wörtliches Zitat:**
  > „T6 ≤ 80 ≤ 80 ≤ 20 ≥ 160 ≥ 215“

---

### 19. `en_aw_6082_t6`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 210 | MPa | Zustand T6 (bei Proof Stress 310 MPa, Tensile Strength 340 MPa) | Beleg I |
| $R_{p0,2}$ | >= 255 | MPa | Zustand T6, t <= 5 mm ($R_m$ >= 310 MPa) | Beleg II |
| $p_G$ | 360 | N/mm² | `AlMgSi 1 F31 (AW-6082)` (`3.2315.62`, $R_m$ min 290 N/mm², VDI 2230:2015); **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur | Beleg III |

#### Beleg I: thyssenkrupp Materials UK Aluminium 6082 (tau_B)

- **URL:** [https://www.thyssenkrupp-materials.co.uk/aluminium-6082.html](https://www.thyssenkrupp-materials.co.uk/aluminium-6082.html)
- **Stelle:** Mechanical properties at room temperature
- **Wörtliches Zitat:**
  > „Proof Stress 310 MPa Tensile Strength 340 MPa Elongation 11% Shear Strength 210 MPa“

#### Beleg II: thyssenkrupp Schweiz Datenblatt EN AW-6082 (Rp0,2)

- **URL:** [https://datenblaetter.thyssenkrupp.ch/en_aw_6082_0518.pdf](https://datenblaetter.thyssenkrupp.ch/en_aw_6082_0518.pdf)
- **Stelle:** Seite 1, Mechanische Eigenschaften T6
- **Wörtliches Zitat:**
  > „T6 ≤ 80 ≤ 80 - ≥ 255 ≥ 310“

#### Beleg III: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230:2015)
- **Wörtliches Zitat:**
  > „AlMgSi 1 F31 3.2315.62 290 360“
  > „(AW-6082)“

---

### 20. `en_aw_7075_t6`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 331 | MPa | 7075-T6 (Ultimate shear) | Beleg I |
| $R_{p0,2}$ | >= 485 | MPa | Zustand T6 / T651, t <= 80 mm ($R_m$ >= 540 MPa) | Beleg II |
| $p_G$ | 540 | N/mm² | `AlZnMgCu 1.5 (AW-7075)` (`3.4365.71`, $R_m$ min 540 N/mm², VDI 2230:2015); **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur | Beleg III |

#### Beleg I: AluCalculator Engineering Datasheet 7075-T6 (tau_B)

- **URL:** [https://www.alucalculator.com/materials/7075-t6/](https://www.alucalculator.com/materials/7075-t6/)
- **Stelle:** Engineering Datasheet 7075-T6
- **Wörtliches Zitat:**
  > „Yield (Rp0.2) 505 MPa 73 ksi (0.2% offset) Tensile (Rm) 570 MPa 83 ksi ultimate Shear Strength (τu) 331 MPa Ultimate shear“

#### Beleg II: thyssenkrupp Schweiz Datenblatt EN AW-7075 (Rp0,2)

- **URL:** [https://datenblaetter.thyssenkrupp.ch/en_aw_7075_0717.pdf](https://datenblaetter.thyssenkrupp.ch/en_aw_7075_0717.pdf)
- **Stelle:** Seite 1, Mechanische Eigenschaften T6 / T651
- **Wörtliches Zitat:**
  > „T6 ≤ 80 ≤ 80 ≥ 485 ≥ 540“

#### Beleg III: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230:2015)
- **Wörtliches Zitat:**
  > „AlZnMgCu 1.5 3.4365.71 540 540 (AW-7075)“

---

### 21. `en_gjl_250`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 290 | N/mm² | Scherfestigkeit $\sigma_{aB}$ für EN-GJL-250 | Beleg I |
| $R_m$ / $R_{p0,1}$ | 200–250 / 165–228 | N/mm² | Hinweis Gusseisen: spröde ohne $R_{p0,2}$; Zugfestigkeit $R_m$ min. 200–250 N/mm² (Stahl Seltmann 250–350 N/mm²); 0,1-%-Dehngrenze $R_{p0,1}$ min. 165–228 N/mm² | Beleg I |
| $p_G$ | 850 / 800 | N/mm² | `GJL-250 (GG-25)` (`0.6020`, $R_m$ min 250, VDI 2230:2015): 850 N/mm²; `GG 25` (VDI 2230:1986): 800 N/mm²; **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur | Beleg II |

#### Beleg I: Castfast Werkstoffeigenschaften GJL (tau_B, Rm, Rp0,1)

- **URL:** [https://www.castfast.com/wp-content/uploads/2024/07/Werkstoffeigenschaften-GJL-CASTFAST.pdf](https://www.castfast.com/wp-content/uploads/2024/07/Werkstoffeigenschaften-GJL-CASTFAST.pdf)
- **Stelle:** Seite 1, Spalte EN-GJL-250
- **Wörtliches Zitat:**
  > „Europa-Norm DIN EN 1561 aktuell EN-GJL-200 EN-GJL-250 EN-GJL-300 EN-GJL-350“
  > „Zugfestigkeit Rm min. N/mm² 160 - 200 200 - 250 240 - 300 280 - 350“
  > „0,1% -Dehngrenze Rp 0,1 min. N/mm² 130 - 195 165 - 228 195 - 260 228 - 285“
  > „Scherfestigkeit σaB N/mm² 230 290 345 400“

#### Beleg II: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230:2015 und 1986)
- **Wörtliches Zitat:**
  > „GJL-250 (GG-25) 0.6020 250 850 b)“
  > „GG 25 250 800“

---

### 22. `pa12_sls`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 57–59 | MPa | Polymer Handbook (spritzgegossenes PA-12, trocken DAM, ASTM D732; für SLS-PA12 direkt nicht belegt) | Beleg I |
| $R_m$ | 48 | MPa | Hinweis Kunststoff: Zugfestigkeit $R_m$ (EN ISO 527, EOS PA 2200 SLS) | Beleg II |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert (ergänzender Druckwert aus Ensinger Handbuch für TECAMID 12 / PA 12 nach EN ISO 604: 13 / 24 MPa bei 1 % / 2 % Stauchung). | – |

#### Beleg I: Polymer Handbook Polyamide (tau_B PA-12)

- **URL:** [http://nguyen.hong.hai.free.fr/EBOOKS/SCIENCE%20AND%20ENGINEERING/MECANIQUE/MATERIAUX/COMPOSITES/Polymer_Handbook/66286_35.pdf](http://nguyen.hong.hai.free.fr/EBOOKS/SCIENCE%20AND%20ENGINEERING/MECANIQUE/MATERIAUX/COMPOSITES/Polymer_Handbook/66286_35.pdf)
- **Stelle:** Abschnitt Polyamides (PA-12 DAM), Shear Strength ASTM D732
- **Wörtliches Zitat:**
  > „Shear Strength, ASTM D732 (MPa) 57-59“

#### Beleg II: EOS PA 2200 Datenblatt (Rm SLS-PA12)

- **URL:** [https://www.epfl.ch/schools/sti/ateliers/wp-content/uploads/2018/05/sls_PA2200_EOS.pdf](https://www.epfl.ch/schools/sti/ateliers/wp-content/uploads/2018/05/sls_PA2200_EOS.pdf)
- **Stelle:** Seite 1, Mechanical properties
- **Wörtliches Zitat:**
  > „Tensile strength EN ISO 527 48 MPa“

---

### 23. `pa6_gf30`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 85 | MPa | ASTM D732 bei 23 °C (`>PA6-GF30<` CM1011G-30, trocken) | Beleg I |
| Streckspannung | 85 | MPa | Hinweis Kunststoff: *Yield stress* (DIN EN ISO 527, Sustamid 6 GF 30 black) | Beleg II |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert (ergänzender Druckwert: `CM1011G-30` Compressive Strength ISO 604 bei 23 °C: 180 MPa trocken / 120 MPa konditioniert). | – |

#### Beleg I: Hongrun PA6 Reinforced Datasheet (tau_B PA6-GF30)

- **URL:** [http://hongrunplastics.com/public/uploads/images/20250926/PA6%20%E5%A2%9E%E5%BC%BA.pdf](http://hongrunplastics.com/public/uploads/images/20250926/PA6%20%E5%A2%9E%E5%BC%BA.pdf)
- **Stelle:** Seite 1, Spalte CM1011G-30 (>PA6-GF30<)
- **Wörtliches Zitat:**
  > „Shear Strength 23℃ ASTM D732 MPa 105 - 100 - 115 65 85 - 85“
  > „23℃ ISO 604 MPa 150 75 135 65 155 80 180 120“

#### Beleg II: Röchling Sustamid 6 GF 30 black Datenblatt (Streckspannung)

- **URL:** [https://www.roechling.com/fileadmin/assets/69/10/Sustamid%C2%AE%206%20GF%2030%20black%20%E2%80%93%20Technical%20Data%20Sheet%20(EN)%20%5B591069%5D.pdf](https://www.roechling.com/fileadmin/assets/69/10/Sustamid%C2%AE%206%20GF%2030%20black%20%E2%80%93%20Technical%20Data%20Sheet%20(EN)%20%5B591069%5D.pdf)
- **Stelle:** Seite 1, Mechanical properties
- **Wörtliches Zitat:**
  > „Yield stress DIN EN ISO 527 MPa 85“

---

### 24. `pa6_trocken`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 69–76 | MPa | ASTM D732: 69 MPa (Nylatron NSM PA6) bzw. 76 MPa (PA6-G / Ertalon 6PLA) | Beleg I, Beleg II |
| Streckspannung | 80 | MPa | Hinweis Kunststoff: *Yield stress* (DIN EN ISO 527, trocken) | Beleg III |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert (ergänzender Druckwert: PA6-G ISO 604 1/2/5 % Stauchung `34 / 64 / 93 MPa`; Ensinger TECAMID 6 `24 / 41 MPa` bei 1/2 %; Langzeit-Zulässigkeit unter Kriechen drastisch niedriger). | – |

#### Beleg I: MCAM Nylatron NSM PA6 Datasheet (tau_B)

- **URL:** [https://www.mcam.com/mam/37310/GEP-Nylatron%C2%AE%20NSM%20PA6_en_US.pdf](https://www.mcam.com/mam/37310/GEP-Nylatron%C2%AE%20NSM%20PA6_en_US.pdf)
- **Stelle:** Seite 1, Mechanical Properties (ASTM D732)
- **Wörtliches Zitat:**
  > „Shear Strength ASTM D732 MPa 69 ASTM D732 PSI 10,000“

#### Beleg II: in-form Datenblatt PA6-G (tau_B Guss-PA6)

- **URL:** [https://www.in-form-vollendet.de/wp-content/uploads/2021/10/datenblatt-PA6-G.pdf](https://www.in-form-vollendet.de/wp-content/uploads/2021/10/datenblatt-PA6-G.pdf)
- **Stelle:** Seite 1, Mechanische Eigenschaften
- **Wörtliches Zitat:**
  > „Scherfestigkeit ASTM D732 MPa 76“
  > „Druckspannung bei 1/2/5 % nomineller Stauchung ISO 604 MPa 34 / 64 / 93“

#### Beleg III: Röchling Sustamid 6 natural Datenblatt (Streckspannung)

- **URL:** [https://www.roechling.com/fileadmin/assets/Technical%20Data%20Sheet%20Sustamid%C2%AE%206%20natural%20591024%20EN.pdf](https://www.roechling.com/fileadmin/assets/Technical%20Data%20Sheet%20Sustamid%C2%AE%206%20natural%20591024%20EN.pdf)
- **Stelle:** Seite 1, Mechanical properties
- **Wörtliches Zitat:**
  > „Yield stress DIN EN ISO 527 MPa 80“

---

### 25. `pa_cf`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Keine ASTM-D732-Datenblattangabe für FDM-PA-CF in den geprüften Quellen (Untersuchungen zu Endlosfaser-CF-PA6-Laminaten sind nicht auf Kurzfaser-FDM übertragbar). | – |
| $R_m$ / Strecksp. | 102 ± 7 (X-Y) / 48 ± 6 (Z) | MPa | Hinweis Kunststoff: Zugfestigkeit $R_m$ richtungsabhängig (ISO 527, Bambu PAHT-CF); Prusament PA11-CF Streckspannung 42 ± 1 (XY) / 49 ± 2 (Z) MPa | Beleg I, Beleg II |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert für Kurzfaser-FDM-PA-CF. | – |

#### Beleg I: Bambu Lab PAHT-CF Technical Data Sheet (Rm X-Y und Z)

- **URL:** [https://wiki.bambulab.com/filament-acc/petcf-ppacf/c750bddfb8e44af6ae9f7dd9625fa458.pdf](https://wiki.bambulab.com/filament-acc/petcf-ppacf/c750bddfb8e44af6ae9f7dd9625fa458.pdf)
- **Stelle:** Seite 1, Mechanical Properties
- **Wörtliches Zitat:**
  > „Tensile Strength (X-Y) ISO 527, GB/T 1040 102 ± 7 MPa“
  > „Tensile Strength (Z) ISO 527, GB/T 1040 48 ± 6 MPa“

#### Beleg II: Prusament PA11 Carbon Fiber Black TDS (Streckspannung)

- **URL:** [https://prusament.com/wp-content/uploads/2022/08/TDS_PA11CFB.pdf](https://prusament.com/wp-content/uploads/2022/08/TDS_PA11CFB.pdf)
- **Stelle:** Seite 2, Mechanical properties
- **Wörtliches Zitat:**
  > „Tensile Yield Strength [MPa] 42 ± 1 49 ± 2 ISO 527-1“

---

### 26. `pc`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 63–69 | MPa | ASTM D732: 63 MPa (Altron LSG PC) bzw. 69 MPa Ultimate / 41 MPa Yield (Forgelabs PC CNC) | Beleg I, Beleg II |
| Streckspannung | 65 | MPa | Hinweis Kunststoff: *Yield stress* (DIN EN ISO 527) | Beleg III |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert (ergänzender Druckwert: Forgelabs ASTM D695 Compressive Strength 86 MPa; Ensinger TECANAT ISO 604 1/2 %: 16 / 29 MPa). | – |

#### Beleg I: MCAM Altron LSG PC Datasheet (tau_B)

- **URL:** [https://www.mcam.com/mam/40928/GEP-Altron%E2%84%A2%20LSG%20PC_en_US.pdf](https://www.mcam.com/mam/40928/GEP-Altron%E2%84%A2%20LSG%20PC_en_US.pdf)
- **Stelle:** Seite 1, Mechanical Properties (ASTM D732)
- **Wörtliches Zitat:**
  > „Shear Strength ASTM D732 MPa 63 ASTM D732 PSI 9,200“

#### Beleg II: Forgelabs Polycarbonate CNC Datasheet (tau_B Ultimate / Yield)

- **URL:** [https://forgelabs.com/3d-printing/materials/polycarbonate-cnc](https://forgelabs.com/3d-printing/materials/polycarbonate-cnc)
- **Stelle:** Mechanical Properties Table
- **Wörtliches Zitat:**
  > „Compressive StrengthASTM D69586 MPa“
  > „Shear Strength, UltimateASTM D73269 MPa“
  > „Shear Strength, YieldASTM D73241 MPa“

#### Beleg III: Röchling Sustanat PC natural Datenblatt (Streckspannung)

- **URL:** [https://www.roechling.com/fileadmin/assets/Technical%20Data%20Sheet%20Sustanat%C2%AE%20PC%20natural%20591046%20EN.pdf](https://www.roechling.com/fileadmin/assets/Technical%20Data%20Sheet%20Sustanat%C2%AE%20PC%20natural%20591046%20EN.pdf)
- **Stelle:** Seite 1, Mechanical properties
- **Wörtliches Zitat:**
  > „Yield stress DIN EN ISO 527 MPa 65“

---

### 27. `petg`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 62,1 | MPa | ASTM D732 (Plaskolite Vivak PETG-Platte; für FDM-gedrucktes PETG ohne direkten ASTM-D732-Beleg) | Beleg I |
| Streckspannung | 43 ± 1,8 / 48 ± 2,5 | MPa | Hinweis Kunststoff: *Tensile Yield Strength* ISO 527-1 (XY: 43 ± 1,8 MPa; Z: 48 ± 2,5 MPa; Filament: 45 ± 1 MPa) | Beleg II |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert (ergänzend: Vivak PETG Sheet Compressive Strength ASTM D695 55,2 MPa). | – |

#### Beleg I: Plaskolite Vivak PETG Sheet Datasheet (tau_B Platte)

- **URL:** [https://www.lookpolymers.com/pdf/Plaskolite-Vivak-PETG-Sheet.pdf](https://www.lookpolymers.com/pdf/Plaskolite-Vivak-PETG-Sheet.pdf)
- **Stelle:** Seite 1, Mechanical Properties
- **Wörtliches Zitat:**
  > „Compressive Strength 55.2 MPa 8000 psi ASTM D695“
  > „Shear Strength 62.1 MPa 9000 psi ASTM D732“

#### Beleg II: Prusament PETG Recycled TDS (Streckspannung FDM)

- **URL:** [https://prusament.com/wp-content/uploads/2022/03/8_PETG_RECYCLED_Prusament_TDS_2022.pdf](https://prusament.com/wp-content/uploads/2022/03/8_PETG_RECYCLED_Prusament_TDS_2022.pdf)
- **Stelle:** Seite 2, Mechanical properties
- **Wörtliches Zitat:**
  > „Tensile Yield Strength for Filament [MPa] 45 ± 1 ISO 527“
  > „Tensile Yield Strength [MPa] 43 ± 1.8 48 ± 2.5 ISO 527-1“

---

### 28. `petg_cf`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Kein direkter Scherfestigkeitswert nach ASTM D732 in den Herstellerdatenblättern belegt. | – |
| $R_m$ / Strecksp. | 35 ± 5 (X-Y) / 29 ± 4 (Z) | MPa | Hinweis Kunststoff: Zugfestigkeit $R_m$ (Bambu PETG-CF); Extrudr XPETG CF Streckspannung 59 ± 0,4 MPa (ISO 527) | Beleg I, Beleg II |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert. | – |

#### Beleg I: Bambu Lab PETG-CF Technical Data Sheet (Rm X-Y und Z)

- **URL:** [https://cdn.shopify.com/s/files/1/0584/7236/6216/files/Bambu_PETG-CF_Technical_Data_Sheet_V2.pdf](https://cdn.shopify.com/s/files/1/0584/7236/6216/files/Bambu_PETG-CF_Technical_Data_Sheet_V2.pdf)
- **Stelle:** Seite 1, Mechanical Properties
- **Wörtliches Zitat:**
  > „Tensile Strength (X-Y) ISO 527, GB/T 1040 35 ± 5 MPa“
  > „Tensile Strength (Z) ISO 527, GB/T 1040 29 ± 4 MPa“

#### Beleg II: Extrudr XPETG CF Datenblatt (Streckspannung)

- **URL:** [https://filamentworld.de/fact-sheets/Extrudr_XPETG-CF_Datenblatt_DE.pdf](https://filamentworld.de/fact-sheets/Extrudr_XPETG-CF_Datenblatt_DE.pdf)
- **Stelle:** Seite 1, Mechanische Eigenschaften
- **Wörtliches Zitat:**
  > „Streckspannung ISO 527 MPa 59 ± 0,4“

---

### 29. `pla`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Keine standardisierte ASTM-D732-Herstellerangabe für kompaktes PLA/FDM-PLA in frei abrufbaren Datenblättern. | – |
| Streckspannung | 51 ± 3 / 59 ± 2 | MPa | Hinweis Kunststoff: *Tensile Yield Strength* ISO 527-1 (XY: 51 ± 3 MPa; Z: 59 ± 2 MPa; Filament: 57 ± 1 MPa) | Beleg I |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert. | – |

#### Beleg I: Prusament PLA Technical Data Sheet (Streckspannung FDM)

- **URL:** [https://prusament.com/wp-content/uploads/2022/10/PLA_Prusament_TDS_2021_10_EN.pdf](https://prusament.com/wp-content/uploads/2022/10/PLA_Prusament_TDS_2021_10_EN.pdf)
- **Stelle:** Seite 2, Mechanical properties
- **Wörtliches Zitat:**
  > „Tensile Yield Strength for Filament [MPa] 57 ± 1 ISO 527“
  > „Tensile Yield Strength [MPa] 51 ± 3 59 ± 2 ISO 527-1“

---

### 30. `pom_c`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 55 | MPa | ASTM D732 | Beleg I |
| Streckspannung | 66 | MPa | Hinweis Kunststoff: Streckspannung (ISO 527-1/-2; Ensinger Handbuch TECAFORM AH: 67 MPa) | Beleg I, Beleg II |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert (ergänzender Druckwert: ISO 604 Druckspannung bei 1/2/5 % Stauchung `23 / 40 / 72 MPa` in Beleg I; Ensinger 1/2 % `20 / 35 MPa`). | – |

#### Beleg I: in-form Datenblatt POM-C (tau_B und Streckspannung)

- **URL:** [https://www.in-form-vollendet.de/wp-content/uploads/2021/10/datenblatt-POM-C.pdf](https://www.in-form-vollendet.de/wp-content/uploads/2021/10/datenblatt-POM-C.pdf)
- **Stelle:** Seite 1, Mechanische Eigenschaften
- **Wörtliches Zitat:**
  > „Streckspannung ISO 527-1/-2 MPA 66“
  > „Scherfestigkeit ASTM D732 MPa 55“
  > „Druckspannung bei 1/2/5 % nomineller Stauchung ISO 604 MPa 23 / 40 / 72“

#### Beleg II: Ensinger Konstruktionshandbuch TECAFORM AH (Streckspannung und Druckfestigkeit)

- **URL:** [https://plasticker.de/docs/news/Ensinger-Handbuch_01.pdf](https://plasticker.de/docs/news/Ensinger-Handbuch_01.pdf)
- **Stelle:** Seite 87, Werkstoffrichtwerte TECAFORM AH natur (POM-C)
- **Wörtliches Zitat:**
  > „Streckspannung [MPa] 32 67 73 57 26 34 67“
  > „Druckfestigkeit (1% / 2%) [MPa] 15 / 26 17 / 30 23 / 41 18 / 33 11 / 19 16 / 26 20 / 35“

---

### 31. `pp`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Kein allgemeingültiger kompakter ASTM-D732-Datenblattwert belegt (MCAM Proteus PP lässt das Feld leer). | – |
| Streckspannung / $R_m$ | 33 (PP-H) / 11,9 (XY) / 8,9 (Z) | MPa | Hinweis Kunststoff: PP-H Halbzeug Streckspannung 33 MPa (ISO 527, Kern); Ultrafuse PP FDM-Zugfestigkeit $R_m$ 11,9 MPa (XY) / 8,9 MPa (Z) | Beleg I, Beleg II |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert (ergänzend: Ensinger TECAPRO MT PP ISO 604 1/2 % `16 / 26 MPa`). | – |

#### Beleg I: Kern GmbH Datenblatt PP-H Nr. 1502 (Streckspannung)

- **URL:** [https://www.kern.de/de/technisches-datenblatt/polypropylen-pp-h?n=1502_1](https://www.kern.de/de/technisches-datenblatt/polypropylen-pp-h?n=1502_1)
- **Stelle:** Mechanische Eigenschaften, Streckspannung ISO 527
- **Wörtliches Zitat:**
  > „Streckspannung ISO 527 33 MPa“

#### Beleg II: BASF Ultrafuse PP TDS (Rm FDM)

- **URL:** [https://www.3dprod.com/wp-content/uploads/2023/11/FDM-PP_TDS-Ultrafuse-PP.pdf](https://www.3dprod.com/wp-content/uploads/2023/11/FDM-PP_TDS-Ultrafuse-PP.pdf)
- **Stelle:** Seite 2, Mechanical Properties (XY und Z)
- **Wörtliches Zitat:**
  > „Tensile strength ISO 527 11.9 MPa / 1.7 ksi - 8.9 MPa / 1.3 ksi“

---

### 32. `s235jr`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 264 | N/mm² | VDI 2230-1:2015 Tabellenzeile `264 (S235)` bei $\tau_B / R_m = 0,8$ | Beleg I |
| $R_{eH}$ ($R_{p0,2}$) | min. 235 | MPa | Obere Streckgrenze $R_{eH}$ (t <= 16 mm; $R_m$: 360–510 MPa) | Beleg II |
| $p_G$ | 490 / 260 | N/mm² | `S235 JRG1 (USt 37-2)` (`1.0036`, $R_m$ min 340, VDI 2230:2015): 490 N/mm²; `St 37` (VDI 2230:1986): 260 N/mm²; **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur | Beleg III |

#### Beleg I: Ing.-Büro Hanke VDI 2230-1:2015 Baustahl (tau_B)

- **URL:** [https://www.ing-hanke.de/wp-content/uploads/2019/10/Mindesteinschraubtiefe-hochfester-Schrauben-mit-metrischem-Regelgewinde-nach-VDI-2230-Blatt-1-Baustahl-Scherfestigkeitsverh%C3%A4ltnis0.8.pdf](https://www.ing-hanke.de/wp-content/uploads/2019/10/Mindesteinschraubtiefe-hochfester-Schrauben-mit-metrischem-Regelgewinde-nach-VDI-2230-Blatt-1-Baustahl-Scherfestigkeitsverh%C3%A4ltnis0.8.pdf)
- **Stelle:** Seite 1, Tabelle (Zeile 264 (S235))
- **Wörtliches Zitat:**
  > „Mindesteinschraubtiefen nach VDI 2230-1:2015 für Innengewinde in Baustahl (Scherfestigkeitsverhältnis τB / Rm = 0.8)“
  > „264 (S235) 10.9 5.2 6.6 8.1 9.6“

#### Beleg II: thyssenkrupp Steel Produktinformation S235JR (ReH und Rm)

- **URL:** [https://www.thyssenkrupp-steel.com/media/content_1/publikationen/precision_steel/produktinformationen_1/baustahl/thyssenkrupp_s235jr_produktinformation_precision_steel_de.pdf](https://www.thyssenkrupp-steel.com/media/content_1/publikationen/precision_steel/produktinformationen_1/baustahl/thyssenkrupp_s235jr_produktinformation_precision_steel_de.pdf)
- **Stelle:** Seite 2, Mechanische Eigenschaften (Walzzustand)
- **Wörtliches Zitat:**
  > „Walzzustand* min. 235 360 - 510 min . 26“

#### Beleg III: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230:2015 und 1986)
- **Wörtliches Zitat:**
  > „S235 JRG1(USt 37-2) 1.0036 340 490“
  > „St 37 370 260“

---

### 33. `s355j2`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 360 | N/mm² | VDI 2230-1:2015 Tabellenzeile `360 (S355)` bei $\tau_B / R_m = 0,8$ | Beleg I |
| $R_{eH}$ ($R_{p0,2}$) | 355 | MPa | Mindeststreckgrenze (t <= 16 mm; $R_m$: 470–630 MPa) | Beleg II |
| $p_G$ | 760 | N/mm² | `S355 JO (St 52-3U)` (`1.0553`, $R_m$ min 490, VDI 2230:2015); **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur | Beleg III |

#### Beleg I: Ing.-Büro Hanke VDI 2230-1:2015 Baustahl (tau_B)

- **URL:** [https://www.ing-hanke.de/wp-content/uploads/2019/10/Mindesteinschraubtiefe-hochfester-Schrauben-mit-metrischem-Regelgewinde-nach-VDI-2230-Blatt-1-Baustahl-Scherfestigkeitsverh%C3%A4ltnis0.8.pdf](https://www.ing-hanke.de/wp-content/uploads/2019/10/Mindesteinschraubtiefe-hochfester-Schrauben-mit-metrischem-Regelgewinde-nach-VDI-2230-Blatt-1-Baustahl-Scherfestigkeitsverh%C3%A4ltnis0.8.pdf)
- **Stelle:** Seite 1, Tabelle (Zeile 360 (S355))
- **Wörtliches Zitat:**
  > „360 (S355) 10.9 4.3 5.6 6.8 8.0“

#### Beleg II: thyssenkrupp Materials Processing Europe S355J2 (ReH und Rm)

- **URL:** [https://www.thyssenkrupp-materials-processing-europe.com/de/c-stahl/warmband/s235jr-s355k2/s355j2](https://www.thyssenkrupp-materials-processing-europe.com/de/c-stahl/warmband/s235jr-s355k2/s355j2)
- **Stelle:** Mechanische Eigenschaften
- **Wörtliches Zitat:**
  > „Die Güte S355J2 hat eine Mindeststreckgrenze von 355 MPa.“
  > „470–630“

#### Beleg III: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230:2015)
- **Wörtliches Zitat:**
  > „S355 JO (St 52-3U) 1.0553 490 760“

---

### 34. `ti_6al_4v`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | 480–690 (gegl.) / 760 (STA) | MPa | Geglüht (annealed): 480–690 MPa; lösungsgeglüht & ausgelagert (STA): 760 MPa | Beleg I, Beleg II |
| $R_{p0,2}$ | 828–862 min. / 910 typ. | N/mm² | Min. 828 (ASTM B348) / 862 (AMS 4928), typ. 910 N/mm² ($R_m$: 895–931 min. / 1000 typ.) | Beleg III |
| $p_G$ | 1340 | N/mm² | `TiAl6V4` (`3.7165.10`, $R_m$ min 890 N/mm², VDI 2230:2015); **statischer Kurzzeitwert** beim Anziehen bei Raumtemperatur | Beleg IV |

#### Beleg I: Carpenter Technology Ti 6Al-4V Datasheet (tau_B geglüht)

- **URL:** [https://www.carpentertechnology.com/hubfs/7407324/Material%20Saftey%20Data%20Sheets/Ti%206Al-4V.pdf](https://www.carpentertechnology.com/hubfs/7407324/Material%20Saftey%20Data%20Sheets/Ti%206Al-4V.pdf)
- **Stelle:** Typical Room-Temperature Strengths for Annealed Ti 6Al-4V
- **Wörtliches Zitat:**
  > „Ultimate Shear Strength 480-690 MPa (70-100 ksi)“

#### Beleg II: Aerospace Metals Ti-6Al-4V Grade 5 STA Data Sheet (tau_B STA)

- **URL:** [https://www.aerospacemetals.com/wp-content/uploads/2023/07/Titanium-Ti-6Al-4V-Grade-5-STA-Data-Sheet.pdf](https://www.aerospacemetals.com/wp-content/uploads/2023/07/Titanium-Ti-6Al-4V-Grade-5-STA-Data-Sheet.pdf)
- **Stelle:** Seite 1, Mechanical Properties (STA)
- **Wörtliches Zitat:**
  > „Shear Strength 760 MPa 110000 psi“

#### Beleg III: thyssenkrupp Materials Austria Datenblatt Titan Grade 5 (Rp0,2 und Rm)

- **URL:** [https://ucpcdn.thyssenkrupp.com/_legacy/UCPthyssenkruppBAMXAustria/assets.files/download/sonderwerkstoffe_datenblatt_titan_grade5.pdf](https://ucpcdn.thyssenkrupp.com/_legacy/UCPthyssenkruppBAMXAustria/assets.files/download/sonderwerkstoffe_datenblatt_titan_grade5.pdf)
- **Stelle:** Seite 1, Mechanische Richtwerte
- **Wörtliches Zitat:**
  > „ASTM B348: 895 Zugfestigkeit N/mm2 1000 AMS 4928: 931“
  > „ASTM B348: 828 Streckgrenze N/mm2 910 AMS 4928: 862“

#### Beleg IV: Bossard Technische Information Flaechenpressung (p_G)

- **URL:** [https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf](https://assets.eu.ctfassets.net/0vp0u5uh75zd/7MM4CVEWakvMoaUSg5YsPX/2f4fd67879facc612d4d7fbc9d218773/053_056_Flaechenpressung_Fastening_DE_01_2025.pdf)
- **Stelle:** Seite 53, Tabelle Grenzflächenpressung (VDI 2230:2015)
- **Wörtliches Zitat:**
  > „TiAl6V4 3.7165.10 890 1340“

---

### 35. `tpu_95a`

| Kenngröße | Wert | Einheit | Bedingung / Belastungsart | Beleg |
| :--- | :--- | :--- | :--- | :--- |
| $\tau_B$ | nicht belegt | MPa | Keine ASTM-D732- oder Scherfestigkeitsangabe in den Herstellerdatenblättern. | – |
| $R_m$ | 26,6 ± 0,6 / 41,4 ± 1,3 | MPa | Hinweis Elastomer/Thermoplast: keine Streckgrenze $R_{p0,2}$; Zugfestigkeit $R_m$ nach ISO 37 (Polymaker PolyFlex TPU95-HF: 26,6 ± 0,6 MPa; Prusament TPU 95A: 41,4 ± 1,3 MPa) | Beleg I, Beleg II |
| $p_G$ | nicht belegt | MPa | Kein VDI-2230-$p_G$-Wert. | – |

#### Beleg I: Polymaker PolyFlex TPU95-HF TDS (Rm ISO 37)

- **URL:** [https://wiki.polymaker.com/polymaker-products/more-about-our-products/documents/technical-data-sheets/tpu/polyflex-tm-tpu95-hf](https://wiki.polymaker.com/polymaker-products/more-about-our-products/documents/technical-data-sheets/tpu/polyflex-tm-tpu95-hf)
- **Stelle:** Mechanical Properties
- **Wörtliches Zitat:**
  > „26.6 ± 0.6 MPa“

#### Beleg II: Prusament TPU 95A TDS (Rm ISO 37)

- **URL:** [https://storage.googleapis.com/prusa3d-content-prod-14e8-wordpress-prusament-prod/2025/05/80316f6d-tds-prusament_tpu_95a_en-1.pdf](https://storage.googleapis.com/prusa3d-content-prod-14e8-wordpress-prusament-prod/2025/05/80316f6d-tds-prusament_tpu_95a_en-1.pdf)
- **Stelle:** Seite 2, Mechanical Properties
- **Wörtliches Zitat:**
  > „Tensile Strength [MPa] 41.4 ± 1.3 ISO 37“

---

## Abgleich mit `MATERIAL_ENGAGEMENT_DEPTHS` in `mechvane/hole_tables.py`

In `mechvane/hole_tables.py` (Zeilen 193–273) hinterlegt Mechvane statische Einschraubtiefenfaktoren $m/d$ für Festigkeitsklasse **8.8** und Regelgewinde sowie ein Mapping `_MATERIAL_ALIASES` für Katalog-Werkstoffe. Mithilfe der in `#14` (`docs/research/2026-10-29-regeln-aus-kennwerten-flash.md`) hergeleiteten Bruchgleichheitsformel für **M6 × 1 (8.8)** ($A_s = 20{,}123\,\text{mm}^2$, $R_{m,\text{Schraube}} = 800\,\text{N/mm}^2 \Rightarrow F_{\text{Zug}} = 16\,098{,}4\,\text{N}$, Innengewinde-Scherfläche je mm $A_n' = 12{,}191\,\text{mm}^2/\text{mm}$, $P = 1{,}0\,\text{mm}$, $d = 6{,}0\,\text{mm}$):

$$m_{\text{eff}} = \frac{F_{\text{Zug}}}{A_n' \cdot \tau_B}, \qquad m_{\text{ges}} = m_{\text{eff}} + 2 \cdot P$$

ergeben die belegten $\tau_B$-Werte folgenden Vergleich (**nur Vergleich, keine Änderung an `hole_tables.py`**):

### 1. Rechnerischer Abgleich je Werkstoff mit belegtem $\tau_B$

| Werkstoff (`id`) | Eintrag in `hole_tables.py` | Faktor $m/d$ | Belegtes $\tau_B$ [MPa] | $m_{\text{eff}}$ [mm] ($m_{\text{eff}}/d$) | $m_{\text{ges}}$ [mm] ($m_{\text{ges}}/d$) | Bewertung gegen `MATERIAL_ENGAGEMENT_DEPTHS` |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| `s235jr` | `steel` | `1.0` | 264 | 5,00 (`0,83 d`) | 7,00 (`1,17 d`) | **Stützt** (mit plastischer Tragreserve wie bei Bossard `1,0 d`; Hanke VDI-Tabelle nennt `8,2 mm` = `1,37 d` inkl. Anschnitt). |
| `s355j2` | `steel` | `1.0` | 360 | 3,67 (`0,61 d`) | 5,67 (`0,94 d`) | **Stützt** (`m_ges` liegt unter `1,0 d`; `steel: 1.0` ist hier konservativ). |
| `42crmo4_verguetet` | `steel` | `1.0` | 488 | 2,71 (`0,45 d`) | 4,71 (`0,78 d`) | **Stützt** (`steel: 1.0` liegt deutlich auf der sicheren Seite). |
| `en_gjl_250` | `cast_iron` | `1.0` | 290 | 4,55 (`0,76 d`) | 6,55 (`1,09 d`) | **Stützt** (`m_eff = 0,76 d`, `m_ges = 1,09 d` nahe `1,0 d`). |
| `en_aw_5083_h111` | `alu` (`_MATERIAL_ALIASES`) | `2.0` | 175 | 7,55 (`1,26 d`) | 9,55 (`1,59 d`) | **Stützt** (`2,0 d` deckt `m_ges = 1,59 d` konservativ ab; `alu_wrought = 1,4 d` wäre für `m_ges` zu knapp). |
| `en_aw_6060_t6` | `alu` (`_MATERIAL_ALIASES`) | `2.0` | 139–162 | 9,50–8,15 (`1,58–1,36 d`) | 11,50–10,15 (`1,92–1,69 d`) | **Stützt exakt** (`m_ges = 1,92 d` bei $\tau_B = 139\,\text{MPa}$ bestätigt `2,0 d` und die Zuordnung zu `alu` statt `alu_wrought`). |
| `en_aw_6082_t6` | `alu` (`_MATERIAL_ALIASES`) | `2.0` | 210 | 6,29 (`1,05 d`) | 8,29 (`1,38 d`) | **Stützt konservativ** (`2,0 d` hat hohe Reserve; bei $\tau_B = 210\,\text{MPa}$ läge sogar `m_ges = 1,38 d` knapp unter `alu_wrought = 1,4 d`). |
| `en_aw_7075_t6` | `alu_wrought` | `1.4` | 331 | 3,99 (`0,66 d`) | 5,99 (`1,00 d`) | **Stützt** (`1,4 d` liegt deutlich über `m_ges = 1,00 d`). |
| `en_ac_42100` | `alu_cast` (`UNVERIFIED`) | `2.0` | 205 (T6) / 83,0 (F) | 1,07 d (T6) / 2,65 d (F) | 1,41 d (T6) / 2,98 d (F) | **Gespalten / z. T. Widerspruch**: Für wärmebehandeltes T6 (`205 MPa`) stützt `2,0 d`; für unbehandelten Sandguss (`83 MPa`) **widerspricht** `2,0 d` deutlich (`~3,0 d` erforderlich). |
| `cuzn39pb3` | `brass` (`UNVERIFIED`) | `1.2` | 390 (hart) | 3,39 (`0,56 d`) | 5,39 (`0,90 d`) | **Stützt nur im Zustand hart** (`0,90 d <= 1,2 d`). Für weichere Messingzustände fehlt ein $\tau_B$-Beleg; bei `Cu-ETP` (152 MPa) ergäbe sich `1,78 d`, bei `CuSn12-C` (195 MPa) `1,46 d`. |
| `ti_6al_4v` | *(nicht im Alias)* | – | 480–760 | 2,75–1,74 (`0,46–0,29 d`) | 4,75–3,74 (`0,79–0,62 d`) | Kein Eintrag in `hole_tables.py`; rechnerisch genügen `< 0,8 d`. |
| `pa6_gf30` | `plastic` (`UNVERIFIED`) | `2.5` | 85 | 15,54 (`2,59 d`) | 17,54 (`2,92 d`) | **Widerspricht** (`m_eff = 2,59 d` und `m_ges = 2,92 d` überschreiten `2,5 d`). |
| `pa6_trocken` | `plastic` (`UNVERIFIED`) | `2.5` | 69–76 | 19,14–17,38 (`3,19–2,90 d`) | 21,14–19,38 (`3,52–3,23 d`) | **Widerspricht** (`2,5 d` reicht für 8.8 bei weitem nicht aus). |
| `pc` | `plastic` (`UNVERIFIED`) | `2.5` | 63–69 | 20,96–19,14 (`3,49–3,19 d`) | 22,96–21,14 (`3,83–3,52 d`) | **Widerspricht** (`2,5 d` deutlich zu gering für 8.8). |
| `petg` | *(blockiert in `normalize_material`)* | – | 62,1 (Platte) | 21,26 (`3,54 d`) | 23,26 (`3,88 d`) | **Stützt die Sperre in `normalize_material`** (`use_insert=True` nötig). |
| `pa12_sls` | `plastic` (`UNVERIFIED`) | `2.5` | 57–59 (DAM) | 23,17–22,38 (`3,86–3,73 d`) | 25,17–24,38 (`4,19–4,06 d`) | **Widerspricht** (`2,5 d` deutlich zu gering für 8.8). |
| `pom_c` | `plastic` (`UNVERIFIED`) | `2.5` | 55 | 24,01 (`4,00 d`) | 26,01 (`4,33 d`) | **Widerspricht** (`2,5 d` deutlich zu gering für 8.8). |
| `abs` | *(blockiert in `normalize_material`)* | – | 41,1 (Platte) | 32,13 (`5,36 d`) | 34,13 (`5,69 d`) | **Stützt die Sperre in `normalize_material`**. |
| `asa` | *(blockiert in `normalize_material`)* | – | 30,6 (ASA/ABS) | 43,15 (`7,19 d`) | 45,15 (`7,53 d`) | **Stützt die Sperre in `normalize_material`**. |

### 2. Gesamtbewertung gegen `MATERIAL_ENGAGEMENT_DEPTHS`

1. **Stahl (`steel: 1.0`), Grauguss (`cast_iron: 1.0`) und Aluminium-Knetlegierungen (`alu: 2.0`, `alu_wrought: 1.4`):**
   - Die belegten $\tau_B$-Werte **stützen** die in `hole_tables.py` hinterlegten Faktoren und auch die vorsichtige Zuordnung von `en_aw_6060_t6` und `en_aw_5083_h111` zu `alu (2.0 d)` statt `alu_wrought (1.4 d)`.
   - Für `11smnpb30`, `c45_verguetet`, `16mncr5_einsatzgehaertet`, `en_aw_2007` und die vier austenitischen Edelstähle (`1_4301`, `1_4305`, `1_4404`, `1_4571`) fehlen noch direkte $\tau_B$-Belege in den geprüften freien Quellen.
2. **Aluguss (`alu_cast: 2.0`, als `UNVERIFIED` markiert):**
   - Je nach Wärmebehandlungszustand liegen die Werte weit auseinander: Für T6 (`en_ac_42100`, 205 MPa) genügt `2.0 d` (`m_ges = 1,41 d`), für unbehandelten Sandguss (83 MPa) **widerspricht** `2.0 d` der Bruchgleichheit (`m_ges = 2,98 d`).
3. **Messing / Kupferlegierungen (`brass: 1.2`, als `UNVERIFIED` markiert):**
   - Für hartes `cuzn39pb3` (390 MPa) stützt die Rechnung `1.2 d` (`m_ges = 0,90 d`). Für weichere Messing- oder Bronze-/Kupferwerkstoffe wie `cusn12_c` (`m_ges = 1,46 d`) und `cu_etp` (`m_ges = 1,78 d`) wäre `1.2 d` zu knapp.
4. **Kunststoffe (`plastic: 2.5`, als `UNVERIFIED` markiert):**
   - Die analytische Rechnung auf Basis der belegten ASTM-D732-Werte **widerspricht** dem Faktor `2.5 d` für alle belegten Kunststoffe im Direktgewinde mit 8.8-Schrauben (`m_ges = 2,92 d` bis `7,53 d`). Gleichzeitig **stützt** dies den Warnhinweis in `hole_tables.py` (`use_insert=True`) sowie die gezielte Zurückweisung von `pla`, `petg`, `abs`, `asa` in `normalize_material()`, die konsequenterweise auch für `pa12_sls`, `pa6_trocken`, `pa6_gf30`, `pa_cf`, `petg_cf`, `pom_c`, `pc`, `pp` und `tpu_95a` gilt.

---

## Ergebnis von `tools/check_sources.py`

- **Datum:** 2026-12-06
- **Befehl:** `python3 tools/check_sources.py docs/research/2026-12-05-kennwerte-tau-rp-pg.md` (Exit-Code 0)
- **Geprüfte Markdown-Dateien:** 1
- **Quellen-Links gesamt:** 77
- **Erreichbar (HTTP 200):** 77 von 77 (100.0%)
- **Nicht erreichbar:** 0 von 77
- **Zitate bestätigt:** 77 voll bestätigt, 0 teilweise bestätigt, 0 nicht gefunden
- **Zahlenwerte bestätigt:** 588 von 588 Werten im Quelltext nachgewiesen (100.0%)
- **Auffällige Einträge mit nicht gefundenen Zahlen:** Keine auffälligen Einträge mit fehlenden Zahlen gefunden.
