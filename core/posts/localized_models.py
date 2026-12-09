from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class LocalizedText(models.Model):
    """Stable identity for the translation of one article or flat page."""

    post = models.ForeignKey("posts.Post", null=True, blank=True, on_delete=models.CASCADE)
    flatpage = models.ForeignKey("flatpages.FlatPage", null=True, blank=True, on_delete=models.CASCADE)
    flatpage_site = models.ForeignKey("sites.Site", null=True, blank=True, on_delete=models.PROTECT)
    locale = models.CharField(max_length=35)
    flatpage_enabled = models.BooleanField(default=False)
    flatpage_live_revision = models.ForeignKey(
        "LocalizedRevision", null=True, blank=True, on_delete=models.RESTRICT, related_name="+"
    )

    class Meta:
        permissions = [("publish_localizedtext", _("Can approve and publish translations"))]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    post__isnull=False,
                    flatpage__isnull=True,
                    flatpage_site__isnull=True,
                    flatpage_live_revision__isnull=True,
                    flatpage_enabled=False,
                )
                | Q(post__isnull=True, flatpage__isnull=False, flatpage_site__isnull=False),
                name="posts_localized_text_single_source",
            ),
            models.UniqueConstraint(fields=("post", "locale"), name="posts_localized_post_locale"),
            models.UniqueConstraint(fields=("flatpage", "flatpage_site", "locale"), name="posts_localized_page_locale"),
        ]

    def __str__(self):
        return f"{self.post or self.flatpage} ({self.locale})"


class OriginalArticle(models.Model):
    post = models.OneToOneField("posts.Post", on_delete=models.CASCADE, related_name="original_editorial")
    current_revision = models.ForeignKey("LocalizedRevision", null=True, on_delete=models.RESTRICT, related_name="+")
    awaiting_first_publication = models.BooleanField(default=True)
    legacy_detail = models.BooleanField(default=False)


class LocalizedRevision(models.Model):
    class Status(models.TextChoices):
        LEGACY = "legacy", _("Imported original")
        DRAFT = "draft", _("Draft")
        REVIEW = "review", _("In review")
        APPROVED = "approved", _("Approved")
        REJECTED = "rejected", _("Rejected")

    text = models.ForeignKey(LocalizedText, on_delete=models.CASCADE, related_name="revisions")
    title = models.CharField(max_length=500)
    body = models.TextField()
    sources = models.TextField(blank=True)
    meta_title = models.CharField(max_length=500, blank=True)
    meta_description = models.CharField(max_length=500, blank=True)
    source_digest = models.CharField(max_length=64)
    import_digest = models.CharField(max_length=64)
    base_revision = models.ForeignKey("self", null=True, on_delete=models.RESTRICT, related_name="+")
    status = models.CharField(max_length=10, choices=Status, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    reviewed_at = models.DateTimeField(null=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    original_fields = models.JSONField(default=dict, blank=True)
    reviewed_locale = models.CharField(max_length=35, blank=True)
    mixed_language = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("text", "import_digest"), name="posts_localized_revision_import"),
            models.CheckConstraint(
                condition=Q(
                    status__in=("draft", "review", "legacy"), reviewed_at__isnull=True, reviewed_by__isnull=True
                )
                | Q(status__in=("approved", "rejected"), reviewed_at__isnull=False, reviewed_by__isnull=False),
                name="posts_localized_revision_review_evidence",
            ),
        ]

    def __str__(self):
        return f"{self.text} · {self.pk}"
