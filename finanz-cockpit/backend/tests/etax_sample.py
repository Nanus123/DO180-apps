"""A made-up e-tax statement, and the barcode sheets a bank would print for it."""
import io
import zlib

import pdf417gen
import pypdfium2
from pdf417gen import encoding
from pdf417gen.compaction.byte import compact_bytes
from pdf417gen.error_correction import compute_error_correction_code_words
from PIL import Image, ImageDraw


def statement(year: int = 2025, bank: str = "Beispielbank", filler: int = 0, bond: bool = False) -> bytes:
    """filler adds sold positions (no tax value), to make the XML span several barcodes."""
    sold = "".join(
        f'<security positionId="{100 + i}" isin="XS{i:010d}" country="CH" currency="CHF" quotationType="PIECE" '
        f'securityCategory="SHARE" securityName="Sold {i * 7919}"/>' for i in range(filler))
    if bond:
        sold += (f'<security positionId="3" isin="CH1234567890" country="CH" currency="CHF" quotationType="PERCENT" '
                 f'securityCategory="BOND" securityName="Bond 1.5%"><taxValue referenceDate="{year}-12-31" '
                 f'quotationType="PERCENT" quantity="10000" balanceCurrency="CHF" unitPrice="101.5" value="10150.00"/>'
                 f'</security>')
    total = 71660 if bond else 61510
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<taxStatement xmlns="http://www.ech.ch/xmlns/eCH-0196/2" minorVersion="22" id="CH0900000000000000471120251231 01"
    creationDate="{year + 1}-01-15T10:00:00" taxPeriod="{year}" periodFrom="{year}-01-01" periodTo="{year}-12-31"
    canton="ZH" totalTaxValue="{total}" totalGrossRevenueA="300.00" totalGrossRevenueB="120.00"
    totalWithHoldingTaxClaim="105.00">
  <institution name="{bank}"/>
  <client clientNumber="4711" firstName="Erika" lastName="Muster"/>
  <listOfBankAccounts totalTaxValue="23000" totalGrossRevenueA="50" totalGrossRevenueB="0" totalWithHoldingTaxClaim="17.50">
    <bankAccount iban="CH9300762011623852957" bankAccountName="Privatkonto" bankAccountCountry="CH"
        bankAccountCurrency="CHF" totalTaxValue="23000" totalGrossRevenueA="50" totalGrossRevenueB="0"
        totalWithHoldingTaxClaim="17.50">
      <taxValue referenceDate="{year}-12-31" balanceCurrency="CHF" balance="23000.00" value="23000.00"/>
      <payment paymentDate="{year}-12-31" name="Zins" amountCurrency="CHF" grossRevenueA="50.00" grossRevenueB="0"
          withHoldingTaxClaim="17.50"/>
    </bankAccount>
  </listOfBankAccounts>
  <listOfExpenses totalExpenses="496.00">
    <expense name="Depotgebuehr" amountCurrency="CHF" expenses="90.00" expenseType="22"/>
    <expense name="Courtage" amountCurrency="CHF" expenses="400.00" expenseType="2"/>
    <expense name="Diverses" amountCurrency="CHF" expenses="6.00" expensesDeductible="6.00" expenseType="37"/>
  </listOfExpenses>
  <listOfSecurities totalTaxValue="{total - 23000}" totalGrossRevenueA="250" totalGrossRevenueB="120"
      totalWithHoldingTaxClaim="87.50" totalLumpSumTaxCredit="0" totalNonRecoverableTax="0"
      totalAdditionalWithHoldingTaxUSA="0" totalGrossRevenueIUP="0" totalGrossRevenueConversion="0">
    <depot depotNumber="1">
      <security positionId="1" isin="CH0038863350" country="CH" currency="CHF" quotationType="PIECE"
          securityCategory="SHARE" securityName="NESTLE N">
        <taxValue referenceDate="{year}-12-31" quotationType="PIECE" quantity="100" balanceCurrency="CHF" unitPrice="85.10" value="8510.00"/>
        <payment paymentDate="{year}-04-20" quotationType="PIECE" quantity="100" amountCurrency="CHF" grossRevenueA="250.00" grossRevenueB="0" withHoldingTaxClaim="87.50"/>
      </security>
      <security positionId="2" isin="IE00B4L5Y983" country="IE" currency="USD" quotationType="PIECE"
          securityCategory="FUND" securityName="World ETF">
        <taxValue referenceDate="{year}-12-31" quotationType="PIECE" quantity="300" balanceCurrency="USD" unitPrice="112.5" exchangeRate="0.8889" value="30000.00"/>
        <payment paymentDate="{year}-06-30" quotationType="PIECE" quantity="300" amountCurrency="USD" grossRevenueA="0" grossRevenueB="120.00" withHoldingTaxClaim="0"/>
      </security>
      {sold}
    </depot>
  </listOfSecurities>
</taxStatement>""".replace(" 01\"", "01\"").encode()


def _numeric(digits: str) -> list[int]:
    value, words = int("1" + digits), []
    while value:
        value, remainder = divmod(value, 900)
        words.append(remainder)
    return words[::-1]


def _macro_symbol(data: bytes, index: int, total: int, columns: int = 13, rows: int = 35, level: int = 4) -> Image.Image:
    """One part of a Macro PDF417 (ISO/IEC 15438): 928, segment index, file ID, ..., 922 on the last."""
    words = [924 if len(data) % 6 == 0 else 901, *compact_bytes(data)]   # byte mode, as for binary data
    control = [928, *_numeric(f"{index:05d}"), 17, 53, 923, 1, *_numeric(str(total))]
    if index == total - 1:
        control.append(922)
    ec = 2 ** (level + 1)
    padding = columns * rows - ec - 1 - len(words) - len(control)
    assert padding >= 0, "part too large for one symbol"
    body = words + [900] * padding + control
    body = [len(body) + 1, *body]
    body += compute_error_correction_code_words(body, level)
    lines = [body[i:i + columns] for i in range(0, len(body), columns)]
    return pdf417gen.render_image(list(encoding.encode_rows(lines, columns, level)), scale=2, ratio=2, padding=12)


def symbols(xml: bytes, size: int = 450) -> list[Image.Image]:
    data = zlib.compress(xml, 9)
    parts = [data[i:i + size] for i in range(0, len(data), size)]
    return [_macro_symbol(part, i, len(parts)) for i, part in enumerate(parts)]


def pdf(xml: bytes, per_sheet: int = 6, turn: int = 90) -> bytes:
    """Laid out as in the official barcode guide: segments stacked on a sheet, the page itself turned."""
    codes = symbols(xml)
    title = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(title).text((80, 80), "E-Steuerauszug", fill="black")
    pages = [title]
    for start in range(0, len(codes), per_sheet):
        sheet, y = Image.new("RGB", (1240, 1754), "white"), 60
        for code in codes[start:start + per_sheet]:
            sheet.paste(code.convert("RGB"), (80, y))
            y += code.height + 40
        pages.append(sheet)
    buffer = io.BytesIO()
    pages[0].save(buffer, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    document = pypdfium2.PdfDocument(buffer.getvalue())
    for index in range(1, len(document)):
        document[index].set_rotation(turn)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()
