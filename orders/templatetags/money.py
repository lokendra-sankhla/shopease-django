from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django import template

register = template.Library()


def _group_indian(digits):
    """'456789' -> '4,56,789' (last 3 digits, then groups of 2)."""
    if len(digits) <= 3:
        return digits

    head, tail = digits[:-3], digits[-3:]
    groups = []

    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]

    if head:
        groups.insert(0, head)

    return ",".join(groups + [tail])


@register.filter
def inr(value, decimals="-2"):
    """
    A number in the Indian grouping: 456789 -> 4,56,789 and 1234567.5 -> 12,34,567.50

    {{ amount|inr }}      "-2": no decimals for a whole amount (4,56,789), else 2 decimals
    {{ amount|inr:"2" }}  always 2 decimals (4,56,789.00), used on bills

    The rupee sign is not added, so templates keep writing it themselves.
    """
    if value is None or value == "":
        return ""

    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return value

    always = str(decimals) == "2"

    number = number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if number < 0 else ""
    whole, _, fraction = f"{abs(number):.2f}".partition(".")

    text = _group_indian(whole)

    if always or fraction != "00":
        text += "." + fraction

    return sign + text
