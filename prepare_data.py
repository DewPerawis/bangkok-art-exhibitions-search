import pandas as pd
import datetime as dt
import json
import re

from rapidfuzz import process, fuzz
from pythainlp.tokenize import word_tokenize

# -----------------------------
# 1) Load CSV
# -----------------------------
df = pd.read_csv("data.csv")

# -----------------------------
# Utility: Convert NaN → None (safe for JSON)
# -----------------------------
def to_json_safe(val):
    if val is None:
        return None
    if isinstance(val, (list, tuple, dict)):
        return val
    try:
        if pd.isna(val):
            return None
    except (TypeError, ValueError):
        return val
    return val

# -----------------------------
# 2) Text Cleaning & Tokenization (EN / TH)
# -----------------------------
def clean_text(text):
    """
    ทำความสะอาดข้อความเบื้องต้น:
    - แปลงเป็น string
    - แปลงเป็นตัวพิมพ์เล็ก (lowercase)
    - ลบ tag/ข้อความในเครื่องหมาย < > เช่น <Red Chair>
    - ตัดช่องว่างซ้ำให้เหลือช่องว่างเดียว
    """
    if pd.isna(text):
        return ""
    text = str(text)

    text = text.lower()
    text = re.sub(r"<[^>]+>", " ", text)     # remove HTML-like tags
    text = re.sub(r"\s+", " ", text).strip() # collapse whitespace
    return text


def en_tokenize(text):
    """
    tokenize อังกฤษด้วย regex [a-z0-9]+
    """
    text = clean_text(text)
    if not text:
        return ""
    tokens = re.findall(r"[a-z0-9]+", text)
    return " ".join(tokens)

def th_tokenize(text):
    """
    tokenize ภาษาไทยด้วย PyThaiNLP (newmm)
    """
    if pd.isna(text):
        return ""
    text = clean_text(text)
    if not text:
        return ""
    words = word_tokenize(text, engine="newmm")
    return " ".join([w for w in words if w.strip()])


