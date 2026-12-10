from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.db.models import Count, Max, Min, Q
from django.db.models.functions import Greatest, Least

from core.posts.models import CategoryAttributeFieldType, PostAttributeValue

DECIMAL_PARSE_ERRORS = (InvalidOperation, ValueError)
CHOICE_TYPES = (CategoryAttributeFieldType.SELECT, CategoryAttributeFieldType.MULTISELECT)
NUMBER_TYPES = (
    CategoryAttributeFieldType.INTEGER,
    CategoryAttributeFieldType.DECIMAL,
    CategoryAttributeFieldType.RANGE,
)


def apply_category_attribute_filters(queryset, category, params, *, fields=None):
    if fields is None:
        fields = public_category_filter_fields(category)
    for field in fields:
        if field.field_type in CHOICE_TYPES:
            values = [value for value in params.getlist(_param_name(field)) if value]
            if values:
                queryset = queryset.filter(
                    pk__in=PostAttributeValue.objects.filter(
                        category=category,
                        field=field,
                        choice__value__in=values,
                    ).values("post_id")
                )
        elif field.field_type == CategoryAttributeFieldType.BOOLEAN:
            value = params.get(_param_name(field))
            if value in ("0", "1"):
                queryset = queryset.filter(
                    pk__in=PostAttributeValue.objects.filter(
                        category=category,
                        field=field,
                        value_boolean=value == "1",
                    ).values("post_id")
                )
        elif field.field_type in NUMBER_TYPES:
            queryset = _apply_number_filter(queryset, category, field, params)
    return queryset


def build_category_attribute_filters(category, queryset, params, *, fields=None):
    fields = list(public_category_filter_fields(category) if fields is None else fields)
    post_ids = queryset.values("pk")
    indexed_values = PostAttributeValue.objects.filter(post_id__in=post_ids)
    category_values = indexed_values.filter(category=category)
    choices = _choice_options(indexed_values, [field.pk for field in fields if field.field_type in CHOICE_TYPES])
    booleans = _boolean_options(
        category_values, [field.pk for field in fields if field.field_type == CategoryAttributeFieldType.BOOLEAN]
    )
    numbers = _number_bounds(category_values, [field.pk for field in fields if field.field_type in NUMBER_TYPES])
    filters = []
    for field in fields:
        if field.field_type in CHOICE_TYPES:
            options = choices[field.pk]
            if options:
                selected = params.getlist(_param_name(field))
                filters.append(
                    {
                        "key": field.key,
                        "param": _param_name(field),
                        "input_id": _param_name(field),
                        "label": field.label,
                        "field_type": field.field_type,
                        "options": options,
                        "selected": selected,
                    }
                )
        elif field.field_type == CategoryAttributeFieldType.BOOLEAN:
            options = booleans[field.pk]
            if options:
                filters.append(
                    {
                        "key": field.key,
                        "param": _param_name(field),
                        "input_id": _param_name(field),
                        "label": field.label,
                        "field_type": field.field_type,
                        "options": options,
                        "selected": params.get(_param_name(field), ""),
                    }
                )
        elif field.field_type in NUMBER_TYPES:
            bounds = numbers.get(field.pk)
            if bounds:
                filters.append(
                    {
                        "key": field.key,
                        "label": field.label,
                        "field_type": field.field_type,
                        "unit": field.unit,
                        "min_param": f"{_param_name(field)}_min",
                        "max_param": f"{_param_name(field)}_max",
                        "input_id": f"{_param_name(field)}_min",
                        "available_min": _format_decimal(bounds["min"], field.decimal_places),
                        "available_max": _format_decimal(bounds["max"], field.decimal_places),
                        "selected_min": params.get(f"{_param_name(field)}_min", ""),
                        "selected_max": params.get(f"{_param_name(field)}_max", ""),
                    }
                )
    return filters


def public_category_filter_fields(category):
    return (
        category.attribute_fields.filter(is_active=True, is_filterable=True, is_public=True)
        .only("category_id", "field_type", "key", "label", "unit", "decimal_places")
        .order_by("group__sort_order", "sort_order", "label")
    )


def _choice_options(indexed_values, field_ids):
    rows = (
        indexed_values.filter(field_id__in=field_ids, choice__is_active=True, choice__is_public=True)
        .values("field_id", "choice__value", "choice__label")
        .annotate(count=Count("pk"))
        .order_by("choice__sort_order", "choice__label")
    )
    by_field = defaultdict(list)
    for row in rows:
        by_field[row["field_id"]].append(
            {"value": row["choice__value"], "label": row["choice__label"], "count": row["count"]}
        )
    return by_field


def _boolean_options(indexed_values, field_ids):
    rows = (
        indexed_values.filter(field_id__in=field_ids, value_boolean__isnull=False)
        .values("field_id", "value_boolean")
        .annotate(count=Count("pk"))
        .order_by("value_boolean")
    )
    labels = {True: "Так", False: "Ні"}
    by_field = defaultdict(list)
    for row in rows:
        value = row["value_boolean"]
        by_field[row["field_id"]].append(
            {"value": "1" if value else "0", "label": labels[value], "count": row["count"]}
        )
    return by_field


def _number_bounds(indexed_values, field_ids):
    rows = (
        indexed_values.filter(field_id__in=field_ids)
        .values("field_id")
        .annotate(
            lower=Min(Least("value_number", "value_number_min")),
            upper=Max(Greatest("value_number", "value_number_max")),
        )
        .order_by()
    )
    return {
        row["field_id"]: {
            "min": row["lower"] if row["lower"] is not None else row["upper"],
            "max": row["upper"] if row["upper"] is not None else row["lower"],
        }
        for row in rows
        if row["lower"] is not None or row["upper"] is not None
    }


def _apply_number_filter(queryset, category, field, params):
    min_value = _optional_decimal(params.get(f"{_param_name(field)}_min"))
    max_value = _optional_decimal(params.get(f"{_param_name(field)}_max"))
    if min_value is None and max_value is None:
        return queryset

    value_query = PostAttributeValue.objects.filter(category=category, field=field)
    if field.field_type in (CategoryAttributeFieldType.INTEGER, CategoryAttributeFieldType.DECIMAL):
        if min_value is not None:
            value_query = value_query.filter(value_number__gte=min_value)
        if max_value is not None:
            value_query = value_query.filter(value_number__lte=max_value)
    else:
        if min_value is not None:
            value_query = value_query.filter(Q(value_number_max__gte=min_value) | Q(value_number_min__gte=min_value))
        if max_value is not None:
            value_query = value_query.filter(Q(value_number_min__lte=max_value) | Q(value_number_max__lte=max_value))
    return queryset.filter(pk__in=value_query.values("post_id"))


def _optional_decimal(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except DECIMAL_PARSE_ERRORS:
        return None


def _format_decimal(value, decimal_places):
    if value is None:
        return ""
    if not decimal_places:
        return str(int(value))
    return f"{value:.{decimal_places}f}"


def _param_name(field):
    return f"attr_{field.key}"
