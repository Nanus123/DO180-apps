"""Rule-based readers for common Swiss documents. These work without any AI model.

Every parser returns a dict of record lists keyed by table, plus 'warnings'.
"""
import csv
import io
import re
from datetime import date

from .numbers import AMOUNT_RE, parse_amount, parse_date

DOC_TYPES = {
    "bank_statement": "Bank / card statement",
    "salary_certificate": "Salary certificate (Lohnausweis)",
    "payslip": "Payslip",
    "pillar3a": "Pillar 3a statement",
    "pension_certificate": "Pension fund certificate",
    "securities_statement": "Securities / depot statement",
    "insurance_policy": "Insurance policy",
    "tax_document": "Tax document",
    "tax_statement": "E-tax statement",
    "purchase_contract": "Purchase contract",
    "invoice": "Invoice / receipt",
    "other": "Other",
}

_KEYWORDS = {
    "salary_certificate": ["lohnausweis", "certificat de salaire", "bruttolohn total", "nettolohn"],
    "payslip": ["lohnabrechnung", "gehaltsabrechnung", "salärabrechnung", "auszahlungsbetrag"],
    "pension_certificate": ["vorsorgeausweis", "altersguthaben", "pensionskasse", "koordinationsabzug",
                            "versicherter lohn", "einkaufssumme", "einkaufspotenzial", "certificat de prévoyance"],
    "pillar3a": ["säule 3a", "saeule 3a", "vorsorgekonto 3a", "gebundene vorsorge", "pilier 3a"],
    "securities_statement": ["depotauszug", "vermögensverzeichnis", "wertschriften", "isin", "valor",
                             "steuerauszug", "portfolio"],
    "insurance_policy": ["versicherungspolice", "police", "franchise", "prämie", "krankenversicherung", "kvg",
                         "haftpflicht", "hausrat"],
    "bank_statement": ["kontoauszug", "buchungsdatum", "valuta", "saldo", "belastung", "gutschrift", "iban",
                       "avisierungstext", "camt.053", "bktocstmrstmt"],
    "tax_document": ["steuererklärung", "steuerrechnung", "veranlagung", "steueramt"],
    "invoice": ["rechnung", "quittung", "zahlbar bis", "mwst", "total chf"],
}

INSURERS = ["CSS", "Helsana", "SWICA", "Sanitas", "Concordia", "Visana", "Assura", "KPT", "Atupri", "Sympany",
            "ÖKK", "Groupe Mutuel", "EGK", "AXA", "Mobiliar", "Zurich", "Allianz", "Baloise", "Generali",
            "Vaudoise", "Swiss Life", "Smile", "GVZ"]


def _is_tax_return(text: str, filename: str) -> bool:
    """A tax return or assessment quotes every other document, so word counts cannot tell it apart."""
    own = filename.split(" - ")[-1].lower()          # files from a ZIP carry their folder names too
    if "lohnausweis" in own:
        return False
    if re.search(r"steuererkl|steuerrechnung|veranlagung|steuerentscheid", own):
        return True
    lowered = text.lower()
    if "steuererklärung für natürliche personen" in lowered:
        return True
    totals = (re.search(r"steuerbare[sn]? einkommen", lowered) and re.search(r"steuerbare[sn]? vermögen", lowered))
    return bool(totals and re.search(r"steuererkl|veranlagung|steuerrechnung", lowered))


def _is_purchase_contract(text: str, filename: str) -> bool:
    lowered = text.lower()
    named = "kaufvertrag" in filename.split(" - ")[-1].lower() or "kaufvertrag" in lowered[:3000]
    return named and any(w in lowered for w in ("grundbuch", "stockwerkeigentum", "grundstück"))


def purchase_contract(text: str) -> dict:
    """Only the price. A contract is full of other amounts (instalments, mortgage notes, fees)
    that are not things you own, so no model reads it and nothing is added without a look."""
    lines = text.splitlines()
    prices = []
    for i, line in enumerate(lines):
        if not re.search(r"kaufpreis|kaufsumme|prix de vente", line, re.I):
            continue
        for candidate in lines[i:i + 3]:          # the amount may wrap onto a following line
            if re.search(r"schuldbrief|hypothek", candidate, re.I):
                break
            found = [p for p in map(parse_amount, AMOUNT_RE.findall(candidate)) if p and p >= 50000]
            if found:
                prices += found
                break
    price = max(prices, default=None)
    note = ("A purchase contract shows the price, not what you own today. Before adding it: enter your share "
            "only, preferably the tax value (Steuerwert) from your tax return, and record the mortgage as a debt.")
    if not price:
        return {"warnings": ["No purchase price was found; add the property under My data."], "final": True}
    return {"assets": [{"kind": "property", "name": "Property", "value": price, "as_of": document_date(text)}],
            "warnings": [note], "final": True}


