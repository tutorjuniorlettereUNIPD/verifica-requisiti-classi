from pathlib import Path
import re
import pandas as pd
import streamlit as st

BASE_DIR = Path(__file__).resolve().parent
COURSES_FILE = BASE_DIR / "corsi_list.xlsx"
RULES_FILE = BASE_DIR / "requisiti_ministero.xlsx"

st.set_page_config(page_title="CheckMySSD", page_icon="📚", layout="wide")
st.markdown("""
<style>
/* Pulsanti principali: colore verde */
.stButton > button[kind="primary"] {
    background-color: #218838;
    color: white;
    border: 1px solid #218838;
}

/* Colore quando il mouse passa sopra il pulsante */
.stButton > button[kind="primary"]:hover {
    background-color: #19692c;
    border-color: #19692c;
    color: white;
}
</style>
""", unsafe_allow_html=True)
@st.cache_data
def load_courses():
    df = pd.read_excel(COURSES_FILE, sheet_name="Corsi")
    required = {"Codice_insegnamento", "Nome_corso", "CFU", "SSD"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Nel foglio Corsi mancano le colonne: {', '.join(sorted(missing))}")
    df["CFU"] = pd.to_numeric(df["CFU"], errors="coerce").fillna(0)
    for col in ["Codice_insegnamento", "Nome_corso", "SSD"]:
        df[col] = df[col].fillna("").astype(str).str.strip()
    if "Corso_di_laurea" not in df:
        df["Corso_di_laurea"] = ""
    return df

@st.cache_data
def load_rules():
    classes = pd.read_excel(RULES_FILE, sheet_name="Classi").fillna("")
    rules = pd.read_excel(RULES_FILE, sheet_name="Requisiti").fillna("")
    rules["CFU_richiesti"] = pd.to_numeric(rules["CFU_richiesti"], errors="coerce").fillna(0)
    rules["Attiva"] = rules["Attiva"].astype(str).str.strip().str.upper()
    # Profilo: variante dei requisiti all'interno di una classe (es. STD, LIN). Vuoto = STD.
    if "Profilo" not in rules.columns:
        rules["Profilo"] = "STD"
    rules["Profilo"] = rules["Profilo"].astype(str).str.strip().str.upper().replace("", "STD")
    # Foglio Profili (facoltativo): etichette e descrizioni mostrate all'utente.
    try:
        profiles = pd.read_excel(RULES_FILE, sheet_name="Profili").fillna("")
    except ValueError:
        profiles = pd.DataFrame()
    for col in ["Codice_classe", "Profilo", "Etichetta", "Descrizione"]:
        if col not in profiles.columns:
            profiles[col] = ""
    profiles["Codice_classe"] = profiles["Codice_classe"].astype(str).str.strip()
    profiles["Profilo"] = profiles["Profilo"].astype(str).str.strip().str.upper()
    return classes, rules, profiles

def split_ssd(value):
    return [x.strip().upper() for x in str(value).split(";") if x.strip()]

def course_matches_ssd(ssd, allowed):
    ssd = str(ssd).strip().upper()
    # exact match for specific SSD; prefix match for group/prefix rules like L-FIL-LET
    return any(ssd == a or ("/" not in a and ssd.startswith(a + "/")) for a in allowed)

def total_cfu_for_rule(selected_courses, allowed):
    # Each course row is counted once in this total, even if several prefixes overlap.
    return sum(float(c["CFU"]) for c in selected_courses if course_matches_ssd(c["SSD"], allowed))

def assess(selected_courses, rules_for_class):
    results = []
    for _, rule in rules_for_class.iterrows():
        allowed = split_ssd(rule["SSD_ammessi"])
        got = total_cfu_for_rule(selected_courses, allowed)
        need = float(rule["CFU_richiesti"])
        missing = max(0.0, need - got)
        results.append({
            "ID_regola": str(rule["ID_regola"]),
            "Tipo_regola": str(rule["Tipo_regola"]).upper(),
            "Descrizione": str(rule["Descrizione"]),
            "CFU richiesti": need,
            "CFU nel piano": got,
            "CFU mancanti": missing,
            "Esito": "Soddisfatto" if missing <= 0 else "Da completare",
            "SSD_ammessi": str(rule["SSD_ammessi"]),
            "Note": str(rule.get("Note_ambito", "")),
        })
    return pd.DataFrame(results)

def suggestions(courses, results, selected_codes):
    # Simple suggestions only: list courses whose SSD can contribute to at least one unmet rule.
    # This is not a combinatorial/optimal plan solver.
    unmet = results[results["CFU mancanti"] > 0]
    rows = []
    for _, course in courses.iterrows():
        code = str(course["Codice_insegnamento"])
        if code in selected_codes:
            continue
        matched = []
        for _, req in unmet.iterrows():
            if course_matches_ssd(course["SSD"], split_ssd(req["SSD_ammessi"])):
                matched.append(str(req["Descrizione"]))
        if matched:
            rows.append({
                "Nome corso": course["Nome_corso"],
                "CFU": int(course["CFU"]) if float(course["CFU"]).is_integer() else course["CFU"],
                "SSD": course["SSD"],
                "Corso di laurea": course.get("Corso_di_laurea", ""),
                "Può contribuire a": "; ".join(matched[:3]),
                "Codice": code,
            })
    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows)
    return out.sort_values(["CFU", "Nome corso"], ascending=[True, True])

