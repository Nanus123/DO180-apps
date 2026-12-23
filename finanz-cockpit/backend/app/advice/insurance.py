"""Insurance gap check for a household in Canton Zurich."""


def checklist(facts: dict, insurances: list[dict], assets: list[dict], children: list[dict]) -> list[dict]:
    have = {i["kind"] for i in insurances}
    if "household_liability" in have:
        have |= {"household", "liability"}
    out = []
    owns_home = bool(facts.get("owns_home")) or any(a["kind"] == "property" for a in assets)
    mortgage = any(a["kind"] == "debt" for a in assets)
    self_employed = facts.get("employment") == "self"
    dependants = bool(children)

    def item(kind, title, priority, why, tip=""):
        out.append({"kind": kind, "title": title, "priority": priority, "covered": kind in have,
                    "why": why, "tip": tip})

    item("health_basic", "Basic health insurance (KVG)", "mandatory",
         "Compulsory for every resident. Benefits are identical at every insurer; only price and model differ.",
         "Compare on priminfo.admin.ch each October; switch by 30 November.")
    item("liability", "Personal liability", "essential",
         "One accident involving another person can cost more than everything you own.",
         "A shared policy usually covers the whole household, including children.")
    item("household", "Household contents", "essential",
         "Covers fire, water and theft. Not compulsory in Zurich, so it is easy to miss.")
    if owns_home:
        item("building", "Building insurance (GVZ)", "mandatory",
             "In Canton Zurich, fire and natural-hazard cover through GVZ is compulsory for buildings.",
             "Add private water-damage and building-liability cover; consider earthquake cover.")
    if dependants or mortgage:
        item("life", "Term life insurance (risk only)", "essential",
             "Protects your family or mortgage if an income disappears.",
             "Choose pure term cover. Keep saving and insurance separate; check what your pension fund already pays. "
             "Unmarried partners receive no AHV survivor pension and must often be named to the pension fund.")
    item("disability", "Disability income cover", "essential" if self_employed or dependants else "recommended",
         "IV and pension benefits after illness are often far below your salary.",
         "Read the disability pension on your pension certificate before buying anything.")
    if self_employed:
        item("daily_allowance", "Daily sickness allowance", "essential",
             "Self-employed people receive no continued salary when ill.")
    hours = facts.get("hours_per_week")
    if hours is not None and hours != "" and float(hours) < 8:
        item("accident", "Accident cover in your health policy", "mandatory",
             "Below 8 hours a week for one employer you are not covered for non-work accidents.",
             "Include accident cover in your KVG policy.")
    item("legal", "Legal protection", "optional", "Useful for tenancy, employment and traffic disputes.")
    item("health_supplementary", "Supplementary health cover", "optional",
         "Dental for children, alternative medicine or private wards. Insurers may refuse applicants.",
         "For a baby, apply before birth: no health questions are asked then.")
    return out
