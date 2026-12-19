"""Pure presentation of recorded daily ranges.

No interpolation or price inference.
"""

from decimal import ROUND_CEILING, Decimal


def price_label(value):
    return f"{Decimal(value):,.2f}".replace(",", "\u00a0").replace(".", ",")


def price_chart(group):
    rows = sorted((dict(row) for row in group.get("history", [])), key=lambda row: row["day"])
    unit = "грн" if group.get("currency_code") == "UAH" else (group.get("currency_code") or "валюта не вказана")
    result = {
        "rows": rows,
        "unit": unit,
        "enough": len(rows) >= 2,
        "low": price_label(group["min"]),
        "high": price_label(group["max"]),
        "updated_at": group.get("updated_at"),
        "offer_count": group.get("offer_count", 0),
    }
    if not rows:
        return result
    start, end = group["start"], group["end"]
    span = max((end - start).days, 1)
    maximum = max(Decimal(row["max"]) for row in rows)
    # A zero baseline and three labelled ticks; upper bound always contains every point.
    top = max(Decimal("1"), (maximum / 2).to_integral_value(rounding=ROUND_CEILING) * 2)
    left = max(100, min(300, len(price_label(top) + " " + unit) * 9 + 16))
    result["left"], result["label_x"] = left, left - 10
    result["ticks"] = [{"y": y, "label": price_label(value)} for y, value in ((20, top), (105, top / 2), (190, 0))]
    result["start"], result["end"] = start, end
    segments = []
    for row in rows:
        row["x"] = round(left + (row["day"] - start).days * (590 - left) / span, 2)
        row["y_low"] = round(190 - float(Decimal(row["min"]) / top * 170), 2)
        row["y_high"] = round(190 - float(Decimal(row["max"]) / top * 170), 2)
        row["x_left"] = round(row["x"] - 4, 2)
        row["y_high_top"] = round(row["y_high"] - 4, 2)
        row["low_label"], row["high_label"] = price_label(row["min"]), price_label(row["max"])
        if not segments or (row["day"] - segments[-1][-1]["day"]).days != 1:
            segments.append([])
        segments[-1].append(row)
    result["segments"] = []
    for segment in segments:
        low = " ".join(f'{r["x"]},{r["y_low"]}' for r in segment)
        high = " ".join(f'{r["x"]},{r["y_high"]}' for r in segment)
        band = low + " " + " ".join(f'{r["x"]},{r["y_high"]}' for r in reversed(segment))
        result["segments"].append({"low": low, "high": high, "band": band, "connected": len(segment) > 1})
    return result