def classify(text: str, filename: str = "") -> tuple[str, int]:
    if _depot_header(text):
        return "securities_statement", 10
    if _is_tax_return(text, filename):
        return "tax_document", 20
    if _is_purchase_contract(text, filename):
        return "purchase_contract", 20
    haystack = f"{filename}\n{text[:20000]}".lower()
    scores = {kind: sum(1 for w in words if w in haystack) for kind, words in _KEYWORDS.items()}
    if "lohnausweis" in haystack:
        scores["salary_certificate"] += 5
    if "vorsorgeausweis" in haystack:
        scores["pension_certificate"] += 5
    if "<bktocstmrstmt>" in haystack or _csv_header(text):
        scores["bank_statement"] += 8
    best = max(scores, key=scores.get)
    return (best, scores[best]) if scores[best] else ("other", 0)


def document_year(text: str) -> int | None:
    m = re.search(r"(?:lohnausweis|steuerjahr|steuerperiode|bemessungsjahr)\D{0,40}(20\d\d)", text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"31\.\s?12\.\s?(20\d\d)", text)
    if m:
        return int(m.group(1))
    years = [int(y) for y in re.findall(r"\b\d{1,2}\.\d{1,2}\.(20\d\d)\b", text)]
    years = [y for y in years if y <= date.today().year]
    return max(set(years), key=years.count) if years else None


def document_date(text: str) -> str:
    dates = [parse_date(m) for m in re.findall(r"\b\d{1,2}\.\d{1,2}\.20\d\d\b", text)]
    dates = sorted(d for d in dates if d and d <= date.today().isoformat())
    return dates[-1] if dates else date.today().isoformat()


def amount_after(text: str, *labels: str, minimum: float = 0) -> float | None:
    """The last amount on the first line containing one of the labels (or on the next line)."""
    lines = text.splitlines()
    for label in labels:
        for i, line in enumerate(lines):
            m = re.search(label, line, re.I)
            if not m:
                continue
            for segment in (line[m.end():], lines[i + 1] if i + 1 < len(lines) else ""):
                segment = re.sub(r"\d{1,2}\.\d{1,2}\.\d{2,4}", " ", segment)
                values = [parse_amount(x) for x in re.split(r"\s{2,}|(?<=\d) (?=CHF)", segment) if x.strip()]
                values += [parse_amount(x) for x in AMOUNT_RE.findall(segment)]
                values = [v for v in values if v is not None and abs(v) >= minimum]
                if values:
                    return values[-1]
    return None


# --- bank statements ---------------------------------------------------------

_DATE_COLS = ("buchungsdatum", "datum", "date", "abschlussdatum", "transaction date", "booked at", "valuta")
_TEXT_COLS = ("buchungstext", "beschreibung", "avisierungstext", "text", "description", "booking text",
              "beschreibung1", "buchungsdetails", "empfänger", "merchant")
_DEBIT_COLS = ("belastung", "belastung chf", "lastschrift", "debit", "lastschrift in chf", "debit chf")
_CREDIT_COLS = ("gutschrift", "gutschrift chf", "credit", "gutschrift in chf", "credit chf")
_AMOUNT_COLS = ("betrag", "betrag chf", "amount", "einzelbetrag", "transaction amount")


def _clean_header(cell: str) -> str:
    return re.sub(r"\s+", " ", cell.strip().strip('"').lower().replace("(chf)", "").replace("-", " ")).strip()


def _csv_header(text: str) -> tuple[int, str] | None:
    """Find the header row and delimiter of a bank CSV export."""
    for index, line in enumerate(text.splitlines()[:30]):
        for delimiter in (";", ",", "\t"):
            cells = {_clean_header(c) for c in line.split(delimiter)}
            securities = any(c.startswith("isin") for c in cells) and cells & _DEPOT_COLS["quantity"]
            if cells & set(_DATE_COLS) and cells & set(_AMOUNT_COLS + _DEBIT_COLS + _CREDIT_COLS) and not securities:
                return index, delimiter
    return None


