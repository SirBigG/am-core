from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _


class Farm(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="owned_planner_farms",
    )
    name = models.CharField(_("Назва господарства"), max_length=120)
    timezone = models.CharField(_("Часовий пояс"), max_length=64, default="Europe/Kyiv")
    created_at = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [models.UniqueConstraint(fields=["owner", "request_id"], name="planner_one_farm_request")]

    def __str__(self):
        return self.name


class FarmRole(models.TextChoices):
    MANAGER = "manager", _("Керівник")
    MEMBER = "member", _("Учасник")
    VIEWER = "viewer", _("Переглядач")


class Membership(models.Model):
    farm = models.ForeignKey(Farm, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="planner_memberships")
    role = models.CharField(_("Роль"), choices=FarmRole, max_length=12)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["farm", "user"], name="planner_one_farm_membership")]


class Invitation(models.Model):
    farm = models.ForeignKey(Farm, on_delete=models.CASCADE, related_name="invitations")
    token = models.UUIDField(default=uuid4, unique=True, editable=False)
    email = models.EmailField(_("Email учасника"))
    role = models.CharField(_("Роль"), choices=FarmRole, max_length=12)
    expires_at = models.DateTimeField()
    accepted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)


class Plot(models.Model):
    farm = models.ForeignKey(Farm, on_delete=models.CASCADE, related_name="plots")
    name = models.CharField(_("Назва ділянки"), max_length=120)
    width = models.DecimalField(_("Ширина, м"), max_digits=6, decimal_places=2)
    height = models.DecimalField(_("Довжина, м"), max_digits=6, decimal_places=2)
    country = models.ForeignKey(
        "classifier.Country", on_delete=models.SET_NULL, null=True, blank=True, verbose_name=_("Країна")
    )
    region = models.ForeignKey(
        "classifier.Region", on_delete=models.SET_NULL, null=True, blank=True, verbose_name=_("Регіон")
    )
    archived = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=0)
    request_id = models.UUIDField(null=True, blank=True, editable=False, unique=True)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class Zone(models.Model):
    class Environment(models.TextChoices):
        OPEN = "open", _("Відкритий ґрунт")
        GREENHOUSE = "greenhouse", _("Теплиця")
        CONTAINER = "container", _("Контейнер")
        INDOOR = "indoor", _("Приміщення")

    plot = models.ForeignKey(Plot, on_delete=models.CASCADE, related_name="zones")
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    name = models.CharField(_("Назва зони"), max_length=120)
    environment = models.CharField(_("Умови"), max_length=16, choices=Environment.choices, blank=True)
    country = models.ForeignKey(
        "classifier.Country", on_delete=models.SET_NULL, null=True, blank=True, verbose_name=_("Країна")
    )
    region = models.ForeignKey(
        "classifier.Region", on_delete=models.SET_NULL, null=True, blank=True, verbose_name=_("Регіон")
    )
    geometry = models.JSONField()
    revision = models.PositiveIntegerField(default=0)
    archived = models.BooleanField(default=False)
    request_id = models.UUIDField(null=True, blank=True, editable=False, unique=True)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class Planting(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", _("Заплановано")
        ACTIVE = "active", _("Активно")
        COMPLETED = "completed", _("Завершено")
        CANCELLED = "cancelled", _("Скасовано")

    farm = models.ForeignKey(Farm, on_delete=models.CASCADE, related_name="plantings")
    title = models.CharField(_("Назва посадки"), max_length=160)
    crop = models.ForeignKey("classifier.Category", on_delete=models.SET_NULL, null=True, blank=True)
    crop_name = models.CharField(_("Назва культури"), max_length=120)
    variety_name = models.CharField(_("Сорт"), max_length=120, blank=True)
    catalog_variety = models.ForeignKey("posts.Post", on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PLANNED)
    planned_on = models.DateField(_("Заплановано на"), null=True, blank=True)
    planned_quantity = models.PositiveIntegerField(_("Планова кількість"), null=True, blank=True)
    season = models.CharField(_("Сезон"), max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField(default=uuid4, editable=False)

    class Meta:
        ordering = ["title", "pk"]
        constraints = [models.UniqueConstraint(fields=["farm", "request_id"], name="planner_one_planting_request")]

    def __str__(self):
        return self.title


class PlantingPart(models.Model):
    class Stage(models.TextChoices):
        UNKNOWN = "unknown", _("Не уточнено")
        SOWN = "sown", _("Посіяно")
        SEEDLING = "seedling", _("Розсада")
        GROWING = "growing", _("Росте")
        HARVEST = "harvest", _("Триває збір")

    planting = models.ForeignKey(Planting, on_delete=models.CASCADE, related_name="parts")
    origin = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="divisions")
    name = models.CharField(_("Частина посадки"), max_length=120)
    quantity = models.PositiveIntegerField(_("Поточна кількість"), null=True, blank=True)
    approximate = models.BooleanField(_("Приблизна кількість"), default=False)
    stage = models.CharField(_("Етап"), max_length=12, choices=Stage.choices, default=Stage.UNKNOWN)
    ended_on = models.DateField(null=True, blank=True)

    def __str__(self):
        return self.name


class Placement(models.Model):
    class Layout(models.TextChoices):
        SINGLE = "single", _("Одиночне")
        ROWS = "rows", _("Рядами")
        AREA = "area", _("Площею")
        FREE = "free", _("Довільне")

    planting = models.ForeignKey(Planting, on_delete=models.CASCADE, related_name="placements")
    part = models.ForeignKey(PlantingPart, on_delete=models.PROTECT, null=True, blank=True, related_name="placements")
    plot = models.ForeignKey(Plot, on_delete=models.PROTECT, related_name="placements")
    zone = models.ForeignKey(Zone, on_delete=models.PROTECT, null=True, blank=True, related_name="placements")
    geometry = models.JSONField()
    layout = models.CharField(_("Схема"), max_length=12, choices=Layout.choices)
    spacing_x = models.DecimalField(_("Крок між рослинами, м"), max_digits=6, decimal_places=2, null=True, blank=True)
    spacing_y = models.DecimalField(_("Крок між рядами, м"), max_digits=6, decimal_places=2, null=True, blank=True)
    capacity = models.PositiveIntegerField(null=True)
    starts_on = models.DateField(_("З"))
    ends_on = models.DateField(_("До (дата звільнення)"), null=True, blank=True)
    estimated_end = models.DateField(_("Очікуване звільнення"), null=True, blank=True)
    request_id = models.UUIDField(null=True, blank=True, editable=False)
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["starts_on", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_on__isnull=True) | models.Q(ends_on__gte=models.F("starts_on")),
                name="planner_valid_placement_period",
            ),
            models.UniqueConstraint(
                fields=["part"],
                condition=models.Q(part__isnull=False, ends_on__isnull=True),
                name="planner_one_current_placement_per_part",
            ),
            models.UniqueConstraint(fields=["planting", "request_id"], name="planner_one_placement_request"),
        ]


