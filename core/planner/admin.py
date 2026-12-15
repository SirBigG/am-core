from django.contrib import admin, messages
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import GrowingTemplate


@admin.register(GrowingTemplate)
class GrowingTemplateAdmin(admin.ModelAdmin):
    list_display = ["title", "family", "version", "crop", "method", "state", "reviewed_by"]
    list_filter = ["state", "method", "environment"]
    search_fields = ["title", "family", "crop__value"]
    readonly_fields = ["state", "reviewed_by", "published_at"]
    actions = ["publish", "withdraw"]

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.state != GrowingTemplate.State.DRAFT:
            return [field.name for field in self.model._meta.concrete_fields]
        return self.readonly_fields

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(permissions=["change"], description=_("Опублікувати перевірені шаблони"))
    def publish(self, request, queryset):
        with transaction.atomic():
            drafts = queryset.filter(state=GrowingTemplate.State.DRAFT).select_for_update().order_by("pk")
            for draft in drafts:
                draft.full_clean()
                draft.state = GrowingTemplate.State.PUBLISHED
                draft.reviewed_by = request.user
                draft.published_at = timezone.now()
                draft.save(update_fields=["state", "reviewed_by", "published_at"])
        self.message_user(request, _("Вибрані чернетки опубліковано."), messages.SUCCESS)

    @admin.action(permissions=["change"], description=_("Відкликати опубліковані шаблони"))
    def withdraw(self, request, queryset):
        queryset.filter(state=GrowingTemplate.State.PUBLISHED).update(state=GrowingTemplate.State.WITHDRAWN)
