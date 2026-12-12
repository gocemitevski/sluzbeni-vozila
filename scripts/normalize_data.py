#!/usr/bin/env python3
"""
Normalize the workbook "analiza-za-sluzbeni-vozila.xlsx".

The script keeps the original file untouched and writes:

  * analiza-za-sluzbeni-vozila-normalized.xlsx
  * analiza-za-sluzbeni-vozila-tidy.csv
  * source-stats.json (row, duplicate and summary totals used by the UI)

Normalization rules
-------------------
* Unicode and whitespace clean-up (NBSP, tabs, duplicate spaces, smart quotes).
* Placeholder-only cells ("*", "/", "-", ".") become empty.
* Subject names are upper-cased, whitespace-normalized and the erroneous
  "ОД 2015 ДО МАЈ 20XX" suffix on the ESM rows is removed.
* Registration plates are upper-cased, Cyrillic look-alike letters are mapped
  to Latin and plates are formatted as XX-####-XX.
* Vehicle years are converted to integers (or left empty when invalid).
* Brand names are case-normalized; obvious misspellings are corrected.
* Numeric dates in function and legal-basis text use D.M.YYYY; common
  slash/comma separators and swapped US month/day dates are repaired.
* Abbreviation and punctuation spacing is repaired in function and legal-basis
  text (for example ``бр.02`` → ``бр. 02`` and ``сл.возило`` → ``сл. возило``).
* Yes/no fields are standardized to "да"/"не".
* Purely numeric amounts are stored as numbers.
* Exact duplicate records are removed from the tidy export.
* Registration plates stored in merged cells are filled down in the tidy export.
"""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

SCRIPT_DIR = Path(__file__).resolve().parent
APP_DIR = SCRIPT_DIR.parent
SOURCE_DIR = APP_DIR / "source-data"
SRC = SOURCE_DIR / "analiza-za-sluzbeni-vozila.xlsx"
OUT_XLSX = SOURCE_DIR / "analiza-za-sluzbeni-vozila-normalized.xlsx"
OUT_CSV = SOURCE_DIR / "analiza-za-sluzbeni-vozila-tidy.csv"
STATS_JSON = APP_DIR / "source-stats.json"

MAX_YEAR = date.today().year

PLACEHOLDERS = {"*", "/", "-", "—", "–", ".", "..", "?", "n/a", "N/A"}
DATE_LIKE_RE = re.compile(
    r"(?<!\d)(\d{1,2})\s*([/.,])\s*(\d{1,2})\s*([/.,])\s*(\d{4})(?!\d)"
)
CYR_TO_LAT = str.maketrans(
    {
        "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H",
        "О": "O", "Р": "P", "С": "C", "Т": "T", "У": "Y", "Х": "X",
        "Ѕ": "S", "Ј": "J", "І": "I",
        "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h",
        "о": "o", "р": "p", "с": "c", "т": "t", "у": "y", "х": "x",
        "ѕ": "s", "ј": "j",
    }
)
LAT_TO_CYR = str.maketrans(
    {
        "A": "А", "B": "В", "E": "Е", "K": "К", "M": "М", "H": "Н",
        "O": "О", "P": "Р", "C": "С", "T": "Т", "X": "Х", "Y": "У",
        "a": "а", "e": "е", "k": "к", "m": "м", "o": "о", "p": "р",
        "c": "с", "t": "т", "x": "х", "y": "у",
    }
)

BRAND_FIXES = {
    "skoda": "Škoda",
    "wolksvagen": "volkswagen",
    "hynday": "hyundai",
    "tojota": "toyota",
    "eskort": "escort",
    "benlli": "benelli",
    "фолцваген": "фолксваген",
    "волксваген": "фолксваген",
}
BRAND_ACRONYMS = {
    "HDI", "TDI", "GTI", "SDI", "TSI", "MPI", "CDI", "ABS", "AWD",
    "SUV", "II", "III", "4X4", "SB",
}