def parse_bank_csv(text: str) -> list[dict]:
    header = _csv_header(text)
    if not header:
        return []
    start, delimiter = header
    reader = csv.reader(io.StringIO("\n".join(text.splitlines()[start:])), delimiter=delimiter)
    names = [_clean_header(c) for c in next(reader)]

    def column(candidates):
        return next((names.index(c) for c in candidates if c in names), None)

    i_date, i_text = column(_DATE_COLS), column(_TEXT_COLS)
    i_amount, i_debit, i_credit = column(_AMOUNT_COLS), column(_DEBIT_COLS), column(_CREDIT_COLS)
    out = []
    for row in reader:
        def cell(i):
            return row[i].strip() if i is not None and i < len(row) else ""

        when = parse_date(cell(i_date))
        if not when:
            continue
        if cell(i_debit) or cell(i_credit):
            amount = abs(parse_amount(cell(i_credit)) or 0) - abs(parse_amount(cell(i_debit)) or 0)
        else:
            amount = parse_amount(cell(i_amount))
        if amount:
            out.append({"date": when, "description": cell(i_text) or "(no text)", "amount": round(amount, 2)})
    return out


def parse_camt(text: str) -> tuple[list[dict], dict | None]:
    """ISO 20022 camt.053, the XML statement every Swiss bank can export."""
    from defusedxml import ElementTree

    root = ElementTree.fromstring(text.lstrip("\ufeff").encode())

    def strip(tag):
        return tag.rsplit("}", 1)[-1]

    def find(node, *path):
        for part in path:
            node = next((c for c in node if strip(c.tag) == part), None)
            if node is None:
                return None
        return node

    def value(node, *path):
        found = find(node, *path)
        return (found.text or "").strip() if found is not None else ""

    transactions, balance = [], None
    for statement in (n for n in root.iter() if strip(n.tag) == "Stmt"):
        account = value(statement, "Acct", "Id", "IBAN")
        for entry in (c for c in statement if strip(c.tag) == "Ntry"):
            amount = parse_amount(value(entry, "Amt"))
            when = parse_date(value(entry, "BookgDt", "Dt") or value(entry, "ValDt", "Dt"))
            if amount is None or not when:
                continue
            if value(entry, "CdtDbtInd") == "DBIT":
                amount = -amount
            details = [value(entry, "AddtlNtryInf")]
            details += [(n.text or "") for n in entry.iter() if strip(n.tag) in ("Nm", "Ustrd")]
            transactions.append({"date": when, "amount": amount, "account": account,
                                 "description": " ".join(dict.fromkeys(d.strip() for d in details if d))[:300]})
        for bal in (c for c in statement if strip(c.tag) == "Bal"):
            if value(bal, "Tp", "CdOrPrtry", "Cd") == "CLBD":
                balance = {"kind": "account", "name": f"Account …{account[-4:]}",
                           "value": parse_amount(value(bal, "Amt")), "as_of": parse_date(value(bal, "Dt", "Dt"))}
    return transactions, balance


# PDF statements: date, text, amount, then often a value date and the running balance.
_DATED_LINE = re.compile(r"^\s*(\d{1,2}\.\d{1,2}\.(?:20)?\d\d)\s+(.*)$")
_MONEY = re.compile(r"-?(?:\d{1,3}(?:['’]\d{3})+|\d+)\.\d\d-?")
_OPENING = re.compile(r"saldovortrag|saldo ?vortrag|anfangssaldo|alter saldo", re.I)
_CLOSING = re.compile(r"schlusssaldo|endsaldo|neuer saldo|saldo per|saldo am|saldo zu ihren", re.I)
_SURE_CREDIT = re.compile(r"gutschrift|zahlungseingang|auftraggeber|salär|dividende|rückvergütung", re.I)
_SURE_DEBIT = re.compile(r"debit ?card|karte|e-?banking|dauerauftrag|\blsv\b|lastschrift|belastung|bancomat|"
                         r"bargeldbezug|einkauf", re.I)


