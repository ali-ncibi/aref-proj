from __future__ import annotations

import re

# Small word lists are enough for a question. They only choose the answer
# language; they never decide what the agent says.
FRENCH_WORDS = frozenset(
    """
    je j ai mon ma mes moi nous vous il elle ils elles le la les un une des du de
    est sont et ou mais pour par avec sans sur dans en au aux ce ces cette qui que
    quel quelle quels quelles combien quand comment pourquoi puis-je peux dois
    dois-je faut il y a mon commande livraison jours euros retour colis
    """.split()
)
ENGLISH_WORDS = frozenset(
    """
    i my me we you he she it they the a an and or but for with without on in at
    to from of is are was were be been do does did can could should would what
    which who when where why how much many order delivery days euros return
    package damaged coffee shipping
    """.split()
)

FRENCH_LETTERS = re.compile(r"[àâçéèêëîïôùûüÿœ]")
WORDS = re.compile(r"[a-zà-ÿ']+", re.IGNORECASE)


def detect_language(text: str) -> str:
    """Return 'fr' or 'en' for a question. English is the fallback."""
    lowered = text.lower()
    words = WORDS.findall(lowered)
    french = sum(1 for word in words if word in FRENCH_WORDS)
    english = sum(1 for word in words if word in ENGLISH_WORDS)
    if french > english:
        return "fr"
    if english > french:
        return "en"
    return "fr" if FRENCH_LETTERS.search(lowered) else "en"


def language_rule(language: str) -> str:
    """An explicit instruction: 'same language' alone lets small models drift."""
    name = "French" if language == "fr" else "English"
    return (
        f"The user's question is in {name}. Write the full answer in {name}, including "
        f"headings and lists. Do not answer in another language, even when the question "
        f"names a country or a foreign word."
    )