# Canonical vehicle names in the manufacturers' original Latin spelling.
# Keys are the values produced by normalize_brand before this final mapping.
BRAND_CANONICAL = {
    "Пежо 301": "Peugeot 301",
    "Фиат Линеа": "Fiat Linea",
    "Fiat Punto": "Fiat Punto",
    "Ford Mondeo": "Ford Mondeo",
    "Opel Insignia": "Opel Insignia",
    "Шкода Фелиција": "Škoda Felicia",
    "Пежо": "Peugeot",
    "Сеат Ибица": "Seat Ibiza",
    "Шкода": "Škoda",
    "Citroen": "Citroen",
    "Dacia Duster": "Dacia Duster",
    "Опел": "Opel",
    "Опел Астра": "Opel Astra",
    "Пежо Конфорд": "Peugeot Konford",
    "Цитроен Ц-Елисе": "Citroen C-Elysee",
    "Шкода Рапид": "Škoda Rapid",
    "Dacia Sandero": "Dacia Sandero",
    "Volkswagen Golf 4": "Volkswagen Golf IV",
    "Тојота": "Toyota",
    "Шевролет Спарк": "Chevrolet Spark",
    "Audi A4": "Audi A4",
    "Audi A6": "Audi A6",
    "Daihatsu": "Daihatsu",
    "Fiat": "Fiat",
    "Lada": "Lada",
    "Peugeot 208": "Peugeot 208",
    "Peugeot 508": "Peugeot 508",
    "Volkswagen Caddy": "Volkswagen Caddy",
    "Мазда 6": "Mazda 6",
    "Мопед Benelli": "Benelli",
    "Пежо Боксер": "Peugeot Boxer",
    "Рено 19": "Renault 19",
    "Фиат Брава": "Fiat Brava",
    "Фолксваген Туран": "Volkswagen Touran",
    "Форд Мондео": "Ford Mondeo",
    "Шкода Фабија": "Škoda Fabia",
    "Chevrolet": "Chevrolet",
    "Dacia Stepway": "Dacia Sandero Stepway",
    "Ford Escort": "Ford Escort",
    "Ford Fiesta": "Ford Fiesta",
    "Hyundai Getz": "Hyundai Getz",
    "Hyundai I 30": "Hyundai i30",
    "Lada Vaz 110": "Lada 110",
    "Lada Vaz 2110": "Lada 2110",
    "Nissan Terano": "Nissan Terrano",
    "Peugeot 206 1,9": "Peugeot 206 1.9",
    "Peugeot 307": "Peugeot 307",
    "Peugeot 307 1.4 HDI": "Peugeot 307 1.4 HDi",
    "Peugeot 607 2,0E": "Peugeot 607 2.0E",
    "Renault Megane Scenic": "Renault Megane Scenic",
    "Škoda Rapid": "Škoda Rapid",
    "Škoda Rapid SB": "Škoda Rapid Spaceback",
    "Toyota Yaris": "Toyota Yaris",
    "Volkswagen Passat": "Volkswagen Passat",
    "Голф 2": "Volkswagen Golf II",
    "Голф 4": "Volkswagen Golf IV",
    "Ланчиа Капа": "Lancia Kappa",
    "Мазда 3": "Mazda 3",
    "Опел Комбо": "Opel Combo",
    "Опел Омега": "Opel Omega",
    "Пежо 302": "Peugeot 301",
    "Сеат Алхамбра": "Seat Alhambra",
    "Сеат Мии": "Seat Mii",
}
BRAND_CANONICAL_VALUES = set(BRAND_CANONICAL.values())
USAGE_MAP = {
    "во работно време": "за работно време",
    "24/8": "24/7",
    "24/7 за службени потреби": "24/7",
    "24 часовно-од и до работа": "24/7",
    "за службени потреби": "за службени цели",
    "за службени потреби.": "за службени цели",
}

SUBJECT_TEXT_FIXES = {
    "ПОДДРШКА": "ПОДРШКА",
    "ПОТТИКНУВАЊЕ": "ПОТИКНУВАЊЕ",
}
SUBJECT_ALIASES = {
    "АГЕНЦИЈА ЗА ЕНЕРГЕТИКА": "АГЕНЦИЈА ЗА ЕНЕРГЕТИКА НА РЕПУБЛИКА СЕВЕРНА МАКЕДОНИЈА",
    "АГЕНЦИЈА ЗА КАТАСТАР": "АГЕНЦИЈА ЗА КАТАСТАР НА НЕДВИЖНОСТИ",
    "АД МЕПСО": "АД МЕПСО ВО ДРЖАВНА СОПСТВЕНОСТ",
}

# Manufacturer lookup is checked in this order.  Both scripts and common
# misspellings are included so that the derived manufacturer column is stable.
MANUFACTURERS = [
    ("volkswagen", "Volkswagen"), ("wolksvagen", "Volkswagen"),
    ("фолксваген", "Volkswagen"), ("фолцваген", "Volkswagen"),
    ("волксваген", "Volkswagen"),
    ("peugeot", "Peugeot"), ("пежо", "Peugeot"),
    ("fiat", "Fiat"), ("фиат", "Fiat"),
    ("ford", "Ford"), ("форд", "Ford"),
    ("opel", "Opel"), ("опел", "Opel"),
    ("skoda", "Škoda"), ("škoda", "Škoda"), ("шкода", "Škoda"),
    ("seat", "Seat"), ("сеат", "Seat"),
    ("dacia", "Dacia"), ("дачија", "Dacia"),
    ("citroen", "Citroen"), ("цитроен", "Citroen"),
    ("toyota", "Toyota"), ("tojota", "Toyota"), ("тојота", "Toyota"),
    ("chevrolet", "Chevrolet"), ("шевролет", "Chevrolet"),
    ("audi", "Audi"), ("ауди", "Audi"),
    ("lada", "Lada"), ("лада", "Lada"),
    ("mazda", "Mazda"), ("мазда", "Mazda"),
    ("renault", "Renault"), ("рено", "Renault"),
    ("hyundai", "Hyundai"), ("hynday", "Hyundai"),
    ("nissan", "Nissan"), ("нисан", "Nissan"),
    ("lancia", "Lancia"), ("ланчиа", "Lancia"),
    ("benelli", "Benelli"), ("benlli", "Benelli"),
    ("daihatsu", "Daihatsu"),
    ("golf", "Volkswagen"), ("голф", "Volkswagen"),
]

CHANGES: Counter[str] = Counter()
EXAMPLES: dict[str, list[tuple[str, str, object, object]]] = defaultdict(list)


def remember(rule: str, sheet: str, cell: str, old, new) -> None:
    """Record one normalization change for the report."""
    CHANGES[rule] += 1
    if len(EXAMPLES[rule]) < 8 and not any(
        previous_old == old and previous_new == new
        for _, _, previous_old, previous_new in EXAMPLES[rule]
    ):
        EXAMPLES[rule].append((sheet, cell, old, new))