def _statement_lines(text: str) -> tuple[list[dict], float | None, float | None]:
    """(bookings, opening balance, closing balance). Amounts are unsigned unless printed negative."""
    bookings, opening, closing = [], None, None
    for line in text.splitlines():
        money = _MONEY.findall(line)
        if money and _OPENING.search(line):
            opening = parse_amount(money[-1]) if opening is None else opening
            continue
        if money and _CLOSING.search(line):
            closing = parse_amount(money[-1])
            continue
        dated = _DATED_LINE.match(line)
        if not dated or dated.group(2).lower().startswith("total"):
            continue
        words, amounts = dated.group(2).split(), []
        while words and re.fullmatch(rf"{_MONEY.pattern}|\d{{1,2}}\.\d{{1,2}}\.(?:20)?\d\d|[¹²³*]+|CHF", words[-1]):
            word = words.pop()
            if _MONEY.fullmatch(word):
                amounts.insert(0, word)
        if not amounts or not words:
            continue
        booked, balance = amounts[-2:] if len(amounts) > 1 else (amounts[0], None)
        words += amounts[:-2]
        amount = parse_amount(booked)
        bookings.append({"date": parse_date(dated.group(1)), "description": " ".join(words).rstrip(" ¹²³*"),
                         "amount": abs(amount), "sign": -1 if amount < 0 else 0,
                         "balance": None if balance is None else parse_amount(balance)})
    return bookings, opening, closing


def _solve(group: list[dict], change: float) -> list[int] | None:
    """The one choice of signs for these bookings that explains the change of balance."""
    if len(group) > 16:
        return None
    found = None
    for mask in range(2 ** len(group)):
        signs = [1 if mask >> i & 1 else -1 for i in range(len(group))]
        if any(b["sign"] < 0 < s for b, s in zip(group, signs)):
            continue
        if abs(sum(s * b["amount"] for s, b in zip(signs, group)) - change) < 0.005:
            if found:
                return None                      # ambiguous
            found = signs
    return found


def _by_balance(bookings: list[dict], opening: float | None, closing: float | None) -> dict[int, int]:
    """position -> sign, for bookings in chronological order."""
    solved, group, before = {}, [], opening
    for position, booking in enumerate(bookings):
        group.append(position)
        after = booking["balance"]
        if after is None and position == len(bookings) - 1:
            after = closing
        if after is None:
            continue
        if before is not None and (signs := _solve([bookings[i] for i in group], after - before)):
            solved.update(zip(group, signs))
        before, group = after, []
    return solved


def parse_pdf_statement(text: str) -> tuple[list[dict], float | None, int, int]:
    """(transactions, latest balance, signs proven by balances, signs that are only a guess)."""
    bookings, opening, closing = _statement_lines(text)
    if not bookings:
        return [], closing, 0, 0
    # Banks list oldest or newest first: keep the order in which the balances add up.
    orders = [bookings, bookings[::-1]]
    if bookings[0]["date"] > bookings[-1]["date"]:
        orders.reverse()
    ordered, solved = max(((o, _by_balance(o, opening, closing)) for o in orders), key=lambda x: len(x[1]))
    transactions, guessed = [], 0
    for position, booking in enumerate(ordered):
        sign = solved.get(position) or booking["sign"]
        if not sign:
            credit = _SURE_CREDIT.search(booking["description"])
            sign = 1 if credit else -1
            guessed += 0 if credit or _SURE_DEBIT.search(booking["description"]) else 1
        transactions.append({"date": booking["date"], "description": booking["description"],
                             "amount": round(sign * booking["amount"], 2)})
    latest = closing if closing is not None else next(
        (b["balance"] for b in reversed(ordered) if b["balance"] is not None), None)
    return transactions, latest, len(solved), guessed


def bank_statement(text: str) -> dict:
    out = {"transactions": [], "assets": [], "warnings": []}
    if "BkToCstmrStmt" in text[:3000]:
        out["transactions"], balance = parse_camt(text)
        if balance:
            out["assets"].append(balance)
        return out
    out["transactions"] = parse_bank_csv(text)
    balance = None
    if not out["transactions"]:
        out["transactions"], balance, proven, guessed = parse_pdf_statement(text)
        if guessed:
            out["warnings"].append(f"For {guessed} bookings it is not clear whether money came in or went out; "
                                   "check their signs.")
        out["final"] = bool(proven) and not guessed
    if balance is None:
        balance = amount_after(text, r"schlusssaldo", r"saldo per", r"endsaldo", r"neuer saldo")
    if balance is not None:
        iban = re.search(r"\bCH\d{2}(?: ?[0-9A-Z]{4}){4} ?[0-9A-Z]\b", text)
        name = f"Account …{iban.group(0).replace(' ', '')[-4:]}" if iban else "Bank account"
        out["assets"].append({"kind": "account", "name": name, "value": balance, "as_of": document_date(text)})
    return out


