"""A domain's schemas in Unity Catalog, one per layer, the same in every catalog.

Bronze holds data as it arrived and silver the domain's working tables: only the
domain works there. Gold holds the tables of its contracts, which others read.
"""

BRONZE = "bronze"
SILVER = "silver"
GOLD = "gold"
LAYERS = (BRONZE, SILVER, GOLD)


def layer_schema(layer: str, domain_schema: str) -> str:
    """`g_riscos` for gold and the domain's `schema_name` `riscos`."""
    return f"{layer[0]}_{domain_schema}"
