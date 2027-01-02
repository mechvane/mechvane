//! Word lists of `mechvane/katalog_suche.py`, sorted. `gate.py` fails when they differ.

/// Words that carry no subject (`_STOP`).
pub const STOP: &[&str] = &[
    "a", "aber", "about", "achte", "actually", "add", "adding", "aendert", "after", "already", "als", "also", "am",
    "an", "and", "any", "are", "around", "as", "at", "auf", "aus", "avoid", "back", "backing", "be", "beachten",
    "before", "bei", "best", "between", "bin", "bis", "brauche", "braucht", "by", "can", "change", "changes", "check",
    "choose", "da", "damit", "darf", "das", "dass", "dem", "den", "der", "des", "die", "do", "doch", "does", "du",
    "ein", "eine", "einem", "einen", "einer", "eines", "er", "es", "estimate", "even", "exist", "final", "five",
    "for", "four", "from", "fuer", "get", "gibt", "gibt's", "gilt", "give", "good", "habe", "hat", "how", "i", "ich",
    "if", "ihr", "im", "in", "into", "is", "ist", "it", "its", "ja", "just", "kann", "keep", "know", "leave", "lege",
    "like", "long", "mache", "made", "make", "man", "many", "matter", "me", "mein", "meine", "mit", "moeglich",
    "more", "much", "muss", "must", "my", "nach", "need", "nehme", "next", "nicht", "nimmt", "noch", "nur", "ob",
    "oder", "of", "ohne", "on", "onto", "or", "our", "out", "per", "pick", "put", "really", "rechne", "regular",
    "reicht", "sein", "should", "sich", "sie", "sind", "so", "soll", "sollte", "sonst", "stay", "still", "styles",
    "take", "than", "that", "the", "their", "them", "then", "there", "they", "this", "three", "to", "too", "two",
    "ueber", "um", "und", "under", "unter", "use", "very", "viel", "viele", "vom", "von", "vor", "waehle", "waehlt",
    "wann", "warum", "was", "we", "welche", "welchen", "welcher", "welches", "wenn", "werden", "what", "when",
    "where", "which", "why", "wie", "wieviel", "wieviele", "will", "wir", "wird", "with", "without", "wo", "worauf",
    "work", "works", "wurde", "you", "your", "zu", "zum", "zur",
];

/// Units of measurement: never stemmed (`_UNITS`).
pub const UNITS: &[&str] = &[
    "a", "bar", "celsius", "cm", "deg", "degree", "degrees", "dm", "fahrenheit", "ft", "g", "ghz", "gpa", "grad", "h",
    "hr", "hrs", "hz", "inch", "inches", "ka", "kelvin", "kg", "khz", "km", "kn", "kpa", "ksi", "kv", "kw", "lb",
    "lbf", "lbs", "m", "ma", "mbar", "mg", "mhz", "mil", "min", "mm", "mn", "mpa", "ms", "mv", "mw", "n", "nm", "nmm",
    "ohm", "oz", "pa", "percent", "prozent", "psi", "rad", "rpm", "sec", "t", "um", "umin", "us", "v", "w",
];

/// Words before a number that is a class or name, not a size (`_NON_DIM_PRE`).
pub const NON_DIM_PRE: &[&str] = &[
    "aisi", "astm", "aw", "din", "en", "festigkeitsklasse", "form", "gjl", "gjs", "grade", "iso", "klasse",
    "property", "sae", "typ", "type", "vdi",
];

/// Words never listed as missing (`_FILLER`).
pub const FILLER: &[&str] = &[
    "against", "allowed", "between", "big", "brauche", "darf", "gegen", "go", "goes", "gross", "had", "has", "have",
    "klein", "lang", "liegt", "muss", "nehme", "often", "other", "passiert", "please", "put", "same", "should", "sit",
    "sits", "sitzt", "small", "soll", "take", "through", "tun", "usually", "want", "welche", "welchem", "welchen",
    "welcher", "welches", "ziehe", "zwischen",
];

/// Filter values an agent writes and the catalog's words for them (`_FILTER_WORDS`), longest key first.
pub const FILTER_WORDS: &[(&str, &[&str])] = &[
    ("injection moulding", &["spritzguss"]),
    ("injection molding", &["spritzguss"]),
    ("structural steel", &["baustahl"]),
    ("stainless steel", &["edelstahl"]),
    ("cast aluminium", &["aluguss", "aluminium"]),
    ("thread cutting", &["gewindeschneiden"]),
    ("cast aluminum", &["aluguss", "aluminium"]),
    ("spritzgiessen", &["spritzguss"]),
    ("laser cutting", &["laserschneiden"]),
    ("press fitting", &["einpressen"]),
    ("spring steel", &["federstahl"]),
    ("cnc milling", &["fraesen"]),
    ("cnc turning", &["drehen"]),
    ("3d printing", &["3d-druck", "fdm-druck", "fff"]),
    ("sheet metal", &["blechbearbeitung"]),
    ("mild steel", &["baustahl"]),
    ("zerspanung", &["cnc-fraesen", "cnc-drehen", "fraesen", "drehen"]),
    ("stainless", &["edelstahl"]),
    ("cast iron", &["gusseisen", "grauguss"]),
    ("polyamide", &["pa", "pa6"]),
    ("machining", &["zerspanung", "cnc-fraesen", "cnc-drehen", "fraesen", "drehen"]),
    ("aluminum", &["aluminium"]),
    ("titanium", &["titan"]),
    ("plastics", &["kunststoff", "kunststoffe", "thermoplaste"]),
    ("polyamid", &["pa", "pa6"]),
    ("drilling", &["bohren"]),
    ("grinding", &["schleifen"]),
    ("3d print", &["3d-druck", "fdm-druck", "fff"]),
    ("punching", &["stanzen"]),
    ("assembly", &["montage"]),
    ("plastic", &["kunststoff", "kunststoffe", "thermoplaste"]),
    ("milling", &["fraesen"]),
    ("turning", &["drehen"]),
    ("reaming", &["reiben"]),
    ("bending", &["biegen"]),
    ("welding", &["schweissen"]),
    ("casting", &["sandguss", "kokillenguss", "druckguss", "feinguss", "giessen", "guss"]),
    ("bonding", &["kleben"]),
    ("tapping", &["gewindeschneiden"]),
    ("copper", &["kupfer"]),
    ("rubber", &["elastomer", "kautschuk"]),
    ("metals", &["metalle", "stahl", "edelstahl", "aluminium", "gusseisen"]),
    ("metall", &["metalle", "stahl", "edelstahl", "aluminium", "gusseisen"]),
    ("gluing", &["kleben"]),
    ("steel", &["stahl"]),
    ("brass", &["messing"]),
    ("metal", &["metalle", "stahl", "edelstahl", "aluminium", "gusseisen"]),
    ("nylon", &["pa", "pa6"]),
    ("cnc", &["cnc-fraesen", "cnc-drehen", "zerspanung"]),
    ("fdm", &["fdm-druck", "3d-druck", "fff"]),
];