st.title("CheckMySSD")
st.caption("ATTENZIONE: La verifica è solo dimostrativa. Non sostituisce una verifica ufficiale")

if not COURSES_FILE.exists() or not RULES_FILE.exists():
    st.error("Non trovo i file Excel richiesti. Metti corsi_list.xlsx e requisiti_ministero.xlsx nella stessa cartella di app.py.")
    st.stop()

try:
    courses = load_courses()
    classes, rules, profiles = load_rules()
except Exception as exc:
    st.error(f"Errore nella lettura dei file Excel: {exc}")
    st.stop()

if "selected_courses" not in st.session_state:
    st.session_state.selected_courses = []
if "verified_result" not in st.session_state:
    st.session_state.verified_result = None
if "verified_class" not in st.session_state:
    st.session_state.verified_class = None
if "verified_profile" not in st.session_state:
    st.session_state.verified_profile = None
if "dirty" not in st.session_state:
    st.session_state.dirty = True

class_rows = classes[classes["Codice_classe"].astype(str).str.strip() != ""]
class_options = {
    f'{row["Codice_classe"]} — {row["Denominazione"]}': str(row["Codice_classe"])
    for _, row in class_rows.iterrows()
}
if not class_options:
    st.warning("Il foglio Classi del file requisiti_ministero.xlsx non contiene classi.")
    st.stop()

labels = list(class_options.keys())
default_label = st.selectbox("Classe di concorso", labels, key="class_label")
class_code = class_options[default_label]


def profile_options_all():
    """Profili offerti all'utente, uguali per tutte le classi: {etichetta: codice}.
    Un profilo compare se ha almeno una regola attiva in una qualunque classe; STD per primo."""
    active = set(rules.loc[rules["Attiva"] == "SI", "Profilo"])
    options = {}
    for pcode in sorted(active, key=lambda c: (c != "STD", c)):
        rows = profiles[profiles["Profilo"] == pcode]
        label = str(rows.iloc[0]["Etichetta"]).strip() if not rows.empty else ""
        options[label or pcode] = pcode
    return options


