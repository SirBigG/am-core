from django.conf import settings
from django.contrib.postgres.search import SearchQuery, SearchRank, TrigramSimilarity
from django.db.models import Case, Count, F, FloatField, IntegerField, OuterRef, Q, Value, When

from core.classifier.localized_display import translated_category_name
from core.classifier.models import CategoryTranslation

from .inputs import MAX_QUERY_LENGTH
from .models import ResourceType, SearchDocument, SearchIndexState
from .sources import normalize, plain, visible_documents


def _localized_category_title_matches(locale, query):
    exact_ids = []
    containing_ids = []
    labels = CategoryTranslation.objects.filter(locale=locale).exclude(value="").values_list("category_id", "value")
    for category_id, label in labels.iterator():
        normalized_label = normalize(plain(label))
        if query in normalized_label:
            containing_ids.append(category_id)
        if query == normalized_label:
            exact_ids.append(category_id)
    return (
        Q(resource_type=ResourceType.CATEGORY, source_id__in=exact_ids),
        Q(resource_type=ResourceType.CATEGORY, source_id__in=containing_ids),
    )


def search_documents(query, *, archive=False, locale=None):
    query = normalize(query)[:MAX_QUERY_LENGTH]
    generation = SearchIndexState.objects.filter(pk=1).values("active_generation")[:1]
    documents = visible_documents(SearchDocument.objects.filter(generation=generation), archive=archive, locale=locale)
    if not query:
        return documents.none()
    tsquery = SearchQuery(query, config="simple", search_type="plain")
    exact_title = Q(normalized_title=query)
    containing_title = Q(normalized_title__contains=query)
    candidates = Q(search_vector=tsquery) | exact_title
    # Both operators have GIN paths. No unbounded icontains scan on bodies.
    if len(query) >= 3:
        candidates |= Q(normalized_title__trigram_similar=query) | containing_title
    if locale and locale != settings.LANGUAGE_CODE:
        documents = documents.annotate(
            localized_category_name=Case(
                When(resource_type=ResourceType.CATEGORY, then=translated_category_name(OuterRef("source_id"), locale))
            )
        )
        localized_exact, localized_containing = _localized_category_title_matches(locale, query)
        candidates |= localized_containing
        exact_title |= localized_exact
        containing_title |= localized_containing
    return (
        documents.filter(candidates)
        .annotate(
            relevance_tier=Case(
                When(exact_title, then=Value(3)),
                When(containing_title, then=Value(2)),
                When(search_vector=tsquery, then=Value(1)),
                default=Value(0),
                output_field=IntegerField(),
            ),
            score=SearchRank(F("search_vector"), tsquery, normalization=32)
            + (
                TrigramSimilarity("normalized_title", query)
                if len(query) >= 3
                else Value(0.0, output_field=FloatField())
            ),
        )
        .order_by("-relevance_tier", "-score", "resource_type", "source_id")
    )


def result_counts(queryset):
    return dict(
        queryset.order_by().values("resource_type").annotate(total=Count("pk")).values_list("resource_type", "total")
    )
