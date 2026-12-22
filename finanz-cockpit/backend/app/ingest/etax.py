"""Swiss electronic tax statement (e-Steuerauszug, standard eCH-0196).

Banks deliver it as XML, or as a PDF whose extra sheets carry the same XML, zlib-compressed and
split over several PDF417 barcodes. Everything here is read locally and needs no language model."""
import zlib
from collections import defaultdict
from pathlib import Path

from defusedxml import ElementTree

from .numbers import parse_amount, parse_date

MAX_XML_BYTES = 30 * 1024 * 1024
MAX_PAGES = 200
_KEYWORDS = ("steuerauszug", "steuerausweis", "steuerverzeichnis", "tax statement", "relevé fiscal",
             "attestation fiscale", "estratto fiscale", "ech-0196")
# Fee types of the standard (its appendix G) that are clearly costs of holding assets: reclaim forms,
# tax lists, affidavits, custody, collection, account keeping, negative interest, numbered account,
# safe deposit box. Trading, advice, all-in and management fees are left for the user to judge.
_DEDUCTIBLE_FEES = {"7", "9", "10", "18", "22", "24", "25", "29", "30", "35"}
_ASSET_CLASS = {"SHARE": "equity", "BOND": "bond", "FUND": "fund", "COINBULL": "commodity",
                "CURRNOTE": "other", "DEVISE": "other"}


class EtaxError(ValueError):
    pass


# --- finding the XML ---------------------------------------------------------------

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def is_statement(xml: bytes) -> bool:
    head = xml[:4000]
    return b"taxStatement" in head and b"eCH-0196" in head


def read(path: Path) -> bytes | None:
    """The statement XML inside a file, or None if the file is not an e-tax statement."""
    suffix = path.suffix.lower()
    if suffix == ".xml":
        with path.open("rb") as handle:
            raw = handle.read(MAX_XML_BYTES + 1)
        return raw if is_statement(raw) and len(raw) <= MAX_XML_BYTES else None
    if suffix == ".pdf":
        return _from_pdf(path)
    return None


def _inflate(parts: list[bytes]) -> bytes | None:
    """Decompress if these parts, in this order, form exactly one complete zlib stream."""
    stream = zlib.decompressobj()
    try:
        xml = stream.decompress(b"".join(parts), MAX_XML_BYTES)
    except zlib.error:
        return None
    return xml if stream.eof else None


def assemble(symbols: list[tuple[int, float, float, bytes]]) -> bytes | None:
    """symbols: (page, x, y, payload). The decoder does not report a barcode's sequence number,
    so parts are ordered by their place on the sheets; zlib's checksum rejects a wrong order."""
    unique = list({s[3]: s for s in symbols}.values())
    orders = (lambda s: (s[0], s[1], s[2]), lambda s: (s[0], s[2], s[1]),
              lambda s: (s[0], -s[1], s[2]), lambda s: (s[0], -s[2], s[1]))
    for key in orders:
        xml = _inflate([s[3] for s in sorted(unique, key=key)])
        if xml is not None:
            return xml
    return None


def _scan(document, pages: list[int], scale: float) -> tuple[list[tuple[int, float, float, bytes]], bool]:
    """Barcodes on these pages, with positions independent of the scale; and whether reading failed."""
    import zxingcpp

    found, failed = [], False
    for index in pages:
        image = document[index].render(scale=scale, grayscale=True).to_pil()
        try:
            codes = zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.PDF417)
        except ValueError:          # the decoder can give up on a page at one size and read it at another
            failed = True
            continue
        for code in codes:
            corner = code.position.top_left
            found.append((index, round(corner.x / scale), round(corner.y / scale), bytes(code.bytes)))
    return found, failed


def _from_pdf(path: Path) -> bytes | None:
    import pypdfium2

    document = pypdfium2.PdfDocument(path)
    try:
        count = min(len(document), MAX_PAGES)
        announced = False
        for index in range(min(count, 5)):
            text = document[index].get_textpage().get_text_range().lower()
            announced = announced or any(word in text for word in _KEYWORDS)
        # Barcode sheets are appended at the end; only scan everything if the file says what it is.
        pages = list(range(count)) if announced else list(range(max(0, count - 2), count))
        symbols: dict[bytes, tuple] = {}
        for scale in (3.0, 4.5, 3.7):
            found, failed = _scan(document, pages, scale)
            if not found and not failed and not symbols:
                return None
            symbols.update({s[3]: s for s in found})      # combine what the different sizes could read
            xml = assemble(list(symbols.values()))
            if xml is not None:
                return xml if is_statement(xml) else None
            pages = list(range(count))
        if not announced:
            return None                   # an unrelated barcode in some other document
        raise EtaxError(f"Found {len(symbols)} barcodes but could not assemble them into a tax statement. "
                        "Use the original PDF from your bank, not a print or scan.")
    finally:
        document.close()