class StockUnit(models.TextChoices):
    PIECES = "pcs", _("шт.")
    GRAMS = "g", _("г")
    KILOGRAMS = "kg", _("кг")


class StockStore(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    name = models.CharField(_("Назва сховища"), max_length=120)
    farms = models.ManyToManyField(Farm, through="StockConnection", related_name="stock_stores")
    request_id = models.UUIDField(null=True, blank=True, editable=False, unique=True)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class StockConnection(models.Model):
    store = models.ForeignKey(StockStore, on_delete=models.CASCADE)
    farm = models.ForeignKey(Farm, on_delete=models.CASCADE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["store", "farm"], name="planner_one_store_per_farm")]


class StockGrant(models.Model):
    class Role(models.TextChoices):
        VIEW = "view", _("Перегляд")
        USE = "use", _("Перегляд і витрати")
        MANAGE = "manage", _("Ведення запасу")
        ADMIN = "admin", _("Управління доступом")

    store = models.ForeignKey(StockStore, on_delete=models.CASCADE, related_name="grants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(_("Дозвіл"), max_length=8, choices=Role.choices)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["store", "user"], name="planner_one_stock_grant")]


class StockPacket(models.Model):
    class Material(models.TextChoices):
        SEED = "seed", _("Насіння")
        SEEDLING = "seedling", _("Розсада або саджанці")
        TUBER = "tuber", _("Бульби або цибулини")
        OTHER = "other", _("Інший матеріал")

    store = models.ForeignKey(StockStore, on_delete=models.PROTECT, related_name="packets")
    name = models.CharField(_("Назва пачки або партії"), max_length=160)
    material = models.CharField(_("Матеріал"), max_length=12, choices=Material.choices, default=Material.SEED)
    unit = models.CharField(_("Одиниця обліку"), max_length=8, choices=StockUnit)
    remaining = models.DecimalField(_("Залишок"), max_digits=12, decimal_places=3, null=True, blank=True)
    approximate = models.BooleanField(_("Приблизний залишок"), default=False)
    acquired_on = models.DateField(_("Отримано"), null=True, blank=True)
    expires_on = models.DateField(_("Придатна до"), null=True, blank=True)
    source = models.CharField(_("Походження"), max_length=160, blank=True)
    archived = models.BooleanField(default=False)
    request_id = models.UUIDField(default=uuid4, editable=False)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(remaining__isnull=True) | models.Q(remaining__gte=0),
                name="planner_stock_balance_non_negative",
            ),
            models.UniqueConstraint(fields=["store", "request_id"], name="planner_one_packet_request"),
        ]

    def __str__(self):
        return f"{self.name} ({self.get_unit_display()})"


