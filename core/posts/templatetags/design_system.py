from datetime import date, timedelta
from decimal import Decimal

from django import template
from django.utils.text import slugify

from core.posts.price_chart import price_chart

register = template.Library()


@register.inclusion_tag("posts/includes/ui/price_chart.html")
def render_price_chart(group, prefix="price"):
    return {
        "chart": price_chart(group),
        "chart_id": f'{prefix}-{slugify(group.get("currency_code") or "unknown")}',
        "group": group,
    }


@register.simple_tag
def demo_price_chart(state="normal"):
    """Fixed illustrative observations for the DEBUG-only component
    catalogue."""
    start = date(2026, 11, 1)
    values = [(0, 25, 40), (1, 27, 42), (2, 26, 39), (6, 30, 45), (7, 32, 46), (8, 29, 44)]
    if state == "single":
        values = values[:1]
    elif state == "empty":
        values = []
    return {
        "min": Decimal(29),
        "max": Decimal(44),
        "currency_code": "UAH",
        "offer_count": 7,
        "updated_at": start + timedelta(days=8),
        "start": start,
        "end": start + timedelta(days=8),
        "history": [
            {"day": start + timedelta(days=offset), "min": Decimal(low), "max": Decimal(high), "offer_count": 7}
            for offset, low, high in values
        ],
    }