# --- other documents ---------------------------------------------------------

def salary_certificate(text: str) -> dict:
    gross = amount_after(text, r"bruttolohn\s*total", r"bruttolohn", r"salaire brut", minimum=1000)
    net = amount_after(text, r"nettolohn", r"salaire net", minimum=1000)
    bvg = amount_after(text, r"ordentliche beitr(?:ä|ae)ge", r"10\.1", minimum=100)
    buyin = amount_after(text, r"beitr(?:ä|ae)ge für den einkauf", r"10\.2", minimum=100)
    year = document_year(text) or date.today().year - 1
    warnings = []
    if not net:
        warnings.append("Net salary (Ziffer 11) was not found; please enter it.")
    if gross and net and net > gross:
        warnings.append("Net salary is larger than gross salary; please check.")
    employer = re.search(r"^(.{2,60}\b(?:AG|GmbH|SA|Sàrl|Genossenschaft|Stiftung))\b", text, re.M)
    out = {"income": [{"year": year, "kind": "salary", "employer": employer.group(1).strip() if employer else "",
                       "gross": gross, "net": net, "bvg_contrib": bvg}], "warnings": warnings}
    if buyin:
        out["deductions"] = [{"year": year, "kind": "bvg_buyin", "amount": buyin, "note": "from Lohnausweis"}]
    return out


def pillar3a(text: str) -> dict:
    balance = amount_after(text, r"gesamtguthaben", r"vermögensstand", r"total guthaben", r"saldo per",
                           r"guthaben", r"kontostand", r"depotwert")
    paid = amount_after(text, r"einzahlungen?\s*(?:total|im jahr|20\d\d)?", r"beitr(?:ä|ae)ge 20\d\d", minimum=100)
    year = document_year(text) or date.today().year
    out = {"assets": [], "deductions": [], "warnings": []}
    provider = next((p for p in ("VIAC", "frankly", "finpension", "UBS", "Raiffeisen", "PostFinance", "ZKB",
                                 "Swiss Life", "Migros Bank") if p.lower() in text.lower()), "3a account")
    if balance is not None:
        out["assets"].append({"kind": "3a", "name": provider, "value": balance, "as_of": document_date(text)})
    else:
        out["warnings"].append("Balance not found.")
    if paid and paid <= 40000:
        out["deductions"].append({"year": year, "kind": "pillar3a", "amount": paid, "note": provider})
    return out


def pension_certificate(text: str) -> dict:
    balance = amount_after(text, r"altersguthaben (?:per|am|total)", r"vorhandenes altersguthaben",
                           r"altersguthaben", r"austrittsleistung", r"freizügigkeitsleistung", minimum=100)
    buyin = amount_after(text, r"einkaufspotenzial", r"maximal(?:e|er)? (?:mögliche[rn]? )?einkauf", r"einkaufssumme",
                         r"möglicher einkauf", minimum=100)
    contribution = amount_after(text, r"total sparbeitr(?:ä|ae)ge", r"sparbeitr(?:ä|ae)ge?(?: total| pro jahr)?",
                                r"altersgutschriften?", minimum=100)
    warnings = [] if balance is not None else ["Retirement savings balance not found."]
    return {"assets": [{"kind": "pk", "name": "Pension fund", "value": balance, "buyin_potential": buyin,
                        "annual_contribution": contribution, "as_of": document_date(text)}]
            if balance is not None else [], "warnings": warnings}


_ISIN = re.compile(r"\b([A-Z]{2}[A-Z0-9]{9}\d)\b")


def isin_valid(isin: str) -> bool:
    digits = "".join(str(int(c, 36)) for c in isin)
    total = 0
    for i, c in enumerate(reversed(digits)):
        n = int(c) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


# --- depot exports (CSV / Excel) ----------------------------------------------

