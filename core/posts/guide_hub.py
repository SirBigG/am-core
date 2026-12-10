"""Read-only collection queries; presentation selection belongs to the
caller."""

from django.db.models import Exists, OuterRef, Prefetch

from core.classifier.localized_display import category_display_names
from core.classifier.models import Category, CategoryPresentationMode
from core.posts.models import GuideSection, GuideSectionArticle


def _inactive_category_ancestors(category_path):
    """Include the category itself and every ancestor, at any taxonomy
    depth."""
    prefix = f"{category_path}__" if category_path else ""
    return Category.objects.filter(
        is_active=False,
        tree_id=OuterRef(f"{prefix}tree_id"),
        lft__lte=OuterRef(f"{prefix}lft"),
        rght__gte=OuterRef(f"{prefix}rght"),
    )


def get_public_guide_categories():
    return (
        Category.objects.filter(presentation_mode=CategoryPresentationMode.GUIDE_HUB)
        .alias(has_inactive_category=Exists(_inactive_category_ancestors("")))
        .filter(has_inactive_category=False)
    )


def public_guide_placements():
    return (
        GuideSectionArticle.objects.filter(section__is_active=True, post__status=True)
        .alias(
            hidden_section=Exists(_inactive_category_ancestors("section__category")),
            hidden_post=Exists(_inactive_category_ancestors("post__rubric")),
        )
        .filter(hidden_section=False, hidden_post=False)
    )


def get_public_guide_sections(category_id, *, eligible_posts=None):
    """Return sections with ordered eligible placements in ``public_articles``.

    Both sections and placements order by (sort_order, pk). Empty
    sections are omitted. Post status and the complete owning-category
    ancestry govern eligibility; the referenced post need not belong to
    the hub's category. Presentation mode is deliberately not checked,
    allowing future site defaults to be resolved separately. No URL
    generation, writes or caching occur here.
    """
    articles = public_guide_placements().select_related("post", "post__rubric").order_by("sort_order", "pk")
    if eligible_posts is not None:
        articles = articles.filter(post_id__in=eligible_posts.values("pk"))
    sections = (
        GuideSection.objects.filter(category_id=category_id, is_active=True)
        .alias(has_inactive_category=Exists(_inactive_category_ancestors("category")))
        .filter(has_inactive_category=False)
        .select_related("category")
        .order_by("sort_order", "pk")
        .prefetch_related(Prefetch("articles", queryset=articles, to_attr="public_articles"))
    )
    return [section for section in sections if section.public_articles]


def build_guide_hub_context(category, sections, *, localized=False):
    """Shared rendering data for public pages and authorized saved-content
    previews."""
    from core.posts.localized_views import localized_post_cards

    posts = {article.post_id: article.post for section in sections for article in section.public_articles}
    cards = {post.pk: post for post in localized_post_cards(posts.values())}
    for section in sections:
        section.rendered_posts = [cards[item.post_id] for item in section.public_articles if item.post_id in cards]
    object_list = (
        list(cards.values())
        if localized
        else [{"title": post.title, "absolute_url": post.absolute_url} for post in posts.values() if post.absolute_url]
    )
    return {
        "category": category,
        "guide_sections": sections,
        "guide_menu_items": category_display_names(
            Category.objects.filter(parent_id=category.parent_id, is_active=True)
        ).values("slug", "display_value", "absolute_url"),
        "post_count": len(posts),
        # Dictionaries prevent metadata helpers from generating/saving absent URLs.
        "object_list": object_list,
        "card_posts": object_list,
    }
