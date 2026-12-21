from uuid import uuid4

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.translation import gettext as _

from .access import OWNER, WORK_ROLES, farm_view
from .creation import creation_replay
from .forms import PlannerForm, PlannerModelForm
from .map_forms import DateInput
from .models import StockConnection, StockGrant, StockMovement, StockPacket, StockStore
from .stock import record_movement, stores_for, validate_amount
from .views import page


class StoreForm(PlannerModelForm):
    class Meta:
        model = StockStore
        fields = ["name"]


class StockGrantForm(PlannerForm):
    email = forms.EmailField(label=_("Email учасника"))
    role = forms.ChoiceField(label=_("Дозвіл"), choices=StockGrant.Role.choices)

    def clean_email(self):
        users = list(get_user_model().objects.filter(email__iexact=self.cleaned_data["email"], is_active=True)[:2])
        if len(users) != 1:
            raise ValidationError(_("Адресі має відповідати один активний обліковий запис."))
        return users[0]


class PacketForm(PlannerModelForm):
    request_id = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)

    class Meta:
        model = StockPacket
        fields = ["name", "material", "unit", "remaining", "approximate", "source", "acquired_on", "expires_on"]
        widgets = {"acquired_on": DateInput, "expires_on": DateInput}
        labels = {"remaining": _("Початкова кількість")}
        help_texts = {"remaining": _("Залиште поле порожнім, якщо кількість невідома.")}

    def clean(self):
        data = super().clean()
        if data.get("unit"):
            validate_amount(data.get("remaining"), data["unit"])
        if data.get("remaining") is not None and data["remaining"] < 0:
            self.add_error("remaining", _("Кількість має бути невід’ємною."))
        if data.get("acquired_on") and data.get("expires_on") and data["expires_on"] < data["acquired_on"]:
            self.add_error("expires_on", _("Строк придатності передує отриманню."))
        return data


class MovementForm(PlannerForm):
    request_id = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    kind = forms.ChoiceField(
        label=_("Операція"),
        choices=[item for item in StockMovement.Kind.choices if item[0] != StockMovement.Kind.USE],
    )
    amount = forms.DecimalField(
        label=_("Кількість"),
        min_value=0,
        max_digits=12,
        decimal_places=3,
        required=False,
        help_text=_("Для коригування вкажіть новий залишок або залиште поле порожнім, якщо він невідомий."),
    )
    approximate = forms.BooleanField(label=_("Приблизна кількість"), required=False)
    reason = forms.CharField(label=_("Причина"), max_length=240)

    def clean(self):
        data = super().clean()
        if data.get("kind") and data["kind"] != StockMovement.Kind.ADJUST and not data.get("amount"):
            self.add_error("amount", _("Вкажіть додатну кількість."))
        return data


def get_store(request, farm, store_id, permission, *, linked=True):
    query = StockStore.objects
    if request.method == "POST":
        query = query.select_for_update()
    store = get_object_or_404(query, pk=store_id)
    get_object_or_404(stores_for(request.user, permission), pk=store.pk)
    if linked:
        get_object_or_404(StockConnection, store=store, farm=farm)
    return store


@farm_view(methods=("GET", "HEAD"))
def stocks(request, farm, role):
    available = stores_for(request.user).filter(farms=farm)
    connectable = (
        stores_for(request.user, "admin").exclude(stockconnection__farm=farm)
        if role == OWNER
        else StockStore.objects.none()
    )
    return page(
        request,
        "stocks",
        _("Запаси"),
        farm=farm,
        role=role,
        stores=available,
        connectable=connectable,
    )


@farm_view(write_roles=(OWNER,), read_roles=(OWNER,))
def store_create(request, farm, role):
    form = StoreForm(request.POST if request.method == "POST" else None)
    replay = creation_replay(
        form, StockStore.objects.filter(owner=request.user), user=request.user, farm=farm, operation="store"
    )
    if replay:
        get_store(request, farm, replay.pk, "view")
        return redirect("planner:store", farm_id=farm.pk, store_id=replay.pk)
    if request.method == "POST" and form.is_valid():
        store = form.save(commit=False)
        store.owner = request.user
        store.request_id = form.cleaned_data["submission"]
        store.save()
        StockConnection.objects.create(farm=farm, store=store)
        return redirect("planner:store", farm_id=farm.pk, store_id=store.pk)
    return page(request, "form", _("Нове сховище"), farm=farm, role=role, form=form)


@farm_view(write_roles=(OWNER,), read_roles=(OWNER,))
def toggle_connection(request, farm, role, store_id):
    store = get_store(request, farm, store_id, "admin", linked=False)
    linked = StockConnection.objects.filter(farm=farm, store=store)
    if request.method == "POST":
        if request.POST.get("action") == "disconnect":
            linked.delete()
        else:
            linked.get_or_create(farm=farm, store=store)
        return redirect("planner:stocks", farm_id=farm.pk)
    return page(
        request,
        "stock_connection",
        _("Підключення сховища"),
        farm=farm,
        role=role,
        store=store,
        connected=linked.exists(),
    )