def clean_text(value):
    """Normalize Unicode, whitespace and typographic punctuation."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value

    text = unicodedata.normalize("NFC", str(value))
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = text.replace("–", "-").replace("—", "-").replace("−", "-")
    text = (
        text.replace("“", '"').replace("”", '"').replace("„", '"')
        .replace("’", "'").replace("‘", "'")
    )
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    text = "\n".join(line for line in lines if line).strip()
    if not text:
        return None
    if text in PLACEHOLDERS:
        return None

    low = text.lower()
    if re.fullmatch(r"нема\s+подат(?:ок|оци|оц[ии])\.?", low):
        return "нема податок"
    return text


def normalize_subject(value):
    text = clean_text(value)
    if not isinstance(text, str):
        return text
    text = re.sub(r"\s+", " ", text)
    text = text.upper().replace("JП", "ЈП").replace("JП", "ЈП")
    # The ESM block was autofilled from "2019" to "2045"; the year range is
    # not a real attribute of each person.  Keep the organization name only.
    text = re.sub(r"\s+ОД\s+2015\s+ДО\s+МАЈ\s+\d{4}$", "", text)
    for old, new in SUBJECT_TEXT_FIXES.items():
        text = text.replace(old, new)
    return SUBJECT_ALIASES.get(text, text)


def normalize_plate(value):
    text = clean_text(value)
    if not isinstance(text, str):
        return text
    if "сите" in text.lower():
        return "сите возила"

    text = text.upper().translate(CYR_TO_LAT)
    text = re.sub(r"[.\s]", "", text).replace("_", "-")
    match = re.fullmatch(r"([A-Z]{2})-?(\d{2,4})-?([A-Z0-9]{2})", text)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"

    groups = [part for part in re.split(r"-+", text) if part]
    return "-".join(groups) if len(groups) == 3 else text


def normalize_year(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        year = int(value)
        return year if 1950 <= year <= MAX_YEAR else None
    text = clean_text(value)
    if text is None:
        return None
    match = re.search(r"(19\d{2}|20\d{2})", str(text))
    if not match:
        return None
    year = int(match.group(1))
    return year if 1950 <= year <= MAX_YEAR else None


def normalize_yes_no(value):
    text = clean_text(value)
    if text is None:
        return None
    low = str(text).lower().strip(" .")
    if low in {"да", "има", "yes", "1"}:
        return "да"
    if low in {"не", "нема", "no", "0"}:
        return "не"
    return text


def normalize_person(value):
    text = clean_text(value)
    if not isinstance(text, str):
        return text
    text = re.sub(r"\s*,\s*", ", ", text)
    return text.strip(" ,")


# Case-only variants that differ beyond the first letter. Keep the common
# sentence-case form instead of duplicating the same title in the UI.
FUNCTION_CANONICAL = {
    "заменик директор": "Заменик директор",
    "координатор на наплата на патарина": "Координатор на наплата на патарина",
}


def capitalize_first_letter(text):
    """Upper-case the first alphabetic character, preserving acronyms."""
    for index, char in enumerate(text):
        if char.isalpha():
            return f"{text[:index]}{char.upper()}{text[index + 1:]}"
    return text


def add_acting_dot(text):
    """Ensure the acting abbreviation has a dot after the д (в.д. / В.д.)."""
    return re.sub(r"(?i)\b(в)\.\s*(д)(?!\.)", r"\1.\2.", text)


REFERENCE_ABBREVIATIONS = (
    "бр", "сл", "год", "гр", "ул", "фин", "Уп", "Пред", "ген", "дир",
    "Рак", "тел", "ел", "Су",
)


def normalize_reference_spacing(text):
    """Repair spacing around common abbreviations and punctuation."""
    text = re.sub(r"(?<=[А-Яа-я])бр\.", " бр.", text, flags=re.I)
    for abbr in REFERENCE_ABBREVIATIONS:
        pattern = re.compile(
            rf"(?<![А-Яа-я]){re.escape(abbr)}\.(?=[А-Яа-яA-Za-z0-9])",
            re.I,
        )
        text = pattern.sub(lambda match: f"{match.group(0)[:-1]}. ", text)
    text = re.sub(r"(?<![А-Яа-я])бр(?=\d)", "бр. ", text, flags=re.I)
    text = re.sub(r"(?<=\d)(од|година|год)\b", r" \1", text, flags=re.I)
    text = re.sub(r"\s+([,;.])", r"\1", text)
    text = re.sub(r"([,;])(?=[А-Яа-яA-Za-z])", r"\1 ", text)
    return text


def normalize_numeric_dates(text):
    """Repair date-like numeric strings without touching already dotted dates.

    The source occasionally stores dates as ``1/26/2015``, ``06/11.2015``,
    ``01,07,2013`` or ``27.06,2017``.  All-dot dates (including the known
    source typo ``8.96.2015``) are left exactly as written.
    """
    def replace(match):
        first, sep1, second, sep2, year = match.groups()
        if sep1 == "." and sep2 == ".":
            return match.group(0)
        day, month = first, second
        if sep1 == "/" and int(first) <= 12 and int(second) > 12:
            day, month = second, first
        return f"{int(day):02d}.{int(month):02d}.{year}"

    return DATE_LIKE_RE.sub(replace, text)


def normalize_basis(value):
    text = clean_text(value)
    if not isinstance(text, str):
        return text
    return normalize_numeric_dates(add_acting_dot(normalize_reference_spacing(text)))


def normalize_function(value):
    text = clean_text(value)
    if not isinstance(text, str):
        return text
    text = normalize_reference_spacing(text)
    text = re.sub(r"\s+-\s+", " - ", text)
    text = text.strip(" ,")
    if not text:
        return text
    # Expand common abbreviations in job titles.
    text = add_acting_dot(text)
    text = normalize_numeric_dates(text)
    # Use sentence case for the acting abbreviation and lowercase the role
    # immediately after it (В.Д.Раководител -> В.д. раководител).
    text = re.sub(r"(?i)^\s*в\.\s*д\.\s*", "В.д. ", text)
    text = re.sub(
        r"(?i)^(в\.д\. )([А-Яа-яA-Za-z])",
        lambda match: f"{match.group(1)}{match.group(2).lower()}",
        text,
    )
    # One space after commas between role names, but not commas inside dates.
    text = re.sub(
        r"(?<=[А-Яа-яA-Za-z])\s*,\s*(?=[А-Яа-яA-Za-z])",
        ", ",
        text,
    )
    text = re.sub(r"(?i)\bсам\.\s*референт\b", "Самостоен референт", text)
    text = re.sub(r"(?i)\bинж\.\s*(?=[А-Яа-яA-Za-z])", "инженер ", text)
    text = re.sub(r"(?i)\bелекто\s+инженер\b", "Електоинженер", text)
    canonical = FUNCTION_CANONICAL.get(text.casefold())
    return canonical if canonical else capitalize_first_letter(text)


def normalize_usage(value):
    text = clean_text(value)
    if not isinstance(text, str):
        return text
    key = text.lower()
    if key in USAGE_MAP:
        return USAGE_MAP[key]
    return text


def normalize_brand(value):
    text = clean_text(value)
    if not isinstance(text, str):
        return text
    text = re.sub(r"\s+", " ", text)
    if text in BRAND_CANONICAL_VALUES:
        return text

    cyrillic = len(re.findall(r"[А-ШЅЈЉЊЌЏа-шѕјљњќџ]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    use_cyrillic = cyrillic >= latin

    words = []
    for word in text.split(" "):
        word_cyr = len(re.findall(r"[А-ШЅЈЉЊЌЏа-шѕјљњќџ]", word))
        word_lat = len(re.findall(r"[A-Za-z]", word))
        if word_cyr and word_lat:
            # Mixed-script word such as "Аudi" or "aстра": align it with the
            # dominant script of the whole value.
            word = word.translate(LAT_TO_CYR if use_cyrillic else CYR_TO_LAT)

        if word.upper() in BRAND_ACRONYMS:
            words.append(word.upper())
        elif re.fullmatch(r"[\d.,\-]+[A-Za-z]?", word):
            words.append(word.upper() if len(word) <= 2 else word)
        elif "-" in word:
            words.append(
                "-".join(
                    part[:1].upper() + part[1:].lower() if part else part
                    for part in word.split("-")
                )
            )
        else:
            words.append(word[:1].upper() + word[1:].lower())

    words = [BRAND_FIXES.get(word.lower(), word) for word in words]
    words = [word[:1].upper() + word[1:] for word in words]
    return BRAND_CANONICAL.get(" ".join(words), " ".join(words))


def normalize_limit(value):
    """Store bare amounts as numbers; keep amounts with units/descriptions."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value) if float(value).is_integer() else value
    text = clean_text(value)
    if not isinstance(text, str):
        return text
    if re.fullmatch(r"\d+", text):
        return int(text)
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", text):
        return int(text.replace(".", "").replace(",", ""))
    return text


