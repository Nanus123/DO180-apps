"""Swiss number and date formats."""
import re
from datetime import date

# 1'234.50  1’234.50  1 234,50  1.234,50  1234.5  -12.00  12.00-
AMOUNT_RE = re.compile(r"-?\d{1,3}(?:['’‘ .\u00a0]\d{3})+(?:[.,]\d{1,2})?-?|-?\d+(?:[.,]\d{1,2})?-?")


def parse_amount(raw) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip().replace("CHF", "").replace("Fr.", "")
    s = s.replace("’", "").replace("‘", "").replace("'", "").replace("\u00a0", "").replace(" ", "")
    s = s.replace(".–", "").replace(".-", "").replace(".—", "")
    negative = s.startswith("-") or s.endswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-+()")
    if not s:
        return None
    if "," in s and "." in s:
        thousands, decimal = (".", ",") if s.rfind(",") > s.rfind(".") else (",", ".")
        s = s.replace(thousands, "").replace(decimal, ".")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = f"{head.replace(',', '')}.{tail}" if len(tail) != 3 else s.replace(",", "")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        value = float(s)
    except ValueError:
        return None
    return -value if negative else value


def parse_date(raw) -> str | None:
    s = str(raw or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.match(r"(\d{1,2})[./](\d{1,2})[./](\d{2,4})", s)
        if not m:
            return None
        d, mo, y = map(int, m.groups())
        y += 2000 if y < 100 else 0
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def numbers_in(text: str) -> set[float]:
    """Every amount that appears in a text; used to verify model output."""
    found = set()
    for match in AMOUNT_RE.finditer(text):
        for candidate in (match.group(), *match.group().split(" ")):
            value = parse_amount(candidate)
            if value is not None:
                found.add(round(abs(value), 2))
    return found