_DEPOT_COLS = {
    "quantity": {"anz nom", "anz", "anzahl", "anzahl nominal", "anzahl nom", "anzahl stück", "anzahl nennwert", "anzahl betrag",
                 "stück", "stk", "stück nominal", "stückzahl", "menge", "bestand", "nominal", "quantity", "qty",
                 "quantity nominal", "units", "shares", "quantité", "quantité nominal", "nombre"},
    "name": {"bezeichnung", "titel", "titelbezeichnung", "wertschrift", "wertpapier", "beschreibung",
             "valorbezeichnung", "name", "instrument", "produkt", "produktname", "anlage", "security",
             "security name", "description", "désignation", "libellé", "titre"},
    "currency": {"währung", "whg", "whrg", "wrg", "wg", "currency", "ccy", "monnaie", "devise",
                 "handelswährung", "kurswährung", "titelwährung"},
    "symbol": {"symbol", "ticker"},
    "valor": {"valor", "valoren", "valorennummer", "valorennr", "valorennummer iban", "valoren nr", "valor nr"},
    "fx": {"devisenkurs", "wechselkurs", "fx rate", "exchange rate", "cours de change"},
    "price": {"kurs", "aktueller kurs", "marktkurs", "kurswert pro stück", "price", "last price", "market price",
              "cours"},
    "kind": {"anlagekategorie", "anlageklasse", "kategorie", "instrumententyp", "titelart", "typ", "art",
             "asset class", "type"},
}
# Columns that only a list of trades has. Adding those rows up would invent positions.
_TRADE_COLS = {"datum", "date", "handelsdatum", "trade date", "abschlussdatum", "valuta", "valutadatum",
               "buchungsdatum", "transaktion", "transaktionen", "transaktionstyp", "transaction",
               "transaction type", "buchungsart", "auftragsart", "order type"}


def _depot_cell(cell: str) -> str:
    cell = cell.strip().strip('"').lower().replace("ø", "avg ")
    return re.sub(r"\s+", " ", re.sub(r"[()\[\].:*_/\-]+", " ", cell)).strip()


_IBAN = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")


def _depot_columns(names: list[str]) -> dict[str, int]:
    columns = {}
    for i, name in enumerate(names):
        for key, words in _DEPOT_COLS.items():
            if name in words:
                columns.setdefault(key, i)
        if name.startswith("valor "):                  # "Valor/IBAN/..."
            columns.setdefault("valor", i)
        if name in _DEPOT_COLS["quantity"] and columns["quantity"] != i:
            columns.setdefault("unit", i)              # a repeated heading: pieces or a currency
        if name.startswith("isin"):
            columns.setdefault("isin", i)
        elif re.search(r"einstandskurs|einstandspreis|kaufkurs|cost price|purchase price|average price|unit cost|"
                       r"prix de revient|cours d.achat", name):
            columns.setdefault("cost_chf" if "chf" in name else "cost", i)
        elif ("chf" in name and re.search(r"wert|value|valeur|total", name)
              and not re.search(r"einstand|kauf|anschaff|cost|purchase|erfolg|gewinn|verlust|p l|%|änderung", name)):
            columns.setdefault("value_chf", i)
        elif re.match(r"(marktwert|kurswert|verkehrswert|market value)", name):
            columns[f"value_{i}"] = i                  # often twice: security currency, then base
    return columns


def _depot_header(text: str) -> tuple[int, str, list[str]] | None:
    """The heading row of a table of securities: a quantity plus something naming the security."""
    for index, line in enumerate(text.splitlines()[:40]):
        for delimiter in (";", "\t", ","):
            names = [_depot_cell(c) for c in next(csv.reader([line], delimiter=delimiter), [])]
            columns = _depot_columns(names)
            if "quantity" in columns and columns.keys() & {"isin", "symbol", "valor", "name"} \
                    and columns.keys() & {"isin", "symbol", "valor", "currency", "value_chf"}:
                return index, delimiter, names
    return None


def _asset_class(label: str) -> str:
    for asset_class, words in (("fund", r"fonds|fund|etf"), ("bond", r"oblig|bond|anleih"),
                               ("equity", r"aktie|action|share|equit"), ("commodity", r"rohstoff|edelmetall|gold"),
                               ("crypto", r"krypto|crypto"), ("real_estate", r"immobil|real estate")):
        if re.search(words, label, re.I):
            return asset_class
    return ""


