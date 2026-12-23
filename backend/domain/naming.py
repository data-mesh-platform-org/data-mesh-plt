import re
import unicodedata


def slugify(text: str) -> str:
    """Lowercase ASCII words joined by hyphens: 'Exposição de Crédito' becomes
    'exposicao-de-credito'. A letter only loses its accent; any other character
    separates words. Empty when the text has no letter or digit.

    The one place that turns a name into a repository, path, schema or principal
    name; the frontend's slugify (lib/products.ts) must give the same result."""
    # NFKD splits a letter from its accents, which are then dropped.
    unaccented = re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", text))
    return re.sub(r"[^a-z0-9]+", "-", unaccented.lower()).strip("-")


def snake(text: str) -> str:
    """The slug as Unity Catalog names are written: 'exposicao_de_credito'."""
    return slugify(text).replace("-", "_")