class StockMovement(models.Model):
    class Kind(models.TextChoices):
        RECEIPT = "receipt", _("Отримання")
        USE = "use", _("Витрата")
        LOSS = "loss", _("Втрата")
        RETURN = "return", _("Повернення")
        ADJUST = "adjust", _("Коригування")

    packet = models.ForeignKey(StockPacket, on_delete=models.PROTECT, related_name="movements")
    farm = models.ForeignKey(Farm, on_delete=models.SET_NULL, null=True, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=3, null=True)
    balance_before = models.DecimalField(max_digits=12, decimal_places=3, null=True)
    balance_after = models.DecimalField(max_digits=12, decimal_places=3, null=True)
    approximate = models.BooleanField(default=False)
    reason = models.CharField(max_length=240)
    created_at = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField(default=uuid4)
    event = models.ForeignKey(
        "GrowingEvent", on_delete=models.PROTECT, null=True, blank=True, related_name="stock_uses"
    )

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [models.UniqueConstraint(fields=["packet", "request_id"], name="planner_one_movement_request")]


class GrowingEvent(models.Model):
    class Kind(models.TextChoices):
        SOW = "sow", _("Посів")
        PLANT = "plant", _("Висадка")
        EMERGE = "emerge", _("Сходи")
        TRANSPLANT = "transplant", _("Пересаджування")
        WATER = "water", _("Полив")
        FEED = "feed", _("Підживлення")
        INSPECT = "inspect", _("Огляд")
        NOTE = "note", _("Нотатка")
        LOSS = "loss", _("Втрата")
        HARVEST = "harvest", _("Збір урожаю")
        FINISH = "finish", _("Завершення")
        CORRECT = "correct", _("Уточнення")

    farm = models.ForeignKey(Farm, on_delete=models.CASCADE, related_name="growing_events")
    planting = models.ForeignKey(Planting, on_delete=models.PROTECT, null=True, blank=True, related_name="events")
    part = models.ForeignKey(PlantingPart, on_delete=models.PROTECT, null=True, blank=True)
    resulting_part = models.ForeignKey(
        PlantingPart,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="originating_events",
    )
    zones = models.ManyToManyField(Zone, related_name="growing_events", blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    happened_on = models.DateField()
    note = models.TextField(blank=True, max_length=4000)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    unit = models.CharField(max_length=8, choices=StockUnit, blank=True)
    approximate = models.BooleanField(default=False)
    correction_of = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="corrections"
    )
    voids_original = models.BooleanField(default=False)
    changes_quantity = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField(default=uuid4)

    class Meta:
        ordering = ["-happened_on", "-created_at", "-pk"]
        indexes = [models.Index(fields=["farm", "-happened_on"], name="planner_events_by_day")]
        constraints = [models.UniqueConstraint(fields=["farm", "request_id"], name="planner_one_event_request")]

    def __str__(self):
        return self.get_kind_display()