profile_options = profile_options_all()
profile_code = next(iter(profile_options.values()), "STD")
profile_label = next(iter(profile_options.keys()), "")
if len(profile_options) > 1:
    # Chiave fissa: la scelta resta valida cambiando classe di concorso.
    profile_label = st.radio(
        "Laurea magistrale di provenienza",
        list(profile_options.keys()),
        key="profile_label",
        horizontal=True,
        help="La scelta determina quali requisiti CFU/SSD vengono applicati alla classe selezionata.",
    )
    profile_code = profile_options[profile_label]
    desc_rows = profiles[(profiles["Codice_classe"] == class_code) & (profiles["Profilo"] == profile_code)]
    if not desc_rows.empty and str(desc_rows.iloc[0]["Descrizione"]).strip():
        st.caption(str(desc_rows.iloc[0]["Descrizione"]))
    has_rules = not rules[
        (rules["Codice_classe"].astype(str).str.strip() == class_code)
        & (rules["Profilo"] == profile_code)
        & (rules["Attiva"] == "SI")
    ].empty
    if not has_rules:
        st.warning("Per questa classe non sono ancora presenti regole per il profilo scelto.")

if st.session_state.verified_class != class_code or st.session_state.verified_profile != profile_code:
    st.session_state.verified_result = None
    st.session_state.dirty = True

st.subheader("Aggiungi esami al piano")
# La selectbox nativa è ricercabile: i suggerimenti si filtrano mentre si digita.
course_labels = {
    f'{r["Nome_corso"]} · {int(r["CFU"]) if float(r["CFU"]).is_integer() else r["CFU"]} CFU · {r["SSD"]} · {r.get("Corso_di_laurea", "")}': str(r["Codice_insegnamento"])
    for _, r in courses.iterrows()
}
selected_label = st.selectbox(
    "Cerca un insegnamento",
    options=list(course_labels.keys()),
    index=None,
    placeholder="Digita il nome del corso, il codice o l'SSD…",
    help="Inizia a digitare: l'elenco dei corsi si filtrerà automaticamente.",
    key="course_suggestion",
)

if selected_label and st.button("Aggiungi corso selezionato", type="primary"):
    code = course_labels[selected_label]
    existing = {x["Codice_insegnamento"] for x in st.session_state.selected_courses}
    if code in existing:
        st.info("Questo insegnamento è già nella lista.")
    else:
        row = courses[courses["Codice_insegnamento"].astype(str) == code].iloc[0]
        st.session_state.selected_courses.append({
            "Codice_insegnamento": code,
            "Nome_corso": str(row["Nome_corso"]),
            "CFU": float(row["CFU"]),
            "SSD": str(row["SSD"]),
            "Corso_di_laurea": str(row.get("Corso_di_laurea", "")),
            "Sostenuto": False,
        })
        st.session_state.verified_result = None
        st.session_state.dirty = True
        st.rerun()

if st.session_state.selected_courses:
    st.subheader("Esami inseriti")
    for i, course in enumerate(list(st.session_state.selected_courses)):
        c1, c2, c3, c4 = st.columns([5, 1, 2, 1])
        c1.write(f'**{course["Nome_corso"]}**')
        c1.caption(f'{course["CFU"]:g} CFU · {course["SSD"]} · {course["Corso_di_laurea"]}')
        status_label = "🟢 Sostenuto" if course["Sostenuto"] else "Pianificato"
        c2.write(status_label)
        if c3.button("Segna come sostenuto" if not course["Sostenuto"] else "↩ Pianificato", key=f'toggle_{course["Codice_insegnamento"]}'):
            for item in st.session_state.selected_courses:
                if item["Codice_insegnamento"] == course["Codice_insegnamento"]:
                    item["Sostenuto"] = not item["Sostenuto"]
            st.session_state.verified_result = None
            st.session_state.dirty = True
            st.rerun()
        if c4.button("Rimuovi", key=f'remove_{course["Codice_insegnamento"]}'):
            st.session_state.selected_courses = [x for x in st.session_state.selected_courses if x["Codice_insegnamento"] != course["Codice_insegnamento"]]
            st.session_state.verified_result = None
            st.session_state.dirty = True
            st.rerun()
else:
    st.info("Aggiungi gli esami che vuoi includere nel piano. Possono essere tutti pianificati: la verifica considera sostenuti + pianificati.")

