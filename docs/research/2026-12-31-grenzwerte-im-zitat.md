# Steht jeder Grenzwert im Zitat seiner Quelle? (#556, mechvane/mechvane#4)

Stand 2026-12-31, alle Schwellen aus `design_profiles.json`, `RULE_SOURCES` und den Vorgaben in `design_rules.py`, verglichen mit den
Zitaten im Katalog. Die Hubs-Seite zum Fräsen wurde am 31.12. neu gelesen, die übrigen Zitate sind die im Katalog.

| Regel | Schwelle | Zitat | drin? | Wofür der Wert gilt |
|---|---|---|---|---|
| Wand, FDM | 1,2 mm | Hubs: „wall thickness of 1.2 mm“ | ja | was Hubs druckt (3 Bahnen), Empfehlung |
| Wand, Fräsen | 1,0 mm | Protolabs: „above 0.040 in. (1.02mm) is required“ | ja, gerundet | Annahmegrenze eines Dienstleisters |
| Wand, Fräsen, Kunststoff | 1,5 mm | Hubs: „1.5 mm (plastics)“ | ja | Empfehlung, machbar 1,0 mm |
| Randabstand | 1,5 × d | AS 4100: „1.50 × bolt diameter“ | ja | Schrauben im Stahlbau, gewalzte oder gesägte Kante |
| Randabstand, Stahl, glattes Loch | 1,2 × d | EN 1993-1-8: „e1 ≥ 1,2 * d0“ | ja | Schrauben im Stahlbau |
| Gewindetiefe ohne Werkstoff | 1,5 × d | Hubs: „Minimum: 1.5 times nominal diameter“ | ja, als zweite Quelle; gezeigt wird die erste (Bossard) | Empfehlung |
| Überhang, FDM | 45° | Hubs: „up to 45°“ | ja | Empfehlung |
| Loch, FDM | 2,0 mm | Hubs: „Minimum hole diameter 2.0 mm“ | ja, als zweite Quelle; gezeigt wird die erste (Überhang) | Angebotsgrenze |
| Loch, Fräsen | 1,0 mm | Hubs: „any diameter larger than 1 mm“ | ja, **seit #556 gezeigt** | machbar; unter 2,5 mm Sonderwerkzeug |
| Eckenradius, Fräsen | 1,5 mm | Hubs: „⅓ times cavity depth“ | **nein** | eigener Wert (3-mm-Fräser), seit #556 so benannt; Fictiv nennt 0,8 mm |
| Lochtiefe, Fräsen | 10 × d | Hubs: „Typical: 10 times nominal diameter“ | ja, **Zitat in #556 ergänzt** (stand nur „4 times“) | üblich; empfohlen 4 ×, machbar 40 × |
| Liegendes Loch, FDM | 6 mm | Hubs beschreibt das Durchhängen, ohne Zahl | **nein** | eigener Wert, seit #556 auch in der Meldung so benannt |
| Einschmelzgewinde | je Größe | Ruthex, CNC Kitchen: „approx. 1 mm“ Zugabe | Tiefenzugabe ja, Lochmaße nicht im Zitat | Herstellertabelle |
| Senkung, Freiraum | keine Zahl | Protolabs: „largest diameter“ | ja (Vorgehen) | Vorgehen, kein Grenzwert |

Offen, kein falsches Urteil: eine Meldung soll die Quelle zeigen, aus der gerade
ihr Wert stammt, nicht immer die erste des Eintrags (Idee von mkinney zur Art der Grenze: #557).