class EventPhoto(models.Model):
    event = models.OneToOneField(GrowingEvent, on_delete=models.CASCADE, related_name="photo")
    jpeg = models.BinaryField()


class TaskSeries(models.Model):
    class Mode(models.TextChoices):
        INTERVAL = "interval", _("Кожні N календарних днів")
        WEEKLY = "weekly", _("У дні тижня")
        AFTER_FACT = "after_fact", _("Через N днів після виконання")

    farm = models.ForeignKey(Farm, on_delete=models.CASCADE, related_name="task_series")
    title = models.CharField(_("Назва справи"), max_length=160)
    kind = models.CharField(_("Дія"), max_length=12, choices=GrowingEvent.Kind.choices, default=GrowingEvent.Kind.NOTE)
    planting = models.ForeignKey(Planting, on_delete=models.PROTECT, null=True, blank=True, verbose_name=_("Посадка"))
    zone = models.ForeignKey(Zone, on_delete=models.PROTECT, null=True, blank=True, verbose_name=_("Зона"))
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name=_("Виконавець")
    )
    note = models.TextField(_("Нотатка"), blank=True, max_length=4000)
    quantity = models.DecimalField(_("Плановий обсяг"), max_digits=12, decimal_places=3, null=True, blank=True)
    quantity_unit = models.CharField(_("Одиниця обсягу врожаю"), max_length=8, choices=StockUnit, blank=True)
    starts_on = models.DateField(_("Перший строк"))
    ends_on = models.DateField(_("Повторювати до"))
    mode = models.CharField(_("Повторення"), max_length=12, choices=Mode.choices)
    interval = models.PositiveSmallIntegerField(_("Крок у днях"), default=1)
    weekdays = models.JSONField(default=list, blank=True)
    rule_from = models.DateField(null=True, blank=True)
    paused = models.BooleanField(_("Пауза"), default=False)
    timezone = models.CharField(max_length=64)
    revision = models.PositiveIntegerField(default=0)
    request_id = models.UUIDField(default=uuid4)

    class Meta:
        ordering = ["title", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["farm", "request_id"], name="planner_one_series_request"),
            models.CheckConstraint(
                condition=models.Q(ends_on__gte=models.F("starts_on")), name="planner_series_period"
            ),
            models.CheckConstraint(condition=models.Q(interval__gte=1), name="planner_series_positive_interval"),
        ]

    def __str__(self):
        return self.title