st.divider()
if st.button("Verifica requisiti", type="primary", use_container_width=True):
    active_rules = rules[
        (rules["Codice_classe"].astype(str).str.strip() == class_code)
        & (rules["Profilo"] == profile_code)
        & (rules["Attiva"] == "SI")
    ]
    if active_rules.empty:
        st.error("Non ci sono regole attive per questa classe e questo profilo nel foglio Requisiti.")
        st.session_state.verified_result = None
    else:
        st.session_state.verified_result = assess(st.session_state.selected_courses, active_rules)
        st.session_state.verified_class = class_code
        st.session_state.verified_profile = profile_code
        st.session_state.dirty = False

if st.session_state.dirty and st.session_state.verified_result is not None:
    st.warning("Il piano è cambiato dopo l'ultima verifica. Premi di nuovo «Verifica requisiti» per aggiornare i risultati.")

if st.session_state.verified_result is not None and not st.session_state.dirty:
    result = st.session_state.verified_result
    st.subheader(f"Risultato — {class_code}")
    if len(profile_options) > 1:
        st.caption(f"Requisiti applicati: {profile_label}")
    total_rules = len(result)
    satisfied = int((result["CFU mancanti"] <= 0).sum())
    r1, r2 = st.columns(2)
    r1.metric("Vincoli soddisfatti", f"{satisfied}/{total_rules}")
    r2.metric("Vincoli da completare", str(total_rules - satisfied))
    for _, req in result.iterrows():
        need = float(req["CFU richiesti"])
        got = float(req["CFU nel piano"])
        missing = float(req["CFU mancanti"])
        st.write(f'**{req["Descrizione"]}**')
        st.caption(f'{got:g}/{need:g} CFU verificati · ' + ("Soddisfatto" if missing <= 0 else f"Mancano {missing:g} CFU"))
        st.progress(1.0 if need <= 0 else min(1.0, got / need))
        st.divider()
    st.subheader("Corsi del catalogo che possono contribuire")
    selected_codes = {x["Codice_insegnamento"] for x in st.session_state.selected_courses}
    suggested = suggestions(courses, result, selected_codes)
    if suggested.empty:
        st.write("Non sono stati trovati corsi non selezionati che corrispondano ai vincoli ancora scoperti.")
    else:
        st.dataframe(suggested.drop(columns=["Codice"]), use_container_width=True, hide_index=True)
    with st.expander("Dettaglio regole e SSD ammessi"):
        st.dataframe(result[["ID_regola", "Tipo_regola", "Descrizione", "CFU richiesti", "CFU nel piano", "CFU mancanti", "SSD_ammessi", "Note"]], use_container_width=True, hide_index=True)

with st.expander("Avvertenza normativa"):
    st.warning(
        "Questa versione verifica la copertura CFU/SSD secondo le righe attive in requisiti_ministero.xlsx. "
        "Non verifica se il titolo di laurea è valido per l'accesso, le eccezioni per specifici titoli o le disposizioni transitorie. "
        "Dove la classe prevede requisiti diversi per tipo di laurea (filologia e altre magistrali oppure linguistica), "
        "vengono applicati quelli del profilo scelto dall'utente: l'app non ne verifica l'effettiva corrispondenza con il titolo posseduto. "
        "I dati Excel sono una bozza dimostrativa da controllare prima di qualsiasi uso decisionale."
    )
    st.markdown(
        "- In questo spazio verranno inseriti i link alle tabelle ministeriali aggiornate\n"
        "- Tabelle ministeriali e informazioni utili"
    )

#-------------------------------------
    
st.markdown("---")

st.markdown(
    """
    <div style="text-align: center; color: gray; font-size: 13px;">
        Ideato e sviluppato da Davide Baglieri<br>
        Gestione e aggiornamento: TutorJunior DISLL
    </div>
    """,
    unsafe_allow_html=True
)
