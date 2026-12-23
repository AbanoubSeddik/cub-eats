"""Structured-output schema Claude must answer in (passed to
`client.beta.messages.parse(output_format=MenuExtraction)`).

The schema constrains the *shape*; it does not make the content
trustworthy. service.sanitize_extraction() re-validates every field
(Decimal prices, length caps, flag allowlist, item cap) before anything is
shown to the restaurant.
"""

from typing import Literal, Optional

from pydantic import BaseModel, Field

Confidence = Literal["high", "medium", "low"]
Flag = Literal[
    "price_unreadable",
    "price_ambiguous",
    "name_unclear",
    "not_eur",
    "possibly_not_food",
]
ALLOWED_FLAGS = set(Flag.__args__)


class ExtractedItem(BaseModel):
    name: str = Field(description="Dish name as printed, plus the size in parentheses when the menu lists several sizes, e.g. 'Pizza Margherita (32 cm)'.")
    price: Optional[str] = Field(description="Price in EUR as a plain decimal string with a dot, e.g. '8.50'. null if no price is readable.")
    description: Optional[str] = Field(description="Short description/ingredients as printed, or null.")
    category: Optional[str] = Field(description="Menu section heading the item appears under (e.g. 'Pizza', 'Drinks'), or null.")
    options: Optional[str] = Field(description="Extras/variants/choices as plain text (e.g. 'Extra cheese +1.00; sauce: garlic or chili'), or null.")
    confidence: Confidence = Field(description="How sure you are that name AND price are transcribed correctly.")
    flags: list[Flag] = Field(description="Problems with this item; empty list if none.")


class MenuExtraction(BaseModel):
    is_menu: bool = Field(description="false if the uploads are not a food/drink menu at all.")
    currency: Optional[str] = Field(description="ISO currency code printed on the menu, e.g. 'EUR', or null if not shown.")
    items: list[ExtractedItem]


# --- Lenient read side --------------------------------------------------
# The strict models above are what we *ask* for. What we accept is looser:
# one odd item (an unknown flag, a numeric price) must not throw away a
# 60-item menu — sanitize_extraction() re-validates every field anyway, and
# drops items it can't use.

class _LooseItem(BaseModel):
    name: str = ""
    price: Optional[str | float | int] = None
    description: Optional[str] = None
    category: Optional[str] = None
    options: Optional[str] = None
    confidence: str = "low"
    flags: list[str] = []


class ParsedExtraction(BaseModel):
    is_menu: bool
    currency: Optional[str] = None
    items: list[_LooseItem] = []


def parse_extraction(text: str) -> ParsedExtraction:
    """Raises ValueError (incl. pydantic.ValidationError / json errors) if
    the envelope itself is unusable; skips individual malformed items."""
    import json

    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    raw_items = data.get("items")
    items = []
    for raw in raw_items if isinstance(raw_items, list) else []:
        try:
            items.append(_LooseItem.model_validate(raw))
        except ValueError:
            continue
    return ParsedExtraction(is_menu=data.get("is_menu"), currency=data.get("currency") if isinstance(data.get("currency"), str) else None, items=items)
