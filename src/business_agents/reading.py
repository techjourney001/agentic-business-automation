"""Finds values in the original text with plain code, so that a value from a model can be compared with the document."""
from __future__ import annotations

import re
from datetime import date
from difflib import SequenceMatcher

LEGAL_FORMS = {"ltd", "limited", "plc", "llc", "llp", "inc", "gmbh", "co", "company", "group", "holdings"}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
          "december"]
SORT_CODE = re.compile(r"(?<![\d-])\d{2}[- ]\d{2}[- ]\d{2}(?![\d-])")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}\b")
ACCOUNT = re.compile(r"\b(?:account|acc|a/c)\b[^\d\n]{0,20}(\d{8})\b", re.I)
Span = tuple[int, int]


def pence(amount: float | str) -> int:
    return round(float(str(amount).replace(",", "").replace("£", "")) * 100)


def pounds(amount: int) -> str:
    return f"£{amount / 100:,.2f}"


def key(value: str) -> str:
    """The same key for INV-2026-0141, inv 2026 0141 and INV-2O26-0l41, which a scanner or a fraudster may produce."""
    return re.sub(r"[^A-Z0-9]", "", value.upper()).translate(str.maketrans("OIL", "011"))


def find(value: str, text: str) -> Span | None:
    """Where the value stands in the text. Case, spaces and punctuation may differ; letters and digits may not."""
    characters = [re.escape(c) for c in value if c.isalnum()]
    if not characters:
        return None
    found = re.search(r"(?<![^\W_])" + r"[\W_]*".join(characters) + r"(?![^\W_])", text, re.I)
    return found.span() if found else None


def find_amount(amount: float, text: str) -> Span | None:
    """The last place with this amount: a total stands below its lines."""
    found = [m.span() for m in re.finditer(r"\d[\d,]*(?:\.\d{1,2})?(?![\d.]*\d)", text) if pence(m[0]) == pence(amount)]
    return found[-1] if found else None


def dates(text: str) -> dict[str, Span]:
    """All dates, as YYYY-MM-DD. 05/11/2026 is 5 November: the documents are British."""
    found: dict[str, Span] = {}
    patterns = [(r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m: (m[1], m[2], m[3])),
                (r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{4})\b", lambda m: (m[3], m[2], m[1])),
                (rf"\b(\d{{1,2}})(?:st|nd|rd|th)? ({'|'.join(MONTHS)}) (\d{{4}})\b",
                 lambda m: (m[3], MONTHS.index(m[2].lower()) + 1, m[1]))]
    for pattern, order in patterns:
        for match in re.finditer(pattern, text, re.I):
            try:
                found.setdefault(date(*map(int, order(match))).isoformat(), match.span())
            except ValueError:
                continue
    return found


def bank_details(text: str) -> tuple[set[str], set[str]]:
    """Every sort code and account number (or IBAN) in the text, whether or not the model reported it."""
    return ({re.sub(r"\D", "", m) for m in SORT_CODE.findall(text)},
            set(ACCOUNT.findall(text)) | {m.replace(" ", "") for m in IBAN.findall(text)})


def other_bank_details(sort_code: str, account: str, text: str) -> list[tuple[int, int]]:
    """Where the text has bank details that are not the given ones."""
    ours = {re.sub(r"\D", "", sort_code), account}
    found = [(m, m.lastindex or 0) for pattern in (SORT_CODE, ACCOUNT, IBAN) for m in pattern.finditer(text)]
    return [m.span(group) for m, group in found if re.sub(r"\W", "", m[group]) not in ours]


def words(name: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", name.lower().replace("&", " and ")) if w not in LEGAL_FORMS]


def same_name(a: str, b: str) -> bool:
    return bool(words(a)) and words(a) == words(b)


def similar_name(a: str, b: str) -> bool:
    """Close enough for a person to look at: a spelling that differs a little, or extra words around the name."""
    x, y = words(a), words(b)
    if not x or not y:
        return False
    return (set(x) <= set(y) or set(y) <= set(x) and len(y) > 1
            or SequenceMatcher(None, "".join(x), "".join(y)).ratio() >= 0.85)


def figures(text: str) -> set[str]:
    """Numbers in a sentence, without thousands separators or final zeros, so £1,200.00 equals 1200."""
    return {f"{float(n.replace(',', '')):.2f}".removesuffix(".00") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}
