"""Shared stock has its own lock and permissions even when reached through a
farm."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.translation import gettext as _

from .models import StockGrant, StockMovement, StockPacket, StockStore, StockUnit

STOCK_ROLES = {
    "view": StockGrant.Role.values,
    "use": (StockGrant.Role.USE, StockGrant.Role.MANAGE, StockGrant.Role.ADMIN),
    "manage": (StockGrant.Role.MANAGE, StockGrant.Role.ADMIN),
    "admin": (StockGrant.Role.ADMIN,),
}


def stores_for(user, permission="view"):
    grants = StockGrant.objects.filter(user=user, role__in=STOCK_ROLES[permission]).values("store")
    return StockStore.objects.filter(Q(owner=user) | Q(pk__in=grants))


def usable_packets(user, farm):
    stores = stores_for(user, "use").filter(farms=farm)
    return StockPacket.objects.filter(store__in=stores, archived=False).select_related("store")


def validate_amount(amount, unit):
    if amount is not None and unit == StockUnit.PIECES and amount % 1:
        raise ValidationError(_("Кількість у штуках має бути цілою."))


def record_movement(packet, *, farm, actor, kind, amount, approximate, reason, request_id, event=None):
    """Call under the store lock.

    Every stock mutation acquires that lock first.
    """
    existing = packet.movements.filter(request_id=request_id).first()
    if existing:
        if existing.actor_id != actor.pk or existing.farm_id != farm.pk:
            raise ValidationError(_("Цей запит уже використано."))
        return existing
    validate_amount(amount, packet.unit)
    before = packet.remaining
    if kind == StockMovement.Kind.ADJUST:
        after = amount
    elif before is None:
        after = None
    else:
        delta = -amount if kind in (StockMovement.Kind.USE, StockMovement.Kind.LOSS) else amount
        after = before + delta
        if after < 0:
            raise ValidationError(_("Запасу недостатньо для цієї операції."))
        if after >= Decimal("1000000000"):
            raise ValidationError(_("Залишок перевищив допустимий діапазон."))
    movement = StockMovement.objects.create(
        packet=packet,
        farm=farm,
        actor=actor,
        kind=kind,
        amount=amount,
        balance_before=before,
        balance_after=after,
        approximate=approximate,
        reason=reason,
        request_id=request_id,
        event=event,
    )
    packet.remaining = after
    packet.approximate = after is not None and (
        approximate or (packet.approximate and kind != StockMovement.Kind.ADJUST)
    )
    packet.save(update_fields=["remaining", "approximate"])
    return movement


def apply_event_usage(event, user, rows):
    """Apply all packet changes or fail the surrounding event transaction."""
    ids = {row["packet"].store_id for row in rows}
    list(StockStore.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    packets = {
        packet.pk: packet
        for packet in usable_packets(user, event.farm).filter(pk__in=[row["packet"].pk for row in rows])
    }
    for row in rows:
        packet = packets.get(row["packet"].pk)
        if packet is None:
            raise ValidationError(_("Сховище більше не доступне для витрат."))
        record_movement(
            packet,
            farm=event.farm,
            actor=user,
            kind=StockMovement.Kind.USE,
            amount=row["amount"],
            approximate=row["approximate"],
            reason=event.get_kind_display(),
            request_id=event.request_id,
            event=event,
        )


def event_usage_balances(event):
    """Return original packets and their net attributed use, after
    corrections."""
    packets = {
        row.packet_id: [row.packet, row.amount]
        for row in event.stock_uses.select_related("packet__store").filter(kind=StockMovement.Kind.USE)
    }
    for adjustment in StockMovement.objects.filter(event__correction_of=event, kind=StockMovement.Kind.ADJUST):
        if adjustment.packet_id in packets:
            packets[adjustment.packet_id][1] -= adjustment.amount
    return packets


def correct_event_usage(event, actor, quantities, *, void=False):
    """Adjust attributable usage while preserving every later stock
    movement."""
    previous = event_usage_balances(event.correction_of)
    targets = {packet_id: Decimal(0) for packet_id in previous} if void else quantities
    if not targets:
        return
    stores = {previous[pk][0].store_id for pk in targets}
    list(StockStore.objects.select_for_update().filter(pk__in=stores).order_by("pk"))
    allowed = stores_for(actor, "manage").filter(farms=event.farm).values_list("pk", flat=True)
    if not stores.issubset(set(allowed)):
        raise ValidationError(_("Коригування потребує чинного дозволу на ведення кожного сховища."))
    packets = StockPacket.objects.in_bulk(targets)
    balances = event_usage_balances(event.correction_of)
    for packet_id, quantity in targets.items():
        packet = packets[packet_id]
        validate_amount(quantity, packet.unit)
        before = packet.remaining
        delta = balances[packet_id][1] - quantity
        if not delta:
            continue
        after = before + delta if before is not None else None
        if after is not None and not 0 <= after < Decimal("1000000000"):
            raise ValidationError(_("Коригування виходить за поточні межі запасу."))
        StockMovement.objects.create(
            packet=packet,
            farm=event.farm,
            actor=actor,
            kind=StockMovement.Kind.ADJUST,
            amount=delta,
            balance_before=before,
            balance_after=after,
            approximate=packet.approximate,
            reason=event.note[:240],
            request_id=event.request_id,
            event=event,
        )
        packet.remaining = after
        packet.save(update_fields=["remaining"])
