import json

from ckeditor.widgets import CKEditorWidget
from dal import autocomplete
from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count
from django.urls import reverse
from django.utils.html import format_html
from mptt.admin import TreeRelatedFieldListFilter
from mptt.forms import TreeNodeChoiceField

from core.classifier.models import Category

from .category_attributes import (
    attribute_form_field_name,
    build_form_field,
    get_category_attributes_for_post,
    get_category_schema_fields,
    normalize_attribute_value,
    range_value_to_display,
    rebuild_post_attribute_values,
    set_category_attributes_for_post,
)
from .guide_admin_permissions import require_guide_placement_deletion
from .localized_content import clean_rich_text
from .models import (
    CategoryAttributeChoice,
    CategoryAttributeField,
    CategoryAttributeFieldType,
    CategoryAttributeGroup,
    GuideSection,
    GuideSectionArticle,
    Photo,
    Post,
    PostAttributeValue,
    SearchStatistic,
    UsefulStatistic,
)
from .original_editorial import MATERIAL_FIELDS, save_original_fields, stage_original


class PhotoInLine(admin.TabularInline):
    model = Photo


class AdminPostForm(forms.ModelForm):
    rubric = TreeNodeChoiceField(queryset=Category.objects.all())
    category_attribute_fields = ()

    class Meta:
        model = Post
        fields = "__all__"
        widgets = {"meta_description": forms.Textarea(attrs={"rows": 3, "cols": 70})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sources"].widget = CKEditorWidget()
        self.category_attribute_fields = tuple(self.__class__.category_attribute_fields)
        rubric_id = self._selected_rubric_id()
        category_attributes = get_category_attributes_for_post(self.instance, rubric_id)
        for field in self.category_attribute_fields:
            field_name = attribute_form_field_name(field)
            self.fields[field_name] = build_form_field(field)
            initial = category_attributes.get(field.key)
            if field.field_type == CategoryAttributeFieldType.RANGE:
                initial = range_value_to_display(initial)
            self.fields[field_name].initial = initial

    def clean_text(self):
        body = self.cleaned_data["text"]
        if "text" in self.changed_data and not clean_rich_text(body, original=True).strip():
            raise forms.ValidationError("A title and body are required.")
        return body

    def clean(self):
        cleaned_data = super().clean()
        self.cleaned_category_attributes = {}
        selected_rubric = self.cleaned_data.get("rubric")
        if not selected_rubric:
            return cleaned_data
        for field in self.category_attribute_fields:
            field_name = attribute_form_field_name(field)
            try:
                value = normalize_attribute_value(field, cleaned_data.get(field_name))
            except forms.ValidationError as error:
                self.add_error(field_name, error)
                continue
            self.cleaned_category_attributes[field.key] = value
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        selected_rubric = self.cleaned_data.get("rubric")
        if selected_rubric:
            category_values = get_category_attributes_for_post(instance, selected_rubric.pk)
            for field in self.category_attribute_fields:
                value = self.cleaned_category_attributes.get(field.key)
                if value in (None, "", [], ()):
                    category_values.pop(field.key, None)
                else:
                    category_values[field.key] = value
            set_category_attributes_for_post(instance, selected_rubric.pk, category_values)
        if commit:
            instance.save()
            self.save_m2m()
            rebuild_post_attribute_values(instance)
        return instance

    def _selected_rubric_id(self):
        if self.is_bound:
            return self.data.get(self.add_prefix("rubric"))
        return self.instance.rubric_id


class CategoryFilter(admin.SimpleListFilter):
    title = "category"
    parameter_name = "category"

    def lookups(self, request, model_admin):
        return ((i.pk, i.value) for i in Category.objects.filter(level=2))

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(rubric_id=self.value())


class HasPhotoFilter(admin.SimpleListFilter):
    title = "has photo"
    parameter_name = "has_photo"

    def lookups(self, request, model_admin):
        return (True, "Has photo"), (False, "No photo")

    def queryset(self, request, queryset):
        if self.value():
            if self.value() is True:
                return queryset.annotate(photo_count=Count("photo")).filter(photo_count__gt=0)
            else:
                return queryset.annotate(photo_count=Count("photo")).filter(photo_count=0)


@admin.action(description="Prepare selected originals for publication review")
@transaction.atomic
def activate_posts(modelsadmin, request, queryset):
    count = 0
    for post in queryset.order_by("pk").select_for_update():
        try:
            stage_original(post=post, actor=request.user, fields={}, activate=True)
        except ValidationError:
            modelsadmin.message_user(request, f"Article {post.pk} requires a title and body.", messages.WARNING)
        else:
            count += 1
    modelsadmin.message_user(request, f"Prepared {count} original revisions for review.", messages.SUCCESS)


class TestTaggit(autocomplete.TaggitSelect2):
    def format_value(self, value):
        if not value:
            return []
        values = set()
        for v in value:
            if not v:
                continue

            values.add(self.option_value(v))
        return values

    def options(self, name, value, attrs=None):
        """Return only select options."""
        # When the data hasn't validated, we get the raw input
        if isinstance(value, str):
            value = value.split(",")

        for v in value:
            if not v:
                continue

            real_values = v.split(",") if hasattr(v, "split") else v
            if real_values is not list:
                real_values = [real_values]
            for rv in real_values:
                yield self.option_value(rv)


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    own_post_permission = "posts.change_own_post"
    form = AdminPostForm
    inlines = [
        PhotoInLine,
    ]
    list_display = ("title", "publisher", "hits", "publish_date", "update_date", "status", "has_photo")
    readonly_fields = (
        "slug",
        "hits",
        "absolute_url",
        "stored_category_attributes",
    )
    raw_id_fields = ("publisher",)
    list_filter = (("rubric", TreeRelatedFieldListFilter), HasPhotoFilter, "status")
    actions = [activate_posts]
    search_fields = (
        "title",
        "text",
    )

    def has_own_post_permission(self, request):
        return request.user.has_perm(self.own_post_permission)

    def has_global_post_view_or_change_permission(self, request):
        return request.user.has_perm("posts.view_post") or request.user.has_perm("posts.change_post")

    def has_module_permission(self, request):
        return super().has_module_permission(request) or self.has_own_post_permission(request)

    def get_model_perms(self, request):
        perms = super().get_model_perms(request)
        if self.has_own_post_permission(request):
            perms["view"] = True
            perms["change"] = True
        return perms

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        if self.has_global_post_view_or_change_permission(request):
            return queryset
        if self.has_own_post_permission(request):
            return queryset.filter(publisher=request.user)
        return queryset.none()

    def has_view_permission(self, request, obj=None):
        if super().has_view_permission(request, obj):
            return True
        if not self.has_own_post_permission(request):
            return False
        return obj is None or obj.publisher_id == request.user.pk

    def has_change_permission(self, request, obj=None):
        if super().has_change_permission(request, obj):
            return True
        if not self.has_own_post_permission(request):
            return False
        return obj is None or obj.publisher_id == request.user.pk

    def get_readonly_fields(self, request, obj=None):
        readonly_fields = list(super().get_readonly_fields(request, obj))
        if self.has_own_post_permission(request) and not request.user.has_perm("posts.change_post"):
            readonly_fields.append("publisher")
        return tuple(readonly_fields)

    def save_model(self, request, obj, form, change):
        if self.has_own_post_permission(request) and not request.user.has_perm("posts.change_post"):
            obj.publisher = request.user
        if change:
            current = Post.objects.select_for_update().get(pk=obj.pk)
            desired = {key: getattr(obj, key) for key in form.changed_data if key in (*MATERIAL_FIELDS, "status")}
            revision = save_original_fields(current, request.user, desired)
            for key in MATERIAL_FIELDS:
                setattr(obj, key, getattr(current, key))
            obj.status = desired.get("status", current.status)
        else:
            obj.status = False
        super().save_model(request, obj, form, change)
        if not change:
            revision = stage_original(post=obj, actor=request.user, fields={}, new=True)
        if revision:
            url = reverse("admin:posts_localizedrevision_change", args=[revision.pk])
            self.message_user(request, format_html('<a href="{}">Open original draft</a>', url))

    def get_fieldsets(self, request, obj=None):
        fieldsets = [
            ("Main data", {"fields": ("title", "text", "rubric", "country", "sources")}),
            (None, {"fields": ("tags",)}),
        ]
        fieldsets.extend(self.get_category_attribute_fieldsets(request, obj))
        fieldsets.extend(
            [
                (
                    "Метадані публікації",
                    {
                        "fields": ("meta_title", "meta_description"),
                        "description": "Необов’язкові поля. Мета-заголовок використовується також як H1. Порожні поля автоматично використовують канонічну назву та уривок тексту.",
                    },
                ),
                (
                    "Stored category attributes",
                    {
                        "classes": ("collapse",),
                        "fields": ("stored_category_attributes",),
                    },
                ),
                (
                    "Advanced options",
                    {
                        "classes": ("collapse",),
                        "fields": (
                            "status",
                            "update_date",
                            "work_status",
                            "author",
                            "publisher",
                            "publish_date",
                            "hits",
                            "slug",
                            "absolute_url",
                        ),
                    },
                ),
            ]
        )
        return tuple(fieldsets)

    def get_form(self, request, obj=None, **kwargs):
        attribute_fields = tuple(self.get_category_attribute_fields(request, obj))
        form_attrs = {"category_attribute_fields": attribute_fields}
        for field in attribute_fields:
            form_attrs[attribute_form_field_name(field)] = build_form_field(field)
        form_class = type(
            "DynamicAdminPostForm",
            (AdminPostForm,),
            form_attrs,
        )
        kwargs["form"] = form_class
        form = super().get_form(request, obj, **kwargs)
        if "publisher" in form.base_fields:
            form.base_fields["publisher"].initial = request.user
        # print(form.base_fields)
        # form.base_fields['tags'].widget = autocomplete.TaggitSelect2('/taggit-autocomplete/')
        form.base_fields["tags"].widget = TestTaggit("/taggit-autocomplete/")
        form.base_fields["tags"].required = False
        return form

    def get_category_attribute_fields(self, request, obj=None):
        rubric_id = request.POST.get("rubric")
        if not rubric_id and obj:
            rubric_id = obj.rubric_id
        return list(get_category_schema_fields(rubric_id))

    def get_category_attribute_fieldsets(self, request, obj=None):
        field_names = tuple(
            attribute_form_field_name(field) for field in self.get_category_attribute_fields(request, obj)
        )
        if not field_names:
            return []
        return [
            (
                "Category attributes",
                {
                    "classes": ("collapse", "category-attributes"),
                    "fields": field_names,
                    "description": "Fields are grouped and ordered by the selected category schema.",
                },
            )
        ]

    def tag_list(self, obj):
        return ", ".join(o.name for o in obj.tags.all())

    def has_photo(self, obj):
        return obj.photo.count() > 0

    def stored_category_attributes(self, obj):
        if not obj or not obj.pk:
            return "-"
        return format_html("<pre>{}</pre>", json.dumps(obj.category_attributes or {}, ensure_ascii=False, indent=2))

    class Media:
        css = {"all": ("posts/admin/ckeditor-source.css",)}
        js = ("posts/admin/ckeditor-source.js",)


class GuideSectionArticleInline(admin.TabularInline):
    model = GuideSectionArticle
    extra = 0
    fields = ("post", "sort_order")
    ordering = ("sort_order", "pk")
    autocomplete_fields = ("post",)

    def get_queryset(self, request):
        visible_posts = self.admin_site.get_model_admin(Post).get_queryset(request)
        return super().get_queryset(request).filter(post__in=visible_posts).select_related("post__rubric")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "post":
            # Match autocomplete visibility during validation, including forged IDs.
            kwargs["queryset"] = self.admin_site.get_model_admin(Post).get_queryset(request)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(GuideSection)
class GuideSectionAdmin(admin.ModelAdmin):
    change_form_template = "admin/guide_hub_change_form.html"
    list_display = ("title", "category", "sort_order", "is_active")
    list_filter = ("is_active", "category__presentation_mode")
    search_fields = ("title", "category__value", "category__slug")
    list_select_related = ("category",)
    ordering = ("sort_order", "pk")
    autocomplete_fields = ("category",)
    inlines = (GuideSectionArticleInline,)

    def render_change_form(self, request, context, add=False, change=False, form_url="", obj=None):
        category_admin = self.admin_site.get_model_admin(Category)
        context["guide_preview_url"] = category_admin.get_guide_preview_url(request, obj.category) if obj else None
        return super().render_change_form(request, context, add, change, form_url, obj)

    def get_deleted_objects(self, objs, request):
        require_guide_placement_deletion(self.admin_site, request, GuideSectionArticle.objects.filter(section__in=objs))
        return super().get_deleted_objects(objs, request)

    def history_view(self, request, object_id, extra_context=None):
        # Historic placement labels can reference articles that have since been
        # removed or reassigned; current placement visibility cannot protect logs.
        if not self.admin_site.get_model_admin(Post).has_global_post_view_or_change_permission(request):
            raise PermissionDenied("Full Guide Hub history requires global article visibility.")
        return super().history_view(request, object_id, extra_context)


class CategoryAttributeChoiceInline(admin.TabularInline):
    model = CategoryAttributeChoice
    extra = 0
    fields = ("value", "label", "is_active", "is_public", "sort_order")


@admin.register(CategoryAttributeField)
class CategoryAttributeFieldAdmin(admin.ModelAdmin):
    list_display = (
        "label",
        "category",
        "group",
        "key",
        "field_type",
        "is_active",
        "is_filterable",
        "is_public",
        "sort_order",
    )
    list_filter = ("field_type", "is_active", "is_filterable", "is_public", "category")
    search_fields = ("label", "key", "category__value")
    autocomplete_fields = ("category", "group")
    inlines = [CategoryAttributeChoiceInline]


@admin.register(CategoryAttributeGroup)
class CategoryAttributeGroupAdmin(admin.ModelAdmin):
    list_display = ("title", "category", "is_active", "sort_order")
    list_filter = ("is_active", "category")
    search_fields = ("title", "category__value")
    autocomplete_fields = ("category",)


@admin.register(CategoryAttributeChoice)
class CategoryAttributeChoiceAdmin(admin.ModelAdmin):
    list_display = ("label", "value", "field", "is_active", "is_public", "sort_order")
    list_filter = ("is_active", "is_public", "field__category")
    search_fields = ("label", "value", "field__label")


@admin.register(PostAttributeValue)
class PostAttributeValueAdmin(admin.ModelAdmin):
    list_display = (
        "post",
        "category",
        "field",
        "choice",
        "value_text",
        "value_number",
        "value_number_min",
        "value_number_max",
        "value_boolean",
    )
    list_filter = ("category", "field")
    raw_id_fields = ("post",)


@admin.register(UsefulStatistic)
class UsefulStatisticAdmin(admin.ModelAdmin):
    list_display = ("fingerprint", "post_id", "user_id", "is_useful", "created")


@admin.register(SearchStatistic)
class SearchStatisticAdmin(admin.ModelAdmin):
    list_display = ("fingerprint", "search_phrase", "created")


@admin.register(Photo)
class PhotoAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "author",
        "description",
    )
    raw_id_fields = ("post",)

    def title(self, obj):
        return obj.post.title


# setup admin site headers
admin.site.site_header = "AgroMega"
admin.site.site_title = "AgroMega"


# Register the editorial workflow alongside the other Posts admin screens.
from . import localized_admin  # noqa: E402, F401
