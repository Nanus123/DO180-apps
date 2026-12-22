"""A made-up e-tax statement, and the barcode sheets a bank would print for it."""
import io
import zlib

import pdf417gen
from pdf417gen import encoding
from pdf417gen.compaction import compact
from pdf417gen.error_correction import compute_error_correction_code_words
from PIL import Image, ImageDraw


def statement(year: int = 2025, bank: str = "Beispielbank", filler: int = 0) -> bytes:
    """filler adds sold positions (no tax value), to make the XML span several barcodes."""
    sold = "".join(
        f'<security positionId="{100 + i}" isin="XX{i:010d}" securityCategory="SHARE" securityName="Sold {i * 7919}" '
        f'currency="CHF"/>' for i in range(filler))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<taxStatement xmlns="http://www.ech.ch/xmlns/eCH-0196/2" minorVersion="22" taxPeriod="{year}"
    periodFrom="{year}-01-01" periodTo="{year}-12-31" canton="ZH" totalTaxValue="61510.00"
    totalGrossRevenueA="300.00" totalGrossRevenueB="120.00" totalWithHoldingTaxClaim="105.00">
  <institution name="{bank}"/>
  <client clientNumber="4711" firstName="Erika" lastName="Muster"/>
  <listOfBankAccounts>
    <bankAccount iban="CH93 0076 2011 6238 5295 7" bankAccountCurrency="CHF">
      <taxValue referenceDate="{year}-12-31" balanceCurrency="CHF" balance="23000.00" value="23000.00"/>
      <payment paymentDate="{year}-12-31" name="Zins" grossRevenueA="50.00" grossRevenueB="0" withHoldingTaxClaim="17.50"/>
    </bankAccount>
  </listOfBankAccounts>
  <listOfSecurities>
    <depot depotNumber="1">
      <security positionId="1" isin="CH0038863350" currency="CHF" securityCategory="SHARE" securityName="NESTLE N">
        <taxValue referenceDate="{year}-12-31" quotationType="PIECE" quantity="100" unitPrice="85.10" value="8510.00"/>
        <payment paymentDate="{year}-04-20" grossRevenueA="250.00" grossRevenueB="0" withHoldingTaxClaim="87.50"/>
      </security>
      <security positionId="2" isin="IE00B4L5Y983" currency="USD" securityCategory="FUND" securityName="World ETF">
        <taxValue referenceDate="{year}-12-31" quotationType="PIECE" quantity="300" unitPrice="112.5" exchangeRate="0.8889" value="30000.00"/>
        <payment paymentDate="{year}-06-30" grossRevenueA="0" grossRevenueB="120.00" withHoldingTaxClaim="0"/>
      </security>
      {sold}
    </depot>
  </listOfSecurities>
  <listOfExpenses>
    <expense name="Depotgebuehr" amount="96.00" expenses="96.00" expensesDeductible="90.00"/>
  </listOfExpenses>
</taxStatement>""".encode()


def _numeric(digits: str) -> list[int]:
    value, words = int("1" + digits), []
    while value:
        value, remainder = divmod(value, 900)
        words.append(remainder)
    return words[::-1]


def _macro_symbol(data: bytes, index: int, total: int, columns: int = 13, level: int = 4) -> Image.Image:
    """One part of a Macro PDF417 (ISO/IEC 15438): 928, segment index, file ID, ..., 922 on the last."""
    words = list(compact(data))
    control = [928, *_numeric(f"{index:05d}"), 17, 53, 923, 1, *_numeric(str(total))]
    if index == total - 1:
        control.append(922)
    ec = 2 ** (level + 1)
    padding = [900] * ((-(len(words) + len(control) + 1 + ec)) % columns)
    body = words + padding + control
    body = [len(body) + 1, *body]
    body += compute_error_correction_code_words(body, level)
    rows = [body[i:i + columns] for i in range(0, len(body), columns)]
    return pdf417gen.render_image(list(encoding.encode_rows(rows, columns, level)), scale=2, padding=20)


def symbols(xml: bytes, size: int = 450) -> list[Image.Image]:
    data = zlib.compress(xml, 9)
    parts = [data[i:i + size] for i in range(0, len(data), size)]
    return [_macro_symbol(part, i, len(parts)) for i, part in enumerate(parts)]


def pdf(xml: bytes, per_sheet: int = 3) -> bytes:
    """A landscape PDF: a title page, then barcode sheets with the parts side by side."""
    codes = symbols(xml)
    pages = [Image.new("RGB", (1754, 1240), "white")]
    ImageDraw.Draw(pages[0]).text((80, 80), "E-Steuerauszug", fill="black")
    for start in range(0, len(codes), per_sheet):
        sheet, x = Image.new("RGB", (1754, 1240), "white"), 60
        for code in codes[start:start + per_sheet]:
            turned = code.convert("RGB").rotate(90, expand=True)
            sheet.paste(turned, (x, 80))
            x += turned.width + 60
        pages.append(sheet)
    buffer = io.BytesIO()
    pages[0].save(buffer, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    return buffer.getvalue()