class WorkTask(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", _("Заплановано")
        PARTIAL = "partial", _("Частково виконано")
        DONE = "done", _("Виконано")
        CANCELLED = "cancelled", _("Скасовано")

    farm = models.ForeignKey(Farm, on_delete=models.CASCADE, related_name="work_tasks")
    title = models.CharField(_("Назва справи"), max_length=160)
    kind = models.CharField(_("Дія"), max_length=12, choices=GrowingEvent.Kind.choices, default=GrowingEvent.Kind.NOTE)
    planting = models.ForeignKey(
        Planting,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="work_tasks",
        verbose_name=_("Посадка"),
    )
    zone = models.ForeignKey(Zone, on_delete=models.PROTECT, null=True, blank=True, verbose_name=_("Зона"))
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_planner_tasks",
        verbose_name=_("Виконавець"),
    )
    needs_assignment = models.BooleanField(default=False)
    due_on = models.DateField(_("Заплановано на"), null=True, blank=True)
    quantity = models.DecimalField(_("Плановий обсяг"), max_digits=12, decimal_places=3, null=True, blank=True)
    quantity_unit = models.CharField(_("Одиниця обсягу врожаю"), max_length=8, choices=StockUnit, blank=True)
    completed_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    note = models.TextField(_("Нотатка"), blank=True, max_length=4000)
    revision = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField(default=uuid4)
    series = models.ForeignKey(TaskSeries, on_delete=models.PROTECT, null=True, blank=True, related_name="occurrences")
    occurrence_on = models.DateField(null=True, blank=True)
    schedule_override = models.BooleanField(default=False)
    series_suppressed = models.BooleanField(default=False)
    plan = models.ForeignKey("GrowingPlan", on_delete=models.PROTECT, null=True, blank=True, related_name="tasks")
    template_step_key = models.SlugField(max_length=40, blank=True)
    plan_override = models.BooleanField(default=False)

    class Meta:
        ordering = [models.F("due_on").asc(nulls_last=True), "pk"]
        constraints = [
            models.UniqueConstraint(fields=["farm", "request_id"], name="planner_one_task_request"),
            models.UniqueConstraint(fields=["series", "occurrence_on"], name="planner_one_series_occurrence"),
        ]
        indexes = [models.Index(fields=["farm", "status", "due_on"], name="planner_tasks_by_status")]

    def __str__(self):
        return self.title

    @property
    def remaining_quantity(self):
        return self.quantity - self.completed_quantity if self.quantity is not None else None


class TaskCompletion(models.Model):
    task = models.ForeignKey(WorkTask, on_delete=models.PROTECT, related_name="completions")
    event = models.OneToOneField(GrowingEvent, on_delete=models.PROTECT, related_name="task_completion")
    full = models.BooleanField()
    amount = models.DecimalField(max_digits=12, decimal_places=3, null=True)


class CatalogIntentConversion(models.Model):
    nonce = models.UUIDField(unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    planting = models.OneToOneField(Planting, on_delete=models.CASCADE, related_name="catalog_conversion")


class LegacyPlantLink(models.Model):
    source = models.OneToOneField(
        "diary.Plant",
        on_delete=models.SET_NULL,
        null=True,
        related_name="planner_link",
    )
    planting = models.OneToOneField(Planting, on_delete=models.CASCADE, related_name="legacy_link")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    linked_at = models.DateTimeField(auto_now_add=True)


class DigestPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="planner_digest")
    public_id = models.UUIDField(default=uuid4, unique=True, editable=False)
    email = models.EmailField(blank=True)
    enabled = models.BooleanField(_("Отримувати щоденний email"), default=False)
    timezone = models.CharField(_("Часовий пояс"), max_length=64, default="Europe/Kyiv")
    delivery_time = models.TimeField(_("Місцевий час надсилання"))
    confirmation_nonce = models.UUIDField(default=uuid4, editable=False)
    confirmation_requested_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)


class DigestDelivery(models.Model):
    class State(models.TextChoices):
        RESERVED = "reserved", _("Зарезервовано")
        SENT = "sent", _("Надіслано")
        SKIPPED = "skipped", _("Пропущено")
        UNKNOWN = "unknown", _("Потребує звірки")

    preference = models.ForeignKey(DigestPreference, on_delete=models.CASCADE, related_name="deliveries")
    local_day = models.DateField()
    state = models.CharField(max_length=8, choices=State.choices, default=State.RESERVED)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["preference", "local_day"], name="planner_one_daily_email_digest"),
        ]


