from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.flatpages.models import FlatPage
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.cache import add_never_cache_headers
from django.utils.translation import gettext_lazy as _

from core.catalog.access_models import RelationSiteGrant
from core.utils.localization import content_language_choices

from .localized_content import (
    TranslationConflict,
    change_translation,
    clean_rich_text,
    import_translation,
    is_published,
    require_access,
    source_digest,
)
from .localized_models import LocalizedRevision
from .models import Post


class TranslationSourceForm(forms.Form):
    post = forms.IntegerField(label=_("Article ID"), min_value=1, required=False)
    flatpage = forms.IntegerField(label=_("Flat page ID"), min_value=1, required=False)

    def clean(self):
        data = super().clean()
        if bool(data.get("post")) == bool(data.get("flatpage")):
            raise ValidationError(_("Enter the ID of one article or one flat page."))
        return data


class TranslationImportForm(TranslationSourceForm):
    source_digest = forms.RegexField(r"\A[0-9a-f]{64}\Z", widget=forms.HiddenInput, max_length=64)
    locale = forms.ChoiceField(choices=content_language_choices)
    title = forms.CharField(max_length=250)
    body = forms.CharField(max_length=200000, widget=forms.Textarea)
    sources = forms.CharField(max_length=50000, widget=forms.Textarea, required=False)
    meta_title = forms.CharField(max_length=250, required=False)
    meta_description = forms.CharField(max_length=500, required=False)