# --- reading the XML ---------------------------------------------------------------

def _children(node, *names):
    """All descendants along a path of element names, ignoring namespaces."""
    nodes = [node]
    for name in names:
        nodes = [child for n in nodes for child in n if _local(child.tag) == name]
    return nodes


def _number(node, attribute) -> float | None:
    value = node.get(attribute)
    return parse_amount(value) if value not in (None, "") else None


def _total(node, attribute) -> float:
    return _number(node, attribute) or 0.0


def _latest_value(node) -> tuple[object | None, str | None]:
    values = [(parse_date(v.get("referenceDate")), v) for v in _children(node, "taxValue")]
    values = [(day or "", v) for day, v in values]
    if not values:
        return None, None
    day, newest = max(values, key=lambda pair: pair[0])
    return newest, day or None


def _chf(node) -> float | None:
    value = _number(node, "value")
    if value is None and _number(node, "balance") is not None:
        value = _number(node, "balance") * (_number(node, "exchangeRate") or 1)
    return value


def _income(node) -> tuple[float, float]:
    """(gross revenue, withholding-tax claim) of all payments below an account or security."""
    payments = _children(node, "payment")
    gross = 0.0
    for payment in payments:
        amount = _total(payment, "grossRevenueA") + _total(payment, "grossRevenueB")
        # Negative income from discounted bonds is not part of the statement's totals.
        gross += max(amount, 0) if payment.get("iup") in ("true", "1") else amount
    return gross, sum(_total(p, "withHoldingTaxClaim") for p in payments)