class GrowingTemplate(models.Model):
    class State(models.TextChoices):
        DRAFT = "draft", _("Чернетка")
        PUBLISHED = "published", _("Опубліковано")
        WITHDRAWN = "withdrawn", _("Відкликано")

    class Method(models.TextChoices):
        DIRECT = "direct", _("Прямий посів")
        SEEDLINGS = "seedlings", _("Через розсаду")
        EXISTING = "existing", _("Вже росте")

    family = models.SlugField(_("Серія версій"), max_length=80)
    version = models.PositiveIntegerField(_("Версія"), default=1)
    title = models.CharField(_("Назва шаблону"), max_length=160)
    crop = models.ForeignKey("classifier.Category", on_delete=models.PROTECT, verbose_name=_("Культура"))
    variety = models.ForeignKey("posts.Post", on_delete=models.PROTECT, null=True, blank=True, verbose_name=_("Сорт"))
    country = models.ForeignKey(
        "classifier.Country", on_delete=models.PROTECT, null=True, blank=True, verbose_name=_("Країна")
    )
    region = models.ForeignKey(
        "classifier.Region", on_delete=models.PROTECT, null=True, blank=True, verbose_name=_("Регіон")
    )
    method = models.CharField(_("Метод"), max_length=12, choices=Method.choices)
    environment = models.CharField(_("Умови вирощування"), max_length=16, choices=Zone.Environment.choices)
    source_url = models.URLField(_("Джерело"), max_length=500)
    assumption = models.CharField(_("Припущення та межі відповідності"), max_length=400)
    steps = models.JSONField(_("Рядки шаблону"))
    state = models.CharField(_("Стан"), max_length=12, choices=State.choices, default=State.DRAFT)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, editable=False)
    published_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        ordering = ["title", "-version", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["family", "version"], name="planner_one_template_version"),
            models.CheckConstraint(condition=models.Q(version__gte=1), name="planner_template_positive_version"),
        ]

    def __str__(self):
        return f"{self.title} · v{self.version}"

    def clean(self):
        if self.region_id and (not self.country_id or self.region.country_id != self.country_id):
            raise ValidationError({"region": _("Виберіть регіон відповідної країни.")})
        if not isinstance(self.steps, list) or not 1 <= len(self.steps) <= 24:
            raise ValidationError({"steps": _("Шаблон має містити від 1 до 24 рядків.")})
        keys = set()
        for row in self.steps:
            if not isinstance(row, dict):
                raise ValidationError({"steps": _("Кожен рядок має бути JSON-об’єктом.")})
            key, title, kind = (row.get(field) for field in ("key", "title", "kind"))
            earliest, latest = (row.get(field) for field in ("earliest", "latest"))
            if (
                not isinstance(key, str)
                or not 1 <= len(key) <= 40
                or not key.isascii()
                or not key.replace("-", "").replace("_", "").isalnum()
                or key in keys
                or not isinstance(title, str)
                or not 1 <= len(title.strip()) <= 160
                or kind not in [value for value in GrowingEvent.Kind.values if value != "correct"]
                or not isinstance(earliest, int)
                or isinstance(earliest, bool)
                or not isinstance(latest, int)
                or isinstance(latest, bool)
                or not 0 <= earliest <= latest <= 365
            ):
                raise ValidationError(
                    {"steps": _("Потрібні унікальні key, title, kind і допустимі earliest/latest у днях.")}
                )
            keys.add(key)


class GrowingPlan(models.Model):
    planting = models.ForeignKey(Planting, on_delete=models.PROTECT, related_name="growing_plans")
    template = models.ForeignKey(GrowingTemplate, on_delete=models.PROTECT, related_name="confirmed_plans")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    anchor = models.DateField()
    basis = models.CharField(max_length=16)
    context = models.JSONField()
    steps = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    request_id = models.UUIDField(default=uuid4, unique=True)
