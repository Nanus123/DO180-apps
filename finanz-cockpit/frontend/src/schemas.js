const year = new Date().getFullYear();
const today = new Date().toISOString().slice(0, 10);

export const SCHEMAS = {
  income: {
    title: "Income", defaults: { year, kind: "salary" },
    hint: "Yearly figures. For a salary, net is Lohnausweis figure 11; gross only is estimated.",
    fields: [["year", "Year", "int"], ["kind", "Type", "select", [["salary", "Salary"], ["bonus", "Bonus"], ["self_employment", "Self-employment"], ["side", "Side job"], ["dividend", "Dividends"], ["interest", "Interest"], ["other", "Other"]]],
      ["employer", "Employer / source", "text"], ["gross", "Gross", "money"], ["net", "Net", "money"], ["bvg_contrib", "BVG contribution", "money"]],
  },
  deductions: {
    title: "Deductions", defaults: { year, kind: "pillar3a" }, hint: "Tax-relevant payments for a year.",
    fields: [["year", "Year", "int"], ["kind", "Type", "select", [["pillar3a", "Pillar 3a"], ["bvg_buyin", "Pension fund buy-in"], ["childcare", "Childcare"], ["commute", "Commuting"], ["education", "Further education"], ["donations", "Donations"], ["medical_costs", "Medical costs (self-paid)"], ["debt_interest", "Debt / mortgage interest"], ["asset_management", "Securities management fees"], ["property_maintenance", "Property maintenance"], ["rental_value", "Imputed rental value (Eigenmietwert)"], ["other_deductions", "Other"]]],
      ["amount", "Amount", "money"], ["note", "Note", "text"]],
  },
  assets: {
    title: "Accounts, pension & property", defaults: { kind: "account", as_of: today },
    hint: "Balances as of a date. Securities belong under Holdings.",
    fields: [["kind", "Type", "select", [["account", "Bank account"], ["cash", "Cash"], ["3a", "Pillar 3a"], ["pk", "Pension fund (BVG)"], ["vested", "Vested benefits"], ["property", "Property in Switzerland (tax value)"], ["property_abroad", "Property abroad (estimated value)"], ["vehicle", "Vehicle"], ["debt", "Debt / mortgage"], ["other", "Other"]]],
      ["name", "Name", "text"], ["value", "Value", "money"], ["as_of", "As of", "date"], ["buyin_potential", "BVG buy-in potential", "money"], ["annual_contribution", "BVG savings per year", "money"]],
  },
  holdings: {
    title: "Holdings", defaults: { currency: "CHF", asset_class: "equity" },
    hint: "SIX tickers end in .SW (NESN.SW). With only an ISIN, “Refresh prices” looks up the ticker.",
    fields: [["name", "Name", "text"], ["symbol", "Ticker", "text"], ["isin", "ISIN", "text"], ["valor", "Valor number", "text"], ["quantity", "Quantity", "number"], ["cost_price", "Avg. purchase price", "number"], ["currency", "Currency", "text"],
      ["asset_class", "Class", "select", [["equity", "Equity"], ["bond", "Bond"], ["fund", "Fund"], ["real_estate", "Real estate"], ["commodity", "Commodity"], ["crypto", "Crypto"], ["other", "Other"]]], ["tv_symbol", "TradingView symbol (optional)", "text"]],
  },
  insurances: {
    title: "Insurance policies", defaults: { kind: "", insured: "self" }, hint: "Yearly premiums.",
    fields: [["kind", "Type", "select", [["", "Choose a type"], ["health_basic", "Health (KVG)"], ["health_supplementary", "Health supplementary (VVG)"], ["liability", "Personal liability"], ["household", "Household contents"], ["household_liability", "Household + personal liability"], ["life", "Term life"], ["disability", "Disability"], ["daily_allowance", "Daily allowance"], ["accident", "Accident"], ["legal", "Legal protection"], ["vehicle", "Vehicle"], ["building", "Building"], ["other", "Other"]]],
      ["provider", "Insurer", "text"], ["premium_year", "Premium per year", "money"], ["franchise", "Franchise", "money"], ["insured", "Insured person (self/child)", "text"]],
  },
  watchlist: {
    title: "Watchlist", defaults: {},
    hint: "Securities you are considering. The advisor knows about them.",
    fields: [["name", "Name", "text"], ["symbol", "Ticker", "text"], ["note", "Why it interests you", "text"], ["tv_symbol", "TradingView symbol (optional)", "text"]],
  },
  transactions: {
    title: "Transactions", defaults: { date: today },
    hint: "Negative amounts are spending. Changing a category teaches the app for next time.",
    fields: [["date", "Date", "date"], ["description", "Description", "text"], ["amount", "Amount", "money"], ["category", "Category", "text"]],
  },
};