@farm_view(methods=("GET", "HEAD"))
def store_detail(request, farm, role, store_id):
    store = get_store(request, farm, store_id, "view")
    return page(
        request,
        "store",
        store.name,
        farm=farm,
        role=role,
        store=store,
        packets=store.packets.all(),
        stock_manage=role in WORK_ROLES and stores_for(request.user, "manage").filter(pk=store_id).exists(),
        stock_admin=stores_for(request.user, "admin").filter(pk=store_id).exists(),
    )


@farm_view()
def stock_grant(request, farm, role, store_id):
    store = get_store(request, farm, store_id, "admin")
    form = StockGrantForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.cleaned_data["email"]
        requested_role = form.cleaned_data["role"]
        if user.pk == store.owner_id:
            form.add_error("email", _("Права власника сховища не змінюються цією формою."))
        elif requested_role == StockGrant.Role.ADMIN and request.user.pk != store.owner_id:
            form.add_error("role", _("Цей дозвіл надає власник сховища."))
        elif request.user.pk != store.owner_id and store.grants.filter(user=user, role=StockGrant.Role.ADMIN).exists():
            form.add_error("role", _("Цей дозвіл змінює власник сховища."))
        else:
            StockGrant.objects.update_or_create(store=store, user=user, defaults={"role": requested_role})
            return redirect("planner:stock-grant", farm_id=farm.pk, store_id=store.pk)
    return page(
        request,
        "stock_grant",
        _("Доступ до сховища"),
        farm=farm,
        role=role,
        store=store,
        form=form,
        grants=store.grants.select_related("user").order_by("user__email"),
    )


@farm_view(methods=("POST",))
def revoke_stock_grant(request, farm, role, store_id, grant_id):
    store = get_store(request, farm, store_id, "admin")
    grants = store.grants if store.owner_id == request.user.pk else store.grants.exclude(role=StockGrant.Role.ADMIN)
    get_object_or_404(grants, pk=grant_id).delete()
    return redirect("planner:stock-grant", farm_id=farm.pk, store_id=store.pk)


@farm_view(read_roles=WORK_ROLES)
def packet_create(request, farm, role, store_id):
    store = get_store(request, farm, store_id, "manage")
    form = PacketForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        packet = store.packets.filter(request_id=data["request_id"]).first()
        if packet is None:
            packet = form.save(commit=False)
            packet.store = store
            packet.request_id = data["request_id"]
            packet.approximate = data["approximate"] and packet.remaining is not None
            packet.save()
            StockMovement.objects.create(
                packet=packet,
                farm=farm,
                actor=request.user,
                kind=StockMovement.Kind.RECEIPT,
                amount=packet.remaining,
                balance_after=packet.remaining,
                approximate=packet.approximate,
                reason=_("Початковий запас"),
            )
        return redirect("planner:packet", farm_id=farm.pk, store_id=store.pk, packet_id=packet.pk)
    return page(
        request,
        "form",
        _("Нова пачка або партія"),
        farm=farm,
        role=role,
        form=form,
        back_url=reverse("planner:store", args=[farm.pk, store.pk]),
    )


@farm_view(methods=("GET", "HEAD"))
def packet_detail(request, farm, role, store_id, packet_id):
    store = get_store(request, farm, store_id, "view")
    packet = get_object_or_404(store.packets, pk=packet_id)
    return page(
        request,
        "packet",
        packet.name,
        farm=farm,
        role=role,
        store=store,
        packet=packet,
        movements=packet.movements.filter(farm=farm).select_related("actor")[:100],
        stock_manage=role in WORK_ROLES and stores_for(request.user, "manage").filter(pk=store_id).exists(),
    )


@farm_view(read_roles=WORK_ROLES)
def packet_movement(request, farm, role, store_id, packet_id):
    store = get_store(request, farm, store_id, "manage")
    packet = get_object_or_404(store.packets, pk=packet_id, archived=False)
    form = MovementForm(request.POST if request.method == "POST" else None)
    back_url = reverse("planner:packet", args=[farm.pk, store.pk, packet.pk])
    if request.method == "POST" and form.is_valid():
        try:
            record_movement(packet, farm=farm, actor=request.user, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return redirect(back_url)
    return page(request, "form", _("Рух запасу"), farm=farm, role=role, form=form, subject=packet, back_url=back_url)


@farm_view(read_roles=WORK_ROLES)
def packet_archive(request, farm, role, store_id, packet_id):
    store = get_store(request, farm, store_id, "manage")
    packet = get_object_or_404(store.packets, pk=packet_id)
    back_url = reverse("planner:packet", args=[farm.pk, store.pk, packet.pk])
    if request.method == "POST":
        packet.archived = request.POST.get("archived") == "1"
        packet.save(update_fields=["archived"])
        return redirect(back_url)
    return page(
        request,
        "confirm",
        _("Відновити пачку") if packet.archived else _("Архівувати пачку"),
        farm=farm,
        role=role,
        subject=packet,
        back_url=back_url,
        target_archived=not packet.archived,
        consequence=_("Минулі рухи та посіви залишаться в історії."),
    )