# -----------------------------
# 3) Construct ISO Datetime String
# -----------------------------
MONTH_MAP = {
    "January": 1, "February": 2, "March": 3, "April": 4, "May": 5, "June": 6,
    "July": 7, "August": 8, "September": 9, "October": 10, "November": 11, "December": 12,
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "Jun": 6, "Jul": 7, "Aug": 8,
    "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}


def make_datetime(row, prefix: str):
    day = row.get(f"{prefix}_date")
    month = row.get(f"{prefix}_month")
    year = row.get(f"{prefix}_year")
    time_str = row.get(f"{prefix}_time")

    if pd.isna(day) or pd.isna(month) or pd.isna(year):
        return None

    # day
    try:
        day = int(day)
    except:
        return None

    # month → string → map → number
    month_str = str(month).strip()
    month_num = MONTH_MAP.get(month_str, None)
    if month_num is None:
        try:
            month_num = int(month_str)
        except:
            return None

    # year
    try:
        year = int(year)
    except:
        return None

    # time
    hour = 0
    minute = 0
    if isinstance(time_str, str) and ":" in time_str:
        try:
            parts = time_str.split(":")
            hour = int(parts[0])
            minute = int(parts[1])
        except:
            pass

    # generate datetime
    try:
        dt_obj = dt.datetime(year, month_num, day, hour, minute)
        return dt_obj.isoformat()
    except:
        return None


df["start_datetime"] = df.apply(lambda r: make_datetime(r, "start"), axis=1)
df["end_datetime"] = df.apply(lambda r: make_datetime(r, "end"), axis=1)

# -----------------------------
# 4) Dictionary-based Venue Normalization (ENG + TH + fuzzy)
# -----------------------------

# VENUE_MAP = { canonical_name: [aliases...] }
VENUE_MAP = {

    # CANONICAL: RIVER CITY
    "river city bangkok": [
        "river city bangkok",
        "river city",
        "rcb",
        "rivercity bangkok",
        "rcb artery",
        "rcb galleria",
        "rcb photographers' gallery",
        "ริเวอร์ ซิตี้",
        "ริเวอร์ซิตี้",
        "ริเวอร์ ซิตี้ แบงค็อก",
        "ริเวอร์ซิตี้ แบงค็อก",
        "ริเวอร์ ซิตี้ กรุงเทพฯ",
        "ริเวอร์ซิตี้ กรุงเทพฯ",
        "trend y gallery, fl.2, river city bangkok",
        "m galleria by mangosteems arts and learning center ชั้น 3 river city bangkok",
        "m galleria 2, mangosteems arts and learning center ชั้น 3 river city bangkok",
        "ละลานตา @ ริเวอร์ ซิตี้ แบงค็อก",
        "ลาลานตา @ ริเวอร์ ซิตี้ แบงค็อก",
        "trend y gallery ชั้น 2 ริเวอร์ ซิตี้ แบงค็อก",
        "the gallery shop ชั้น 1 ริเวอร์ ซิตี้ แบงค็อก",
    ],

    # CANONICAL: BACC
    "bangkok art and culture centre": [
        "bangkok art and culture centre",
        "bangkok art & culture centre",
        "bangkok art culture center",
        "bacc",
        "bacc pop-up, people’s gallery",
        "bangkok art and culture centre (bacc)",
        "people’s gallery (bangkok art & culture centre)",
        "people’s gallery, bangkok art and culture centre",
        "หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "หอศิลปกรุงเทพฯ",
        "ผนังโค้ง ชั้น 3 หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "ห้องนิทรรศการหลัก ชั้น 7 หอศิลปกรุงเทพฯ",
        "ห้องนิทรรศการหลัก ชั้น 8 หอศิลปวัฒนธรรมกรุงเทพมหานคร",
        "ห้องนิทรรศการหลัก ชั้น 8 หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "ห้องนิทรรศการหลัก ชั้น 9 หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "พีเพิลส์แกลเลอรี ห้อง p1 ชั้น 2 หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "พีเพิลส์แกลเลอรี ห้อง p2 ชั้น 2 หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "พีเพิลส์แกลเลอรี ห้อง p3 ชั้น 2 หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "พีเพิลส์แกลเลอรี ห้อง p1-p2 ชั้น 2 bacc หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "พีเพิลส์แกลเลอรี ห้อง p2 ชั้น 2 bacc หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "พีเพิลส์แกลเลอรี ห้อง p3 ชั้น 2 bacc หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "ชั้น 1 และชั้น l หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
        "สตูดิโอ ชั้น 4 หอศิลปวัฒนธรรมแห่งกรุงเทพมหานคร",
    ],

    # CANONICAL: ICONSIAM
    "iconsiam": [
        "iconsiam",
        "icon siam",
        "icon-siam",
        "iconsiam attraction hall fl.6",
        "iconsiam attraction hall ชั้น 6",
        "icon art & culture space ชั้น 8, iconsiam",
        "icon art & culture space ชั้น 8",
        "icon art & culture space",
        "สุราลัย ฮอลล์ ชั้น 7 ไอคอนสยาม",
        "ริเวอร์ พาร์ค ชั้น g ไอคอนสยาม",
        "ริเวอร์ พาร์ค, iconsiam",
        "ไอคอนสยาม",
        "icon art & culture space ชั้น 8, iconsiam",
    ],

    # CANONICAL: 6060 ARTS SPACE
    "6060 arts space": [
        "6060 arts space",
        "6060 arts space (white building)",
        "6060 arts space (ตึกขาว)",
        "6060 arts space (ตึกดำ ตึกขาว)",
        "ณ 6060 arts space (ตึกดำ ตึกขาว)",
    ],

    # CANONICAL: NUMBER 1 GALLERY
    "number 1 gallery": [
        "number 1 gallery",
        "number 1 gallery (duplicate listing)",
        "number 1 gallery (generic listing)",
        "number 1 gallery, silom 21",
        "number1gallery",
        "number1gallery at silom21",
        "นัมเบอร์วันแกลเลอรี่",
        "นัมเบอร์วันแกลเลอรี่ ริเวอร์ ซิตี้ แบงค็อก",
    ],

    # CANONICAL: TCDC BANGKOK
    "tcdc bangkok": [
        "tcdc bangkok",
        "tcdc bangkok (rear building)",
        "tcdc bangkok, creative space",
        "tcdc bangkok, material & design innovation center (mdic), rear building",
        "tcdc commons visual arts, mmad at munmun srinakarin",
        "tcdc กรุงเทพฯ",
        "tcdc กรุงเทพฯ creative space ชั้น 5",
        "tcdc กรุงเทพฯ creative space",
        "tcdc กรุงเทพฯ gallery ชั้น 1",
        "tcdc กรุงเทพฯ ชั้น 1 front lobby",
        "tcdc กรุงเทพฯ ชั้น 1 gallery",
        "tcdc กรุงเทพฯ ห้อง gallery ชั้น 1",
        "แกลลอรี ชั้น 1 (อาคารส่วนหลัง) tcdc กรุงเทพฯ",
        "creative space ชั้น 5 tcdc กรุงเทพฯ",
    ],

    # CANONICAL: MMAD MUNMUN SRINAKARIN
    "mmad at munmun srinakarin": [
        "mmad at munmun srinakarin",
        "mmad at munmun srinakarin, seacon square srinakarin",
        "mmad, munmun srinakarin",
        "munmun srinakarin",
        "แมด, มันมัน ศรีนครินทร์",
        "มันมัน ศรีนครินทร์",
        "ชั้น 1 มันมัน ศรีนครินทร์",
        "ชั้น 1 มันมัน ศรีนครินทร์ - ห้างสรรพศิลป์คราฟท์",
        "ชั้น 1 munmun srinakarin",
        "the step 1 แมด, มันมัน ศรีนครินทร์",
        "the step 2, mmad campus 2nd fl., mmad at munmun srinakarin",
        "the step 3 แมด, มันมัน ศรีนครินทร์",
        "people’s gallery p3 3rd fl., mmad at munmun srinakarin",
        "hop photo gallery, 2nd fl., mmad at munmun srinakarin",
        "m galleria by mangosteems arts and learning center ชั้น 3 river city bangkok",  # ยัง mapping ไป river city / แต่โดยรวม themed mmad
    ],

    # CANONICAL: MUSEUM SIAM
    "museum siam": [
        "museum siam",
        "museum siam (mrt sanam chai station)",
        "มิวเซียมสยาม",
        "มิวเซียมสยาม (museum siam) mrt สนามไชย",
        "ห้องนิทรรศการหมุนเวียน 1-3 มิวเซียมสยาม",
    ],

    # CANONICAL: MOCA BANGKOK
    "moca bangkok": [
        "moca bangkok",
        "museum of contemporary art (moca bangkok)",
        "พิพิธภัณฑ์ศิลปะไทยร่วมสมัย moca bangkok",
        "ห้องนิทรรศการหมุนเวียน ชั้น g, moca bangkok",
        "four seasons art space by moca bangkok",
    ],

    # CANONICAL: LALANTA FINE ART
    "lalanta fine art": [
        "lalanta fine art",
        "lalantha fine art",
        "lalantha fine art (duplicate listing)",
        "ละลานตา ไฟน์อาร์ต",
        "ละลานตา @ ริเวอร์ ซิตี้ แบงค็อก",
    ],

    # CANONICAL: CENTRAL CHIDLOM
    "central chidlom": [
        "central chidlom",
        "residence space, central chidlom",
        "ชั้น 2 โซน the event hall เซ็นทรัลชิดลม",
        "เรสซิเด้นซ์ สเปซ ชั้น 1 ห้างเซ็นทรัลชิดลม",
    ],

    # CANONICAL: CENTRAL WORLD
    "centralworld": [
        "centralworld",
        "central world",
        "central: the original store",
        "dazzle zone @centralworld fl.1",
        "บริเวณลานลิฟท์แก้ว centralworld ชั้น 1",
    ],

    # CANONICAL: SIAM PARAGON
    "siam paragon": [
        "siam paragon",
        "sea life bangkok (siam paragon)",
        "ซีไลฟ์ แบงคอก, ชั้น b1-b2, สยามพารากอน",
        "แฟชั่น แกลเลอรี่ ชั้น 1 สยามพารากอน",
    ],

    # CANONICAL: SEACON SQUARE (MMAD)
    "seacon square": [
        "seacon square",
        "mmad at munmun srinakarin, seacon square srinakarin",
    ],

    # CANONICAL: SAMYAN MITRTOWN
    "samyan mitrtown": [
        "samyan mitrtown",
        "ลานโปรโมชั่น ชั้น 3 ศูนย์การค้าสามย่านมิตรทาวน์",
        "ชั้น g สามย่านมิตรทาวน์ กรุงเทพมหานคร",
    ],

    # CANONICAL: PLAY ART HOUSE
    "play art house": [
        "play art house",
        "ณ play art house",
        "noble play, bangkok (bts phloen chit)",
        "noble play / bts เพลินจิต, กรุงเทพฯ",
    ],

    # CANONICAL: SILPAKORN ART GALLERY
    "silpakorn university art gallery": [
        "silpakorn university art gallery (wang tha phra)",
        "หอศิลป์มหาวิทยาลัยศิลปากร (วังท่าพระ)",
    ],

    # CANONICAL: WEST EDEN GALLERY
    "west eden gallery": [
        "west eden gallery",
        "ณ west eden gallery",
    ],

    # CANONICAL: PALETTE ARTSPACE
    "palette artspace": [
        "palette artspace",
        "ณ palette artspace ชั้น 2",
    ],

    # CANONICAL: ONE BANGKOK
    "one bangkok": [
        "one bangkok",
        "ณ one bangkok",
    ],

    # CANONICAL: JOYMAN GALLERY
    "joyman gallery": [
        "joyman gallery, bangkok",
        "joyman gallery",
    ],

    # CANONICAL: KICH GALLERY
    "kich gallery": [
        "kich gallery",
        "kichgallery",
        "kich gallery, ari space",
        "kich gallery ari space",
    ],

    # CANONICAL: GALLERY VER
    "gallery ver": [
        "gallery ver",
        "ณ gallery ver",
    ],

    # CANONICAL: WARIN LAB CONTEMPORARY
    "warin lab contemporary": [
        "warin lab contemporary",
        "วารินแล็บ คอนเท็มโพรารี",
    ],
}

# build alias → canonical map
ALIAS_TO_CANON = {}
for canon, aliases in VENUE_MAP.items():
    canon_norm = canon.strip().lower()
    ALIAS_TO_CANON[canon_norm] = canon_norm
    for a in aliases:
        ALIAS_TO_CANON[str(a).strip().lower()] = canon_norm


def normalize_venue_single(v: str) -> str:
    """
    แปลงชื่อสถานที่ (string เดียว) ให้เป็น canonical name
    1) exact match ใน ALIAS_TO_CANON → ใช้เลย
    2) fuzzy match ด้วย rapidfuzz
    3) ถ้าไม่แมตช์เลย → คืน v แบบ clean lower
    """
    if pd.isna(v):
        return ""
    v_norm = str(v).strip().lower()
    if not v_norm:
        return ""

    # exact
    if v_norm in ALIAS_TO_CANON:
        return ALIAS_TO_CANON[v_norm]

    # fuzzy
    choices = list(ALIAS_TO_CANON.keys())
    best = process.extractOne(
        v_norm,
        choices,
        scorer=fuzz.WRatio,
        score_cutoff=85
    )

    if best:
        match_str, score, _ = best
        return ALIAS_TO_CANON.get(match_str, v_norm)

    # fallback = cleaned original
    return v_norm


def normalize_venue_row(row):
    """
    รับทั้ง Venue (ENG) และ venue_th (TH)
    - พยายาม normalize จาก Venue ก่อน
    - ถ้าไม่ได้และมี venue_th → ลองจาก venue_th
    """
    v_en = row.get("Venue", None)
    v_th = row.get("venue_th", None)

    # Try English first
    if isinstance(v_en, str) and v_en.strip():
        norm_en = normalize_venue_single(v_en)
        return norm_en

    # Then Thai
    if isinstance(v_th, str) and v_th.strip():
        norm_th = normalize_venue_single(v_th)
        return norm_th

    return ""


# -----------------------------
# 5) # Apply venue normalization
# -----------------------------
if ("Venue" in df.columns) or ("venue_th" in df.columns):
    df["venue_normalized"] = df.apply(normalize_venue_row, axis=1)
else:
    df["venue_normalized"] = ""


# -----------------------------
# 6) EN Tokenization Fields
# -----------------------------
df["title_tok"] = df.get("title", "").fillna("").apply(en_tokenize)
df["desc_tok"] = df.get("description_text", "").fillna("").apply(en_tokenize)
df["venue_tok"] = df.get("Venue", "").fillna("").apply(en_tokenize)

# -----------------------------
# 7) search_text (EN summary)
# -----------------------------
df["search_text"] = (
    df["title_tok"] + " " + df["desc_tok"] + " " + df["venue_tok"]
).str.strip()

# -----------------------------
# 7.1) th_text (TH summary)
# -----------------------------
df["th_text"] = (
    df.get("title_th", "").fillna("").apply(th_tokenize)
    + " "
    + df.get("venue_th", "").fillna("").apply(th_tokenize)
    + " "
    + df.get("description_th", "").fillna("").apply(th_tokenize)
).str.strip()

# -----------------------------
# 8) Auto Tags from English Description
# -----------------------------
KEYWORDS = [
    "photography", "painting", "sculpture", "installation",
    "performance", "kids", "family", "free", "art", "design", "fashion",
]


def extract_tags(text):
    if pd.isna(text):
        return []
    t = str(text).lower()
    tags = [kw for kw in KEYWORDS if kw in t]
    return list(set(tags))


df["tags"] = df.get("description_text", "").apply(extract_tags)

# -----------------------------
# 9) Write NDJSON Bulk File for Elasticsearch
# -----------------------------
bulk_filename = "exhibitions_bulk.json"

with open(bulk_filename, "w", encoding="utf-8") as f:
    for idx, row in df.iterrows():
        
        # ES requires integer ID
        rid = row.get("id", None)
        try:
            rid_int = int(rid)
        except:
            continue

        # Bulk operation header
        action = {
            "index": {
                "_index": "exhibitions",
                "_id": rid_int
            }
        }

        # Document body
        doc = {
            "id": rid_int,
            "title": to_json_safe(row.get("title")),
            "title_th": to_json_safe(row.get("title_th")),
            "Venue": to_json_safe(row.get("Venue")),
            "venue_th": to_json_safe(row.get("venue_th")),
            "venue_normalized": to_json_safe(row.get("venue_normalized")),
            "Room": to_json_safe(row.get("Room")),
            "Floor": to_json_safe(row.get("Floor")),
            "start_datetime": to_json_safe(row.get("start_datetime")),
            "end_datetime": to_json_safe(row.get("end_datetime")),
            "description_text": to_json_safe(row.get("description_text")),
            "description_th": to_json_safe(row.get("description_th")),
            "search_text": to_json_safe(row.get("search_text")),
            "th_text": to_json_safe(row.get("th_text")),
            "tags": to_json_safe(row.get("tags")),
            "img_url": to_json_safe(row.get("img_url")),
            "img_alt": to_json_safe(row.get("img_alt")),
            "source_url": to_json_safe(row.get("source_url")),
        }

        # NDJSON: 1 action line + 1 doc line + newline
        f.write(json.dumps(action, ensure_ascii=False ) + "\n")
        f.write(json.dumps(doc, ensure_ascii=False) + "\n")

print("Created", bulk_filename)