def parse(xml: bytes) -> tuple[dict, dict]:
    """Return (records per table, summary) for one statement."""
    try:
        root = ElementTree.fromstring(xml)
    except Exception as exc:
        raise EtaxError("The tax statement XML could not be read.") from exc
    if _local(root.tag) != "taxStatement":
        raise EtaxError("This XML is not an eCH-0196 tax statement.")

    period_end = parse_date(root.get("periodTo"))
    year = int(root.get("taxPeriod") or (period_end or "0")[:4] or 0)
    if not year:
        raise EtaxError("The tax statement does not say which year it is for.")
    period_end = period_end or f"{year}-12-31"
    institutions = _children(root, "institution")
    bank = (institutions[0].get("name") if institutions else "") or "Bank"
    clients = _children(root, "client")
    number = clients[0].get("clientNumber") if clients else ""
    source = f"{bank} {number}".strip()

    records = {"assets": [], "holdings": [], "income": [], "deductions": []}
    revenue: dict[str, float] = defaultdict(float)
    withholding = 0.0

    for account in _children(root, "listOfBankAccounts", "bankAccount"):
        identifier = (account.get("iban") or account.get("bankAccountNumber") or "").replace(" ", "")
        value, day = _latest_value(account)
        balance = _chf(value) if value is not None else _number(account, "totalTaxValue")
        if balance is not None and not account.get("closingDate"):
            # Same naming as the bank-export reader, so both update one account.
            name = f"Account …{identifier[-4:]}" if identifier else f"{bank} account"
            records["assets"].append({"kind": "account", "name": name, "value": balance,
                                      "as_of": day or period_end, "note": bank})
        gross, claim = _income(account)
        revenue["interest"] += gross
        withholding += claim

    positions: dict[str, dict] = {}
    for security in _children(root, "listOfSecurities", "depot", "security"):
        category = (security.get("securityCategory") or "").upper()
        gross, claim = _income(security)
        revenue["interest" if category == "BOND" else "dividend"] += gross
        withholding += claim
        value, day = _latest_value(security)
        if value is None:
            continue
        quantity, chf = _number(value, "quantity"), _chf(value)
        if not quantity:
            continue                      # sold during the year: income counts, the position does not
        isin = (security.get("isin") or "").strip().upper()
        name = (security.get("securityName") or isin or security.get("valorNumber") or "Security")[:80]
        key = isin or f"{name}/{security.get('valorNumber')}"
        row = positions.setdefault(key, {
            "isin": isin, "valor": security.get("valorNumber") or "", "name": name, "symbol": "",
            "quantity": 0.0, "_chf": 0.0,
            "currency": security.get("currency") or "CHF",
            # Bonds are often counted as a face amount with a price in percent.
            "quotation": "percent" if value.get("quotationType") == "PERCENT" else "",
            "asset_class": _ASSET_CLASS.get(category, "other"), "as_of": day or period_end})
        row["quantity"] += quantity       # the same title can sit in several custody accounts
        row["_chf"] += chf or 0.0
    for row in positions.values():
        chf = row.pop("_chf")
        row["statement_price"] = round(chf / row["quantity"], 6) if chf else None
        records["holdings"].append(row)

    debt_interest = 0.0
    for account in _children(root, "listOfLiabilities", "liabilityAccount"):
        identifier = (account.get("iban") or account.get("bankAccountNumber") or "").replace(" ", "")
        value, day = _latest_value(account)
        balance = _chf(value) if value is not None else _number(account, "totalTaxValue")
        if balance:
            records["assets"].append({"kind": "debt", "name": f"Loan …{identifier[-4:]}" if identifier else
                                      f"{bank} loan", "value": abs(balance), "as_of": day or period_end,
                                      "note": bank})
        debt_interest += abs(_income(account)[0])

    expenses, other_fees = 0.0, 0.0
    for expense in _children(root, "listOfExpenses", "expense"):
        deductible = _number(expense, "expensesDeductible")
        if deductible is None:
            deductible = _total(expense, "expenses") if expense.get("expenseType") in _DEDUCTIBLE_FEES else 0.0
        expenses += deductible
        other_fees += max(_total(expense, "expenses") - deductible, 0)

    for kind, amount in revenue.items():
        if round(amount, 2) > 0:
            records["income"].append({"year": year, "kind": kind, "employer": source,
                                      "gross": round(amount, 2), "net": round(amount, 2),
                                      "note": "e-tax statement"})
    for kind, amount in (("asset_management", expenses), ("debt_interest", debt_interest)):
        if round(amount, 2) > 0:
            records["deductions"].append({"year": year, "kind": kind, "amount": round(amount, 2),
                                          "note": source})

    # The statement carries its own totals: use them to notice anything this reader missed.
    listed = _total(root, "totalGrossRevenueA") + _total(root, "totalGrossRevenueB")
    summary = {
        "bank": bank, "year": year, "period_end": period_end,
        "tax_value": _number(root, "totalTaxValue"),
        "gross_revenue": round(sum(revenue.values()), 2), "stated_gross_revenue": round(listed, 2),
        "withholding_claim": round(_number(root, "totalWithHoldingTaxClaim") or withholding, 2),
        "positions": len(records["holdings"]),
        "accounts": sum(1 for a in records["assets"] if a["kind"] == "account"),
        "missing_isin": sum(1 for h in records["holdings"] if not h["isin"]),
        "missing_value": sum(1 for h in records["holdings"] if h["statement_price"] is None),
        "other_fees": round(other_fees, 2),
    }
    return records, summary


def describe(records: dict, summary: dict) -> str:
    """Readable text for the document view and the advisor. No client name or account numbers."""
    lines = [f"Electronic tax statement {summary['year']} from {summary['bank']}",
             f"Total tax value CHF {summary['tax_value'] or 0:,.2f}; gross investment income "
             f"CHF {summary['gross_revenue']:,.2f}; withholding tax to reclaim CHF {summary['withholding_claim']:,.2f}."]
    for row in records["holdings"]:
        value = (row["statement_price"] or 0) * row["quantity"]
        lines.append(f"{row['name']} ({row['isin'] or 'no ISIN'}): {row['quantity']:g} units, CHF {value:,.2f}")
    for row in records["deductions"]:
        lines.append(f"Deductible {row['kind'].replace('_', ' ')}: CHF {row['amount']:,.2f}")
    if summary["other_fees"]:
        lines.append(f"Fees not counted as deductible: CHF {summary['other_fees']:,.2f}")
    return "\n".join(lines)
