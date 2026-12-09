"""Rule-based classification of posts: ad/spam vs security report vs other,
plus attack type, actor and casualty counts. Stdlib only."""
import re

AD_PATTERNS = [
    r"t\.me/\+", r"sportybet", r"\bodds\b", r"betting", r"\bbet9ja\b", r"1xbet",
    r"leak(ed)? video", r"full video", r"xxx", r"\$ex\b", r"\bf[c\*]?k", r"🔞",
    r"subscribe", r"youtu\.?be", r"join (now|here|my|our)", r"click (here|on the link)",
    r"booking code", r"\bcode\b.*\bwin", r"onlyfans", r"hookup", r"giveaway",
    r"crypto", r"forex", r"investment", r"loan app",
]
AD_RE = re.compile("|".join(AD_PATTERNS), re.I)
# Always an ad, even if it name-drops bandits (invite links, porn bait)
HARD_AD_RE = re.compile(r"t\.me/\+|🔞|🍑|💦|xxx|\bf[c\*]?u?c?k(ed|ing)?\b|\$ex\b|leak(ed)? video|watch (it )?here|join here", re.I)

SECURITY_TERMS = {
    "attack": r"attack|invad|raid|storm(ed)?|ambush|overran|siege",
    "killing": r"kill|murder|slaughter|massacre|behead|dead\b|died|lost their lives|corpse|bod(y|ies)",
    "kidnapping": r"kidnap|abduct|hostage|ransom|captive|whisked away",
    "bombing": r"bomb|\bied\b|explosi|blast|suicide bomber",
    "arson": r"burn(t|ed|ing)? (down )?(houses|village|homes|church|mosque|market)|set ablaze|razed",
    "gunfire": r"gun ?men|gunshot|open(ed)? fire|sporadic shoot",
    "displacement": r"fle(e|d|eing)|displac|escap|deserted|crossing the river",
    "military_op": r"troops|operation [a-z]+|neutrali[sz]ed|airstrike|air ?force|army|soldiers|military",
    "cattle_rustling": r"rustl|cattle|cows were",
}
ACTORS = {
    "bandits": r"bandit|kachalla|turji|bello turji|dogo gide|yan ?bindiga",
    "boko_haram_iswap": r"boko ?haram|iswap|jas\b|shekau|isis|islamic state",
    "lakurawa": r"lakurawa",
    "herders": r"herdsm[ae]n|fulani (militia|herders|terrorists)|herders",
    "gunmen": r"gun ?men|unknown gunmen",
    "terrorists": r"terroris|jihad",
    "ansaru": r"ansaru",
}
CONTEXT = r"bandit|terroris|boko|iswap|lakurawa|herdsm|gun ?men|village|community|lga|local government|state\b|troops|kidnap|attack"

SEC_RE = {k: re.compile(v, re.I) for k, v in SECURITY_TERMS.items()}
ACT_RE = {k: re.compile(v, re.I) for k, v in ACTORS.items()}
CTX_RE = re.compile(CONTEXT, re.I)
# Violence that is not part of the bandit/insurgent conflict (unless an armed group is named)
NON_CONFLICT_RE = re.compile(r"protest|road accident|crash|fire outbreak|land dispute|domestic|husband|wife|"
                             r"boyfriend|girlfriend|pension|election|strike action|cultists?|yahoo", re.I)

NUMWORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
            "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100, "dozens": 24,
            "several": None, "many": None}
NUM = r"(\d{1,4}|" + "|".join(NUMWORDS) + r")"
KILLED_RE = re.compile(NUM + r"\+?\s+(?:\w+\s+){0,3}?(?:people\s+|persons?\s+|villagers\s+|farmers\s+|worshippers\s+|soldiers\s+)?(?:were\s+|have been\s+|are\s+)?(?:killed|dead|murdered|slaughtered|lost their lives|confirmed dead|massacred)", re.I)
KIDNAP_RE = re.compile(NUM + r"\+?\s+(?:\w+\s+){0,3}?(?:were\s+|have been\s+)?(?:kidnapped|abducted|taken hostage)", re.I)
# more ways reports state numbers: "over 30 people, including soldiers, were killed", "killing two farmers",
# "a teacher was killed", "abducted 15 worshippers"
KILLED_LOOSE_RE = re.compile(NUM + r"\+?\s+(?:people|persons|villagers|farmers|worshippers|soldiers|residents|travellers|travelers)\b"
                             r"(?:[\w,]*\s+){0,6}?(?:were\s+|have been\s+)(?:killed|murdered|slaughtered|massacred|shot dead)", re.I)
KILLING_N_RE = re.compile(r"\b(?:killing|killed|murdering|murdered|slaughtering|massacring)\s+(?:at least\s+|over\s+|about\s+|more than\s+)?" + NUM + r"\b(?![/:\d]|\.\d)", re.I)
ONE_KILLED_RE = re.compile(r"\b(?:a|one)\s+(?:\w+\s+){0,2}?(?:was|has been)\s+(?:killed|murdered|shot dead|beheaded)", re.I)
KIDNAP_N_RE = re.compile(r"\b(?:kidnapping|kidnapped|abducting|abducted)\s+(?:at least\s+|over\s+|about\s+|more than\s+)?" + NUM + r"\b(?![/:\d]|\.\d)", re.I)


def _num(tok):
    tok = tok.lower()
    if tok.isdigit():
        return int(tok)
    return NUMWORDS.get(tok)


def normalize(text):
    """Undo common filter-dodging spellings: k!lled, t£rr0rist, Bandìtş."""
    import unicodedata
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"(?<=[a-z])[!1](?=[a-z])", "i", re.sub(r"(?<=[a-z])0(?=[a-z])", "o", t.replace("£", "e"), flags=re.I), flags=re.I)


def classify(text):
    """Return dict(category, types, actors, killed, kidnapped)."""
    t = normalize(text)
    if not t.strip():
        return {"category": "empty", "types": [], "actors": [], "killed": None, "kidnapped": None}
    if HARD_AD_RE.search(t) or (AD_RE.search(t) and not re.search(r"bandit|terroris|boko|kidnap", t, re.I)):
        return {"category": "ad", "types": [], "actors": [], "killed": None, "kidnapped": None}
    types = [k for k, r in SEC_RE.items() if r.search(t)]
    actors = [k for k, r in ACT_RE.items() if r.search(t)]
    if NON_CONFLICT_RE.search(t) and not [a for a in actors if a != "gunmen"]:
        return {"category": "other", "types": types, "actors": actors, "killed": None, "kidnapped": None}
    strong = actors or any(x in types for x in ("kidnapping", "bombing", "arson", "attack", "gunfire"))
    if strong or (types and CTX_RE.search(t)):
        cat = "security"
    else:
        cat = "other"
    killed = kidnapped = None
    for rx in (KILLED_RE, KILLED_LOOSE_RE, KILLING_N_RE):
        m = rx.search(t)
        if m and _num(m.group(1)):
            killed = _num(m.group(1))
            break
    if killed is None and ONE_KILLED_RE.search(t):
        killed = 1
    for rx in (KIDNAP_RE, KIDNAP_N_RE):
        m = rx.search(t)
        if m and _num(m.group(1)):
            kidnapped = _num(m.group(1))
            break
    return {"category": cat, "types": types, "actors": actors, "killed": killed, "kidnapped": kidnapped}


def primary_type(c):
    order = ["bombing", "kidnapping", "killing", "attack", "arson", "gunfire",
             "cattle_rustling", "displacement", "military_op"]
    for o in order:
        if o in c["types"]:
            return o
    return "report"
