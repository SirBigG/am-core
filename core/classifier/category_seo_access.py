from django.db.models import Q

from core.catalog.access_models import RelationSiteGrant


def can_manage_category_seo(actor, site_id, *, write=False, lock=False):
    if not (actor.is_authenticated and actor.is_active and actor.is_staff):
        return False
    change_allowed = actor.has_perm("classifier.change_category")
    if not (change_allowed or (not write and actor.has_perm("classifier.view_category"))):
        return False
    if actor.is_superuser:
        return True
    grants = RelationSiteGrant.objects.filter(actor=actor, site_id=site_id)
    if write:
        grants = grants.filter(can_edit=True)
    else:
        grants = grants.filter(Q(can_edit=True) | Q(can_review=True) | Q(can_publish=True))
    if lock:
        grants = grants.select_for_update()
    return grants.exists()