def normalize_number(value):
    return normalize_limit(value)


def normalize_delivery_value(value):
    """Normalize the 'no data delivered' messages in the third sheet."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value) if float(value).is_integer() else value
    text = clean_text(value)
    if not isinstance(text, str):
        return text
    if re.fullmatch(r"\d+", text):
        return int(text)
    low = text.lower()
    if re.match(
        r"^(нема(?:ат)?\s+(?:достав|подат)|не се доставени податоци)", low
    ):
        return "нема доставени податоци"
    return text


def manufacturer_for(brand):
    if not isinstance(brand, str):
        return None
    low = brand.lower()
    for token, name in MANUFACTURERS:
        if re.search(r"(?<!\w)" + re.escape(token) + r"(?!\w)", low):
            return name
    return None


def split_brand_model(value):
    """Split a canonical brand label into manufacturer and model."""
    text = clean_text(value)
    if not isinstance(text, str):
        return None, None
    manufacturer = manufacturer_for(text)
    if not manufacturer:
        return text, None
    if text == manufacturer:
        return manufacturer, None
    if text.startswith(manufacturer + " "):
        model = text[len(manufacturer) + 1:].strip()
        return manufacturer, model or None
    model = text.replace(manufacturer, "", 1).strip()
    return manufacturer, model or None


def usage_category(value):
    if not isinstance(value, str):
        return None
    low = value.lower()
    if "24/7" in low or "24 часовно" in low:
        return "24/7"
    if "работно време" in low:
        return "работно време"
    if "од и до работа" in low:
        return "од и до работа"
    if "патен налог" in low or "по потреба" in low:
        return "по потреба"
    if "службени" in low:
        return "службени цели"
    return "друго"


def split_limit(value, subject=None):
    """Return (numeric value, unit, note) for the fuel-limit column.

    Bare numbers in the workbook are amounts in denars, except for the Real
    Estate Cadastre Agency, whose monthly limits are recorded in litres (the
    same column contains explicit "л" values for that agency).
    """
    bare_unit = "л" if subject == "АГЕНЦИЈА ЗА КАТАСТАР НА НЕДВИЖНОСТИ" else "ден"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value), bare_unit, None
    if not isinstance(value, str):
        return None, None, None
    text = value.strip()
    match = re.fullmatch(r"(\d+)\s*(л|л\.|литри|литар)?", text, re.I)
    if match:
        return int(match.group(1)), ("л" if match.group(2) else bare_unit), None
    match = re.fullmatch(r"(\d{1,3}(?:[.,]\d{3})+)\s*(л|л\.|литри|литар)?", text, re.I)
    if match:
        number = int(match.group(1).replace(".", "").replace(",", ""))
        return number, ("л" if match.group(2) else bare_unit), None
    return None, None, text


# ---------------------------------------------------------------------------
# Column metadata
# ---------------------------------------------------------------------------

MAIN_COLUMNS = [
    ("subject", "субјект", "Назив на субјектот (нормализиран со големи букви)"),
    ("brand", "марка", "Марка и модел на возилото"),
    ("year", "годиште", "Година на производство (број)"),
    ("plate", "регистрација", "Регистарска ознака во формат XX-1234-XX"),
    ("user", "корисник", "Име и презиме на корисникот/корисниците"),
    ("function", "функција", "Работна функција на корисникот"),
    ("usage", "начин на користење", "Начин/режим на користење на возилото"),
    ("basis", "основ за користење", "Правен основ за користење на возилото"),
    ("restrictions", "ограничувања во правилникот", "Дали има ограничувања во правилникот"),
    ("fuel_limit_raw", "решение за ограничување на потрошувачката", "Текст на решението/лимитот"),
    ("mileage_log", "евиденција за поминати км", "Дали се води евиденција за поминати километри"),
    ("travel_order", "патен налог", "Дали се издава патен налог"),
    ("approver", "кој го одобрува", "Одговорно лице за одобрување"),
    ("fuel_spend_raw", "потрошен износ за гориво", "Потрошен износ за гориво (текст/број)"),
    ("private_monthly_raw", "месечен износ за приватно користење", "Месечен износ за приватно користење на возилото"),
]

SUMMARY_COLUMNS = [
    ("subject", "субјект", "Назив на субјектот"),
    ("employees", "број на вработени", "Вкупен број на вработени"),
    ("official_vehicles", "број на службени возила", "Број на службени возила"),
    ("private_vehicles", "приватни возила", "Број/опис на приватни возила"),
    ("payment", "исплата", "Начин на исплата/надоместок"),
    ("employees_using", "вработени што користат службени возила", "Број на вработени што користат службени возила"),
    ("who_uses", "кои вработени користат службени возила", "Опис на вработените што користат службени возила"),
    ("vehicles_247", "возила што се користат 24/7", "Број на возила што се користат 24/7"),
    ("who_247", "кој користи 24/7", "Опис на корисниците на возилата 24/7"),
    ("basis", "основ за користење", "Правен основ за користење"),
    ("restrictions", "ограничувања во правилникот", "Дали има ограничувања во правилникот"),
    ("limit_decision", "решение за ограничување на потрошувачката", "Дали има решение за ограничување"),
    ("travel_order", "патен налог", "Дали се издава патен налог"),
    ("approver", "кој го одобрува", "Одговорно лице за одобрување"),
]

DELIVERY_COLUMNS = SUMMARY_COLUMNS


# ---------------------------------------------------------------------------
# Transformation
# ---------------------------------------------------------------------------


def transform_sheet(ws, funcs, rules, sheet_name):
    """Apply per-column functions while preserving formatting and comments."""
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell, MergedCell):
                continue
            func = funcs.get(cell.column)
            if func is None:
                continue
            old = cell.value
            if old is None:
                continue
            new = func(old)
            if new == old:
                continue

            if isinstance(old, str) and old.strip() in PLACEHOLDERS and new is None:
                rule = "Placeholder → празно"
            else:
                rule = rules.get(cell.column, "Текст")
            remember(rule, sheet_name, cell.coordinate, old, new)
            cell.value = new


def text_of(value):
    if value is None:
        return ""
    return str(value)


def compact(value, limit=70):
    text = text_of(value).replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def build_records(ws):
    """Build tidy records, filling plates that are stored in merged cells."""
    plate_blocks: list[tuple[int, int, str]] = []
    for merged in ws.merged_cells.ranges:
        if merged.min_col == 4 and merged.max_col == 4:
            plate = normalize_plate(ws.cell(merged.min_row, 4).value)
            if plate:
                plate_blocks.append((merged.min_row, merged.max_row, plate))

    records = []
    for row_number in range(2, ws.max_row + 1):
        values = [clean_text(ws.cell(row_number, col).value) for col in range(1, 16)]
        values[0] = normalize_subject(values[0])
        values[1] = normalize_brand(values[1])
        values[2] = normalize_year(values[2])
        values[3] = normalize_plate(values[3])
        values[4] = normalize_person(values[4])
        values[5] = normalize_function(values[5])
        values[6] = normalize_usage(values[6])
        values[7] = normalize_basis(values[7])
        values[9] = normalize_limit(values[9])
        values[10] = normalize_yes_no(values[10])
        values[11] = normalize_yes_no(values[11])
        values[13] = normalize_number(values[13])
        values[14] = normalize_number(values[14])

        for start, end, plate in plate_blocks:
            if start <= row_number <= end:
                values[3] = plate
                break

        if not any(values):
            continue
        records.append((row_number, values))
    return records, plate_blocks


def write_tidy(records, wb):
    ws = wb.create_sheet("TIDY")
    headers = [
        "source_row", "subject", "brand", "model", "year", "plate",
        "user", "function", "usage", "usage_category", "basis",
        "restrictions", "fuel_limit_raw", "fuel_limit_value",
        "fuel_limit_unit", "mileage_log", "travel_order", "approver",
        "fuel_spend_raw", "private_monthly_raw",
    ]
    ws.append(headers)

    for row_number, values in records:
        limit_value, limit_unit, limit_note = split_limit(values[9], values[0])
        brand, model = split_brand_model(values[1])
        ws.append(
            [
                row_number,
                values[0],
                brand,
                model,
                values[2],
                values[3],
                values[4],
                values[5],
                values[6],
                usage_category(values[6]),
                values[7],
                values[8],
                values[9],
                limit_value,
                limit_unit,
                values[10],
                values[11],
                values[12],
                values[13],
                values[14],
            ]
        )

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"

    widths = [10, 55, 24, 14, 9, 14, 30, 40, 30, 20, 45, 30, 22, 12, 10, 14, 12, 28, 22, 24]
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    return headers


def write_dictionary(wb, original_headers):
    ws = wb.create_sheet("РЕЧНИК")
    ws.append(["Лист", "Изворен наслов", "Ново поле / наслов", "Опис"])
    for sheet, cols, original in (
        ("CELOSNA TABELA", MAIN_COLUMNS, original_headers["CELOSNA TABELA"]),
        ("SUMIRANO", SUMMARY_COLUMNS, original_headers["SUMIRANO"]),
        ("NE DOSTAVILE PODATOCI", DELIVERY_COLUMNS, original_headers["NE DOSTAVILE PODATOCI"]),
    ):
        for (key, title, description), old in zip(cols, original):
            ws.append([sheet, old, title, f"{key}: {description}"])

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
    ws.freeze_panes = "A2"
    for idx, width in enumerate([22, 55, 42, 80], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)


def write_report(wb, *, total_rows, tidy_count, duplicates, plate_blocks,
                 blank_counts, subject_counts, unmatched_summary, esm_rows,
                 all_vehicles):
    ws = wb.create_sheet("ИЗВЕШТАЈ")
    ws.merge_cells("A1:C1")
    ws["A1"] = "Нормализација на податоци — извештај"
    ws["A1"].font = Font(bold=True, size=14, color="1F4E78")
    ws["A1"].alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 24

    ws["A2"] = "Извор"
    ws["B2"] = SRC.name
    ws["A3"] = "Датум"
    ws["B3"] = date.today().isoformat()
    ws["A4"] = "Излез"
    ws["B4"] = f"{OUT_XLSX.name}; {OUT_CSV.name}"

    section_fill = PatternFill("solid", fgColor="D9E2F3")
    section_font = Font(bold=True, color="1F4E78")

    def section(row, title):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=3)
        cell = ws.cell(row, 1, title)
        cell.fill = section_fill
        cell.font = section_font
        return row + 1

    row = 6
    row = section(row, "КВАНТИТАТИВНИ ПРОМЕНИ")
    ws.append(["Правило", "Број", "Примери (стар → нов)"])
    for cell in ws[row]:
        cell.font = Font(bold=True)
    row += 1

    for rule, count in CHANGES.most_common():
        examples = "; ".join(
            f"{compact(old)!r} → {compact(new)!r}"
            for _, _, old, new in EXAMPLES[rule][:3]
        )
        ws.cell(row, 1, rule)
        ws.cell(row, 2, count)
        ws.cell(row, 3, examples)
        row += 1

    totals = [
        ("Вкупно записи во главната табела", total_rows),
        ("Записи во TIDY по отстранување дупликати", tidy_count),
        ("Отстранети точни дупликати", duplicates),
        ("Споени ќелии со регистрација (блокови)", len(plate_blocks)),
        ("Редови што наследиле регистрација од споена ќелија", sum(b - a for a, b, _ in plate_blocks)),
        ("Различни субјекти во главната табела", subject_counts),
        ("ESM редови со автополнење на години", esm_rows),
        ("Записи со регистрација „сите возила“", all_vehicles),
    ]
    row += 1
    for label, value in totals:
        ws.cell(row, 1, label)
        ws.cell(row, 2, value)
        row += 1

    row += 1
    row = section(row, "ПОКРИЕНОСТ НА ПОЛИЊАТА (TIDY)")
    ws.cell(row, 1, "Поле").font = Font(bold=True)
    ws.cell(row, 2, "Празни записи").font = Font(bold=True)
    ws.cell(row, 3, "Забелешка").font = Font(bold=True)
    row += 1
    notes = {
        "subject": "Секој запис има субјект.",
        "brand": "Најчесто „*“ во изворот — третирано како недостаток.",
        "year": "Голем дел од субјектите не доставиле годиште.",
        "plate": "„*“ или празно во изворот.",
        "user": "Нема назначен корисник.",
        "function": "Нема податок за функцијата.",
        "usage": "Нема податок за начинот на користење.",
        "basis": "Нема податок за правниот основ.",
    }
    for key in ["subject", "brand", "year", "plate", "user", "function", "usage", "basis"]:
        ws.cell(row, 1, key)
        ws.cell(row, 2, blank_counts.get(key, 0))
        ws.cell(row, 3, notes.get(key, ""))
        row += 1

    row += 1
    row = section(row, "ОТКРИЕНИ ПРОБЛЕМИ / ЗАБЕЛЕШКИ")
    ws.cell(row, 1, "Проблем").font = Font(bold=True)
    ws.cell(row, 2, "Детали").font = Font(bold=True)
    ws.cell(row, 3, "Препорака").font = Font(bold=True)
    row += 1

    issues = [
        (
            "ESM години 2019–2045",
            "27 реда во главната табела имаат субјект „ЕСМ - ЧЛЕНОВИ ... ОД 2015 ДО МАЈ 20XX“. "
            "Годините 2020–2045 изгледаат како автополнење, не како реални периоди.",
            "Провери со ЕСМ; во нормализираната верзија годишниот суфикс е отстранет од субјектот.",
        ),
        (
            "Дупликати",
            f"Отстранети се {duplicates} точни дупликати од TIDY. Најмногу во блокот на АД ЕЛЕКТРАНИ (ДИРЕКЦИЈА Скопје).",
            "Провери дали се работи за повторени анкети или за повеќе возила со иста регистрација.",
        ),
        (
            "Несовпаѓање меѓу листови",
            f"{unmatched_summary} субјекти од SUMIRANO немаат точно исто име во главната табела (по нормализација): "
            "АД ЕЛЕКТРАНИ (родител) и ЈП Лисиче (го нема во деталната табела).",
            "За агрегирани подружници користи родителски субјект; за ЈП Лисиче нема детални записи.",
        ),
        (
            "Placeholder „*“",
            f"Отстранети се {CHANGES.get('Placeholder → празно', 0)} симболи „*“, „/“ и сл. "
            "Најмногу во марка, годиште и регистрација.",
            "Ако е важно да се знае дека податокот е намерно непознат, користи отделна колона „статус на податок“.",
        ),
        (
            "Регистрации",
            f"Нормализирани се {CHANGES.get('Регистрација', 0)} регистрации. "
            "Отстранети се празни места, точки и кирилични букви што личат на латинични.",
            "Провери ги записите „сите возила“ — тие не се конкретни регистарски ознаки.",
        ),
        (
            "Лимити на гориво",
            "Колоната „решение за ограничување“ содржи и износи во денари, и литри, и описен текст. "
            "Чистите броеви без единица се третираат како денари.",
            "Во TIDY износот е разделен на fuel_limit_value, fuel_limit_unit и fuel_limit_raw.",
        ),
        (
            "Недостапни податоци",
            f"Во главната табела {blank_counts.get('year', 0)} записи немаат годиште, "
            f"{blank_counts.get('brand', 0)} немаат марка, {blank_counts.get('plate', 0)} немаат регистрација.",
            "Ова е ограничување на изворот, не грешка при нормализација.",
        ),
    ]
    for issue, detail, recommendation in issues:
        ws.cell(row, 1, issue)
        ws.cell(row, 2, detail)
        ws.cell(row, 3, recommendation)
        row += 1

    row += 1
    row = section(row, "ПРАВИЛА НА НОРМАЛИЗАЦИЈА")
    rules_text = [
        ("Текст", "NFC Unicode, NBSP → празно место, повеќекратни празни места → едно, типографски наводници и црти → стандардни."),
        ("Placeholders", "Вредности само од „*“, „/“, „-“, „.“ се празни."),
        ("Субјект", "Големи букви, без вишок празни места, латинично J → Ј, отстранет автополнет годишен суфикс кај ЕСМ, усогласени скратени/погрешно напишани називи."),
        ("Марка", "Нормализирано големо/мало слово, исправени очигледни грешки (Wolksvagen → Volkswagen, Hynday → Hyundai, Tojota → Toyota)."),
        ("Годиште", "Извлечена 4-цифрена година; невалидни или идни години → празно."),
        ("Регистрација", "Големи букви, кирилични look-alike букви → латинични, формат XX-1234-XX."),
        ("Да/Не", "„да“, „има“ → да; „не“, „нема“, „0“ → не."),
        ("Бројки", "Чисти броеви и броеви со разделувачи на илјади → број."),
        ("TIDY", "Еден ред по запис; регистрациите од споени ќелии се пополнети надолу; точните дупликати се отстранети."),
    ]
    for rule, description in rules_text:
        ws.cell(row, 1, rule)
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        ws.cell(row, 2, description)
        ws.cell(row, 2).alignment = Alignment(wrap_text=True, vertical="top")
        row += 1

    ws.column_dimensions["A"].width = 40
    ws.column_dimensions["B"].width = 42
    ws.column_dimensions["C"].width = 95
    for row_cells in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for cell in row_cells:
            if isinstance(cell, MergedCell):
                continue
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "A6"


def write_csv(records):
    fieldnames = [
        "source_row", "subject", "brand", "model", "year", "plate",
        "user", "function", "usage", "usage_category", "basis",
        "restrictions", "fuel_limit_raw", "fuel_limit_value",
        "fuel_limit_unit", "mileage_log", "travel_order", "approver",
        "fuel_spend_raw", "private_monthly_raw",
    ]
    with open(OUT_CSV, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row_number, values in records:
            limit_value, limit_unit, _ = split_limit(values[9], values[0])
            brand, model = split_brand_model(values[1])
            writer.writerow(
                {
                    "source_row": row_number,
                    "subject": values[0] or "",
                    "brand": brand or "",
                    "model": model or "",
                    "year": values[2] if values[2] is not None else "",
                    "plate": values[3] or "",
                    "user": values[4] or "",
                    "function": values[5] or "",
                    "usage": values[6] or "",
                    "usage_category": usage_category(values[6]) or "",
                    "basis": values[7] or "",
                    "restrictions": values[8] or "",
                    "fuel_limit_raw": values[9] or "",
                    "fuel_limit_value": limit_value if limit_value is not None else "",
                    "fuel_limit_unit": limit_unit or "",
                    "mileage_log": values[10] or "",
                    "travel_order": values[11] or "",
                    "approver": values[12] or "",
                    "fuel_spend_raw": values[13] if values[13] is not None else "",
                    "private_monthly_raw": values[14] if values[14] is not None else "",
                }
            )


def summary_total(ws, column: int) -> int:
    """Sum numeric summary values, ignoring the final source total row."""
    total = 0
    for row in range(2, ws.max_row + 1):
        if not ws.cell(row, 1).value:
            continue
        value = ws.cell(row, column).value
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total += int(value)
        elif isinstance(value, str):
            match = re.fullmatch(r"\s*(\d+)\s*", value)
            if match:
                total += int(match.group(1))
    return total


def main():
    wb = openpyxl.load_workbook(SRC, data_only=True)

    original_headers = {
        name: [wb[name].cell(1, col).value for col in range(1, wb[name].max_column + 1)]
        for name in ["CELOSNA TABELA", "SUMIRANO", "NE DOSTAVILE PODATOCI"]
    }

    main_ws = wb["CELOSNA TABELA"]
    summary_ws = wb["SUMIRANO"]
    delivery_ws = wb["NE DOSTAVILE PODATOCI"]

    # Replace the long original headers with short, stable names.
    for col, (_, title, _) in enumerate(MAIN_COLUMNS, start=1):
        main_ws.cell(1, col, title)
    for col, (_, title, _) in enumerate(SUMMARY_COLUMNS, start=1):
        summary_ws.cell(1, col, title)
        delivery_ws.cell(1, col, title)

    main_funcs = {
        1: normalize_subject,
        2: normalize_brand,
        3: normalize_year,
        4: normalize_plate,
        5: normalize_person,
        6: normalize_function,
        7: normalize_usage,
        8: normalize_basis,
        9: clean_text,
        10: normalize_limit,
        11: normalize_yes_no,
        12: normalize_yes_no,
        13: clean_text,
        14: normalize_number,
        15: normalize_number,
    }
    main_rules = {
        1: "Субјект", 2: "Марка", 3: "Годиште", 4: "Регистрација",
        5: "Корисник", 6: "Функција", 7: "Начин на користење",
        8: "Основ", 9: "Ограничувања", 10: "Лимит на гориво",
        11: "Евиденција км", 12: "Патен налог", 13: "Одобрување",
        14: "Потрошено гориво", 15: "Приватен месечен износ",
    }
    summary_funcs = {
        1: normalize_subject,
        2: normalize_number,
        3: normalize_number,
        4: normalize_number,
        5: clean_text,
        6: normalize_number,
        7: clean_text,
        8: normalize_number,
        9: clean_text,
        10: clean_text,
        11: normalize_yes_no,
        12: normalize_yes_no,
        13: normalize_yes_no,
        14: clean_text,
    }
    summary_rules = {
        1: "Субјект", 2: "Број на вработени", 3: "Број на возила",
        4: "Приватни возила", 5: "Исплата", 6: "Вработени што користат",
        7: "Кои вработени", 8: "Возила 24/7", 9: "Кој користи 24/7",
        10: "Основ", 11: "Ограничувања", 12: "Решение за лимит",
        13: "Патен налог", 14: "Одобрување",
    }
    delivery_funcs = {
        1: normalize_subject,
        2: normalize_delivery_value,
        3: normalize_delivery_value,
        4: normalize_delivery_value,
        5: clean_text,
        6: normalize_delivery_value,
        7: normalize_delivery_value,
        8: normalize_delivery_value,
        9: normalize_delivery_value,
        10: clean_text,
        11: normalize_yes_no,
        12: normalize_yes_no,
        13: normalize_yes_no,
        14: clean_text,
    }
    delivery_rules = dict(summary_rules)

    transform_sheet(main_ws, main_funcs, main_rules, "CELOSNA TABELA")
    transform_sheet(summary_ws, summary_funcs, summary_rules, "SUMIRANO")
    transform_sheet(delivery_ws, delivery_funcs, delivery_rules, "NE DOSTAVILE PODATOCI")
    main_ws.auto_filter.ref = f"A1:O{main_ws.max_row}"

    records, plate_blocks = build_records(main_ws)

    # Remove exact duplicate records.  The merged plate fill is done first, so
    # rows that only differed by an empty merged cell become comparable.
    seen = set()
    unique_records = []
    duplicates = 0
    for row_number, values in records:
        key = tuple(values)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        unique_records.append((row_number, values))

    headers = write_tidy(unique_records, wb)
    del headers
    write_dictionary(wb, original_headers)
    write_csv(unique_records)

    blank_counts = {
        key: sum(1 for _, values in unique_records if not values[idx])
        for idx, (key, _, _) in enumerate(MAIN_COLUMNS)
    }
    subject_counts = len({values[0] for _, values in unique_records if values[0]})
    main_subjects = {values[0] for _, values in unique_records if values[0]}
    summary_subjects = {
        normalize_subject(summary_ws.cell(row, 1).value)
        for row in range(2, summary_ws.max_row + 1)
        if summary_ws.cell(row, 1).value
    }
    unmatched_summary = len(summary_subjects - main_subjects)
    esm_rows = sum(
        1 for _, values in unique_records
        if values[0] and values[0].startswith("ЕСМ - ЧЛЕНОВИ")
    )
    all_vehicles = sum(1 for _, values in unique_records if values[3] == "сите возила")

    write_report(
        wb,
        total_rows=main_ws.max_row - 1,
        tidy_count=len(unique_records),
        duplicates=duplicates,
        plate_blocks=plate_blocks,
        blank_counts=blank_counts,
        subject_counts=subject_counts,
        unmatched_summary=unmatched_summary,
        esm_rows=esm_rows,
        all_vehicles=all_vehicles,
    )

    # Keep the original order, put the summary/report sheets at the end.
    wb.save(OUT_XLSX)

    source_stats = {
        "rows": main_ws.max_row - 1,
        "duplicates": duplicates,
        "summaryVehicles": summary_total(summary_ws, 3),
        "summary247": summary_total(summary_ws, 8),
    }
    STATS_JSON.write_text(
        json.dumps(source_stats, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"Wrote {OUT_XLSX}")
    print(f"Wrote {OUT_CSV}")
    print(f"Wrote {STATS_JSON}")
    print(f"Rows: {main_ws.max_row - 1} → {len(unique_records)} (duplicates removed: {duplicates})")
    print(f"Subjects: {subject_counts}")
    print("Changes:", dict(CHANGES))


if __name__ == "__main__":
    main()