@admin.register(LocalizedRevision)
class LocalizedRevisionAdmin(admin.ModelAdmin):
    list_display = ("id", "text", "title", "status", "source_status", "created_at", "reviewed_by")
    list_filter = ("text__locale", "status")
    list_select_related = ("text__post__rubric", "text__flatpage", "reviewed_by")
    search_fields = ("title", "text__post__id", "text__flatpage__url")
    readonly_fields = (
        "text",
        "title",
        "body",
        "sources",
        "meta_title",
        "meta_description",
        "status",
        "source_digest",
        "source_status",
        "base_revision",
        "created_by",
        "created_at",
        "reviewed_by",
        "reviewed_at",
    )
    change_form_template = "admin/posts/localizedrevision/change_form.html"

    @admin.display(description=_("Актуальність джерела"))
    def source_status(self, revision):
        if revision.text.locale == "und":
            return None
        if revision.source_digest == source_digest(revision.text.post or revision.text.flatpage):
            return _("Актуальне")
        return _("Потребує звірки")

    def _can_import(self, user):
        return any(
            user.has_perm(perm) for perm in ("posts.change_post", "posts.change_own_post", "flatpages.change_flatpage")
        )

    def get_queryset(self, request):
        queryset = (
            super()
            .get_queryset(request)
            .filter(Q(text__post__isnull=False) | Q(text__flatpage_site_id=settings.SITE_ID))
        )
        if request.user.is_superuser:
            return queryset
        user = request.user
        reviewer = (
            user.has_perm("posts.publish_localizedtext")
            and RelationSiteGrant.objects.filter(actor=user, site_id=settings.SITE_ID, can_review=True).exists()
        )
        allowed = Q(pk__in=[])
        if reviewer or user.has_perm("posts.change_post"):
            allowed |= Q(text__post__isnull=False)
        elif user.has_perm("posts.change_own_post"):
            allowed |= Q(text__post__publisher=user)
        if reviewer or user.has_perm("flatpages.change_flatpage"):
            allowed |= Q(text__flatpage_site_id=settings.SITE_ID, text__flatpage__sites=settings.SITE_ID)
        return queryset.filter(allowed).distinct()

    def has_module_permission(self, request):
        return self.has_view_permission(request)

    def has_view_permission(self, request, obj=None):
        return self._can_import(request.user) or request.user.has_perm("posts.publish_localizedtext")

    def has_add_permission(self, request):
        return self._can_import(request.user)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_urls(self):
        return [
            path(
                "<path:object_id>/preview/",
                self.admin_site.admin_view(self.preview),
                name="posts_localizedrevision_preview",
            ),
        ] + super().get_urls()

    def preview(self, request, object_id):
        revision = self.get_object(request, object_id)
        if revision is None or not self.has_view_permission(request, revision):
            raise PermissionDenied
        response = TemplateResponse(
            request,
            "admin/posts/localizedrevision/preview.html",
            {
                **self.admin_site.each_context(request),
                "title": _("Preview translation"),
                "revision": revision,
                "preview_body": clean_rich_text(revision.body, original=revision.text.locale == "und"),
                "preview_sources": clean_rich_text(revision.sources, original=revision.text.locale == "und"),
            },
        )
        response["X-Robots-Tag"] = "noindex, nofollow"
        add_never_cache_headers(response)
        return response

    def add_view(self, request, form_url="", extra_context=None):
        if not self.has_add_permission(request):
            raise PermissionDenied
        data = request.POST if request.method == "POST" else None
        form = TranslationImportForm(data)
        source = None
        source_errors = None
        if data is not None and data.get("operation") == "load_source":
            selection = TranslationSourceForm(data)
            if selection.is_valid():
                post_id = selection.cleaned_data["post"]
                model, pk = (Post, post_id) if post_id else (FlatPage, selection.cleaned_data["flatpage"])
                source = model.objects.filter(pk=pk).first()
                if source is None:
                    selection.add_error(None, _("The selected source does not exist."))
                else:
                    require_access(request.user, source)
            source_errors = selection.errors
            initial = data.dict()
            initial["source_digest"] = source_digest(source) if source else ""
            form = TranslationImportForm(initial=initial)
        elif form.is_valid():
            fields = dict(form.cleaned_data)
            post_id, flatpage_id, locale = (fields.pop(key) for key in ("post", "flatpage", "locale"))
            try:
                revision, created = import_translation(
                    actor=request.user,
                    post_id=post_id,
                    flatpage_id=flatpage_id,
                    locale=locale,
                    expected_source_digest=fields.pop("source_digest"),
                    fields=fields,
                )
            except Post.DoesNotExist, FlatPage.DoesNotExist:
                form.add_error(None, _("The selected source does not exist."))
            except TranslationConflict as error:
                form.add_error(None, str(error))
            except ValidationError as error:
                form.add_error(None, error)
            else:
                self.message_user(request, _("Translation draft saved.") if created else _("Existing revision found."))
                return HttpResponseRedirect(reverse("admin:posts_localizedrevision_change", args=[revision.pk]))
        return TemplateResponse(
            request,
            "admin/posts/localizedrevision/import.html",
            context={
                **self.admin_site.each_context(request),
                "title": _("Import translation"),
                "opts": self.model._meta,
                "form": form,
                "source": source,
                "source_body": (source.text if isinstance(source, Post) else source.content) if source else "",
                "source_errors": source_errors,
            },
        )

    def change_view(self, request, object_id, form_url="", extra_context=None):
        revision = self.get_object(request, object_id)
        if revision is None or not self.has_view_permission(request, revision):
            raise PermissionDenied
        if request.method == "POST" and "translation_action" in request.POST:
            try:
                change_translation(
                    actor=request.user,
                    revision_id=revision.pk,
                    action=request.POST["translation_action"],
                    confirm_language=request.POST.get("confirm_language") == "1",
                    content_language=request.POST.get("content_language", ""),
                    mixed_language=request.POST.get("mixed_language") == "1",
                )
            except (ValidationError, TranslationConflict) as error:
                self.message_user(request, str(error), level=messages.ERROR)
            else:
                self.message_user(request, _("Translation status updated."))
            return HttpResponseRedirect(request.path)
        is_live = is_published(revision)
        approved = LocalizedRevision.Status.APPROVED
        options = {
            LocalizedRevision.Status.DRAFT: (("submit", _("Submit for review")),),
            LocalizedRevision.Status.REVIEW: (("approve", _("Approve")), ("reject", _("Reject"))),
            approved: (("unpublish", _("Unpublish")),) if is_live else (("publish", _("Publish")),),
        }
        context = {
            **(extra_context or {}),
            "translation_actions": options.get(revision.status, ()),
            "can_confirm_language": revision.status == LocalizedRevision.Status.REVIEW,
            "review_languages": content_language_choices() if revision.text.locale == "und" else (),
            "affected_publications": revision.text.revisions.filter(publications__enabled=True).values_list(
                "publications__canonical_path", flat=True
            ),
        }
        return super().change_view(request, object_id, form_url, context)
