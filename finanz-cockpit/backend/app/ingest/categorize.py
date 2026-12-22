"""Transaction categories: your own corrections first, then Swiss merchant rules,
then a small Naive Bayes model trained on your corrections."""
import math
import re
from collections import Counter, defaultdict

CATEGORIES = [
    "Salary", "Other income", "Housing", "Groceries", "Restaurants", "Transport", "Health insurance",
    "Health", "Other insurance", "Taxes", "Pillar 3a", "Investments", "Childcare & kids", "Telecom & media",
    "Utilities", "Shopping", "Travel & leisure", "Cash", "Fees", "Transfer", "Other",
]

_RULES = [
    ("Salary", r"\b(lohn|salär|salaer|salary|gehalt)\b"),
    ("Pillar 3a", r"\b(3a|viac|frankly|finpension|vorsorgestiftung|säule 3)\b"),
    ("Taxes", r"(steueramt|steuerverwaltung|gemeindeverwaltung|staatssteuer|bundessteuer|\bsteuern?\b)"),
    ("Health insurance", r"\b(css|helsana|swica|sanitas|concordia|visana|assura|kpt|atupri|sympany|ökk|groupe mutuel|krankenkasse)\b"),
    ("Other insurance", r"\b(axa|zurich versicherung|mobiliar|allianz|baloise|generali|vaudoise|gvz|versicherung|serafe)\b"),
    ("Housing", r"\b(miete|mietzins|hypothek|liegenschaft|nebenkosten|immobilien|verwaltung ag|stweg|stockwerkeigent)\b"),
    ("Utilities", r"\b(ewz|ekz|strom|werke|wasser|abfall|energie)\b"),
    ("Groceries", r"\b(migros|coop(?! mobile)|denner|aldi|lidl|volg|farmy|spar)\b"),
    ("Restaurants", r"\b(restaurant|cafe|café|bäckerei|starbucks|mcdonald|eat\.ch|uber eats|pizza|takeaway)\b"),
    ("Transport", r"\b(sbb|zvv|parking|parkhaus|tankstelle|shell|bp |avia|mobility|uber|taxi|tcs|strassenverkehrsamt)\b"),
    ("Telecom & media", r"\b(swisscom|sunrise|salt|wingo|yallo|netflix|spotify|disney|apple\.com|google)\b"),
    ("Childcare & kids", r"\b(kita|krippe|hort|tagesfamilie|spielgruppe|musikschule)\b"),
    ("Health", r"\b(apotheke|arzt|dr\. ?med|zahnarzt|praxis|spital|klinik|optik|drogerie)\b"),
    ("Travel & leisure", r"\b(hotel|airbnb|booking|swiss air|easyjet|fitness|kino|ticketcorner)\b"),
    ("Shopping", r"\b(digitec|galaxus|zalando|ikea|manor|jumbo|obi|h&m|zara|amazon|decathlon|globus)\b"),
    ("Investments", r"\b(swissquote|interactive brokers|neon invest|saxo|wertschriften|börsenauftrag)\b"),
    ("Cash", r"\b(bancomat|bargeldbezug|postomat|atm)\b"),
    ("Fees", r"\b(gebühr|spesen|kontoführung|zinsabschluss)\b"),
    ("Transfer", r"\b(übertrag|kontoübertrag|uebertrag|transfer)\b"),
]


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-zäöüéèà]{3,}", text.lower())]


def normalise(description: str) -> str:
    return " ".join(_tokens(description))[:200]


class Categorizer:
    def __init__(self, memory: dict[str, str]):
        self.memory = memory                      # normalised description -> category
        self.word_counts: dict[str, Counter] = defaultdict(Counter)
        self.class_counts: Counter = Counter()
        self.vocabulary: set[str] = set()
        for description, category in memory.items():
            words = description.split()
            self.word_counts[category].update(words)
            self.class_counts[category] += 1
            self.vocabulary.update(words)

    def _bayes(self, words: list[str]) -> str | None:
        known = [w for w in words if w in self.vocabulary]
        if not known or len(self.class_counts) < 2:
            return None
        total = sum(self.class_counts.values())
        scores = {}
        for category, n in self.class_counts.items():
            denom = sum(self.word_counts[category].values()) + len(self.vocabulary)
            scores[category] = math.log(n / total) + sum(
                math.log((self.word_counts[category][w] + 1) / denom) for w in known)
        return max(scores, key=scores.get)

    def categorize(self, description: str, amount: float) -> str:
        key = normalise(description)
        if key in self.memory:
            return self.memory[key]
        lowered = description.lower()
        for category, pattern in _RULES:
            if re.search(pattern, lowered):
                if category == "Salary" and amount < 0:
                    continue
                return category
        return self._bayes(key.split()) or ("Other income" if amount > 0 else "Other")