def _is_trade_list(names: list[str]) -> bool:
    """A position list may carry a date; a list of trades has a booking type, or a date and no market value."""
    kinds = {"transaktion", "transaktionen", "transaktionstyp", "transaction", "transaction type",
             "buchungsart", "auftragsart", "order type"}
    valued = any(re.search(r"marktwert|kurswert|verkehrswert|market value|wert.*chf", n) for n in names)
    return bool(kinds & set(names)) or bool(_TRADE_COLS & set(names)) and not valued


def _base_value(values: list[float], columns: dict, cell, quantity: float, currency: str, percent: bool) -> float:
    """Of several market value columns, the one in francs."""
    if not values:
        return 0.0
    price = parse_amount(cell("price").rstrip("% ")) or 0.0
    fx = 1.0 if currency == "CHF" else parse_amount(cell("fx")) or 0.0
    if price and fx:
        expected = quantity * price * fx / (100 if percent else 1)
        return min(values, key=lambda v: abs(v - expected))
    return values[-1]


def parse_depot(text: str) -> tuple[list[dict], list[dict]]:
    """(positions, accounts) of a depot export. Lists of trades yield nothing."""
    header = _depot_header(text)
    if not header or _is_trade_list(header[2]):
        return [], []
    start, delimiter, names = header
    columns = _depot_columns(names)
    lines = text.splitlines()
    dated = [parse_date(d) for d in re.findall(r"\b\d{1,2}\.\d{1,2}\.20\d\d\b", "\n".join(lines[:start]))]
    as_of = max((d for d in dated if d and d <= date.today().isoformat()), default=date.today().isoformat())

    positions: dict[str, dict] = {}
    accounts: list[dict] = []
    for row in csv.reader(io.StringIO("\n".join(lines[start + 1:])), delimiter=delimiter):
        def cell(key):
            i = columns.get(key)
            return row[i].strip() if i is not None and i < len(row) else ""

        quantity = parse_amount(cell("quantity").rstrip("%"))
        identifier = re.sub(r"[\s'’]", "", cell("valor")).upper()
        currency = re.search(r"\b[A-Z]{3}\b", cell("currency").upper())
        currency = currency.group(0) if currency else "CHF"
        values = [v for key, i in columns.items() if key.startswith("value_") and key != "value_chf"
                  and i < len(row) and (v := parse_amount(row[i])) is not None]
        unit = cell("unit").upper()
        percent = bool(re.fullmatch(r"CHF|USD|EUR|GBP", unit)) or cell("price").endswith("%")

        if _IBAN.match(identifier):                    # a bank account listed among the securities
            balance = parse_amount(cell("value_chf"))
            if balance is None:
                balance = values[-1] if values else quantity if currency == "CHF" else None
            if balance is not None:
                accounts.append({"kind": "account", "name": f"Account …{identifier[-4:]}",
                                 "value": balance, "as_of": as_of})
            continue
        isin = next((found for value in [cell("isin"), *row] for found in _ISIN.findall(value.upper())
                     if isin_valid(found)), "")
        valor = identifier if re.fullmatch(r"\d{5,10}", identifier) else ""
        symbol = cell("symbol").upper()
        if not quantity or not (isin or symbol or valor):
            continue                                   # totals, cash and section headings

        value_chf = parse_amount(cell("value_chf"))
        if value_chf is None:
            value_chf = _base_value(values, columns, cell, quantity, currency, percent)
        price = parse_amount(cell("price").rstrip("% ")) or 0.0
        position = positions.setdefault(isin or valor or symbol, {
            "isin": isin, "valor": valor, "symbol": "" if isin or valor else symbol,
            "name": (cell("name") or symbol or isin or valor)[:80], "quantity": 0.0, "currency": currency,
            "asset_class": _asset_class(cell("kind")), "quotation": "", "as_of": as_of,
            "_chf": 0.0, "_cost": 0.0, "_costed": 0.0})
        position["quantity"] += quantity               # the same title can be listed per custody account
        position["_chf"] += value_chf
        if price:
            position["_price"] = price
        cost_text = cell("cost") or (cell("cost_chf") if currency == "CHF" else "")
        cost = parse_amount(cost_text.rstrip("% "))
        if cost:
            position["_cost"] += cost * quantity
            position["_costed"] += quantity
        # Value far below quantity x price also means the price is a percentage of a face amount.
        if percent or cost_text.endswith("%") or (value_chf and price and currency in ("CHF", "USD", "EUR", "GBP")
                                                  and value_chf / (quantity * price) < 0.05):
            position["quotation"] = "percent"
    for position in positions.values():
        chf, cost, costed = position.pop("_chf"), position.pop("_cost"), position.pop("_costed")
        price = position.pop("_price", 0.0)
        if not chf and price and position["currency"] == "CHF":
            chf = price * position["quantity"] / (100 if position["quotation"] == "percent" else 1)
        position["statement_price"] = round(chf / position["quantity"], 6) if chf else None
        position["cost_price"] = round(cost / costed, 6) if costed else None
    return list(positions.values()), accounts


