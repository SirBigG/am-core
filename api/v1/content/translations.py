from django.conf import settings
from django.contrib.flatpages.models import FlatPage
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from api.v1.content.views import ContentTokenMixin
from core.posts.localized_content import (
    TranslationConflict,
    change_translation,
    has_publication,
    import_translation,
    require_access,
    source_digest,
)
from core.posts.localized_models import LocalizedRevision, OriginalArticle
from core.posts.models import Post
from core.utils.localization import content_language_choices


class ImportTranslationSerializer(serializers.Serializer):
    locale = serializers.CharField(max_length=35)
    source_digest = serializers.RegexField(r"^[0-9a-f]{64}$", max_length=64)
    title = serializers.CharField(max_length=250)
    body = serializers.CharField(max_length=200000)
    sources = serializers.CharField(max_length=50000, allow_blank=True, required=False)
    meta_title = serializers.CharField(max_length=250, allow_blank=True, required=False)
    meta_description = serializers.CharField(max_length=500, allow_blank=True, required=False)


class TranslationActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=("submit", "approve", "reject", "publish", "unpublish"))
    confirm_language = serializers.BooleanField(default=False)
    content_language = serializers.CharField(required=False, allow_blank=True, max_length=35)
    mixed_language = serializers.BooleanField(default=False)


class RevisionSerializer(serializers.ModelSerializer):
    locale = serializers.CharField(source="text.locale")
    post_id = serializers.IntegerField(source="text.post_id")
    flatpage_id = serializers.IntegerField(source="text.flatpage_id")

    published = serializers.SerializerMethodField()
    source_is_current = serializers.SerializerMethodField()

    def get_published(self, revision):
        published_ids = self.context.get("published_ids")
        return revision.pk in published_ids if published_ids is not None else has_publication(revision)

    def get_source_is_current(self, revision):
        if revision.text.locale == "und":
            return None
        current_digest = self.context.get("current_source_digest")
        if current_digest is None:
            current_digest = source_digest(revision.text.post or revision.text.flatpage)
        return revision.source_digest == current_digest

    class Meta:
        model = LocalizedRevision
        fields = (
            "id",
            "locale",
            "post_id",
            "flatpage_id",
            "status",
            "published",
            "source_is_current",
            "title",
            "body",
            "sources",
            "meta_title",
            "meta_description",
            "source_digest",
            "base_revision_id",
            "created_at",
            "reviewed_by",
            "reviewed_at",
            "reviewed_locale",
            "mixed_language",
        )


def _error_response(error):
    if isinstance(error, TranslationConflict):
        return Response({"code": "translation_conflict", "detail": str(error)}, status=status.HTTP_409_CONFLICT)
    return Response({"detail": error.messages}, status=status.HTTP_400_BAD_REQUEST)


class ContentTranslationLanguages(ContentTokenMixin, APIView):
    def get(self, request):
        return Response([{"code": code, "label": label} for code, label in content_language_choices()])


class ContentTranslations(ContentTokenMixin, APIView):
    source_model = Post
    source_field = "post_id"

    def get(self, request, pk):
        source = get_object_or_404(self.source_model, pk=pk)
        require_access(request.user, source, reading=True)
        revisions = LocalizedRevision.objects.filter(**{f"text__{self.source_field}": pk}).select_related("text")
        if self.source_model is FlatPage:
            revisions = revisions.filter(text__flatpage_site_id=settings.SITE_ID)
        from core.posts.localized_content import eligible_translation_publications

        revisions = list(revisions.order_by("-id")[:100])
        if self.source_model is FlatPage:
            published = {revision.pk for revision in revisions if has_publication(revision)}
        else:
            published = set(
                eligible_translation_publications()
                .filter(post=source, content_locale__in=dict(settings.LANGUAGES))
                .values_list("translation_id", flat=True)
            )
        if self.source_model is Post:
            original = (
                OriginalArticle.objects.filter(post=source, post__status=True)
                .values_list("current_revision_id", flat=True)
                .first()
            )
            if original:
                published.add(original)
        current_digest = source_digest(source)
        return Response(
            {
                "source_digest": current_digest,
                "revisions": RevisionSerializer(
                    revisions, many=True, context={"published_ids": published, "current_source_digest": current_digest}
                ).data,
            }
        )

    def post(self, request, pk):
        get_object_or_404(self.source_model, pk=pk)
        form = ImportTranslationSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        fields = dict(form.validated_data)
        locale = fields.pop("locale")
        expected_source_digest = fields.pop("source_digest")
        try:
            revision, created = import_translation(
                actor=request.user,
                locale=locale,
                fields=fields,
                expected_source_digest=expected_source_digest,
                **{self.source_field: pk},
            )
        except self.source_model.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except (TranslationConflict, ValidationError) as error:
            return _error_response(error)
        return Response(
            RevisionSerializer(revision).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )


class FlatPageTranslations(ContentTranslations):
    source_model = FlatPage
    source_field = "flatpage_id"


class ContentTranslationAction(ContentTokenMixin, APIView):
    def post(self, request, pk):
        form = TranslationActionSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            revision = change_translation(actor=request.user, revision_id=pk, **form.validated_data)
        except LocalizedRevision.DoesNotExist, FlatPage.DoesNotExist, Post.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        except (TranslationConflict, ValidationError) as error:
            return _error_response(error)
        return Response({**RevisionSerializer(revision).data, "action": form.validated_data["action"]})