def parse_depot_csv(text: str) -> list[dict]:
    return parse_depot(text)[0]


def securities_statement(text: str) -> dict:
    holdings, accounts = parse_depot(text)
    if holdings:
        return {"holdings": holdings, "assets": accounts, "warnings": [], "structured": True}
    header = _depot_header(text)
    if header and _is_trade_list(header[2]):
        return {"holdings": [], "warnings": ["This looks like a list of trades, not of current positions. "
                                             "Export the depot overview instead."]}
    holdings, seen = [], set()
    lines = text.splitlines()
    for i, line in enumerate(lines):
        for isin in _ISIN.findall(line):
            if isin in seen or not isin_valid(isin):
                continue
            seen.add(isin)
            block = " ".join(lines[max(0, i - 1): i + 2])
            qty = re.search(r"(?:anzahl|stück|stk\.?|qty|menge)\D{0,10}([\d'’]+(?:\.\d+)?)", block, re.I)
            before = line.split(isin)[0].strip()
            if not qty:
                qty = re.match(r"\s*([\d'’]+(?:\.\d+)?)\s+\D", line)
            name = re.sub(r"^\s*[\d'’.]+\s+", "", before).strip(" |;,-") or lines[max(0, i - 1)].strip()[:80]
            currency = re.search(r"\b(CHF|USD|EUR|GBP)\b", block)
            holdings.append({"isin": isin, "name": name[:80], "symbol": "",
                             "quantity": parse_amount(qty.group(1)) if qty else None,
                             "currency": currency.group(1) if currency else "CHF"})
    warnings = []
    if any(h["quantity"] is None for h in holdings):
        warnings.append("Some quantities could not be read; please fill them in.")
    if not holdings:
        warnings.append("No ISINs found.")
    return {"holdings": holdings, "warnings": warnings}


def insurance_policy(text: str) -> dict:
    lowered = text.lower()
    kinds = [("health_basic", ["kvg", "obligatorische krankenpflege", "grundversicherung", "franchise"]),
             ("health_supplementary", ["vvg", "zusatzversicherung"]),
             ("liability", ["privathaftpflicht"]), ("household", ["hausrat"]),
             ("life", ["todesfall", "lebensversicherung"]), ("disability", ["erwerbsunfähigkeit"]),
             ("legal", ["rechtsschutz"]), ("vehicle", ["motorfahrzeug", "fahrzeugversicherung"]),
             ("building", ["gebäudeversicherung"])]
    found = [k for k, words in kinds if any(w in lowered for w in words)] or ["other"]
    if {"liability", "household"} <= set(found):          # usually one policy in Switzerland
        found = ["household_liability"] + [k for k in found if k not in ("liability", "household")]
    provider = next((p for p in INSURERS if p.lower() in lowered), "")
    yearly = amount_after(text, r"jahresprämie", r"prämie pro jahr", r"jährliche prämie", r"total jahr")
    monthly = amount_after(text, r"monatsprämie", r"prämie pro monat", r"total pro monat", r"monatlich")
    premium = yearly or (monthly * 12 if monthly else None)
    franchise = amount_after(text, r"franchise", minimum=0) if "health_basic" in found else None
    warnings = [] if premium else ["Premium not found; please enter it."]
    if len(found) > 1:
        warnings.append(f"The policy mentions several covers ({', '.join(found)}); "
                        "one record was created for the first.")
    return {"insurances": [{"kind": found[0], "provider": provider, "premium_year": premium,
                            "franchise": franchise}], "warnings": warnings}


PARSERS = {
    "purchase_contract": purchase_contract,
    "bank_statement": bank_statement,
    "salary_certificate": salary_certificate,
    "pillar3a": pillar3a,
    "pension_certificate": pension_certificate,
    "securities_statement": securities_statement,
    "insurance_policy": insurance_policy,
}
