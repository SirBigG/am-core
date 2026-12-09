from datetime import timedelta
from io import BytesIO

from django.conf import settings
from django.core.files import File
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps
from transliterate import slugify

from core.classifier.models import Category
from core.utils.images import unique_image_name

DEFAULT_IMAGE_WIDTH = 1200
DEFAULT_MAX_PHOTOS = 5


def advert_active_since():
    return timezone.now() - timedelta(days=settings.ADVERT_ACTIVE_DAYS)


class ActiveAdvertsManager(models.Manager):
    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .filter(
                is_active=True,
                updated__gte=advert_active_since(),
            )
        )

    def for_category(self, category):
        return self.get_queryset().filter(category__in=category.get_descendants(include_self=True))


def prepare_advert_image(image):
    im = Image.open(BytesIO(image.read()))
    im = ImageOps.exif_transpose(im)
    if im.mode != "RGB":
        im = im.convert("RGB")
    width = min(im.size[0], getattr(settings, "ADVERT_IMAGE_WIDTH", DEFAULT_IMAGE_WIDTH))
    if im.size[0] > width:
        im = im.resize((width, int(float(im.size[1]) * float(width / float(im.size[0])))), Image.LANCZOS)
    output = BytesIO()
    im.save(output, format="JPEG", quality=88, optimize=True, progressive=True)
    output.seek(0)
    return File(output, unique_image_name(prefix="advert", extension="jpg"))


class Advert(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="adverts", null=True, blank=True
    )
    title = models.CharField(max_length=512)
    description = models.TextField()
    category = models.ForeignKey(Category, blank=True, null=True, on_delete=models.SET_NULL)
    image = models.ImageField(upload_to="adverts/images", verbose_name=_("image"), blank=True, null=True)
    author = models.CharField(max_length=512, blank=True, null=True)
    contact = models.CharField(max_length=512)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    location = models.ForeignKey(
        "classifier.Location", blank=True, null=True, on_delete=models.SET_NULL, verbose_name=_("user location")
    )
    slug = models.SlugField(max_length=512, blank=True, null=True)
    is_active = models.BooleanField(default=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(default=timezone.now)

    # Stats
    views = models.PositiveIntegerField(default=0)

    active_objects = ActiveAdvertsManager()
    objects = models.Manager()

    class Meta:
        verbose_name = _("advert")
        verbose_name_plural = _("adverts")
        ordering = ["-updated"]
        indexes = [
            models.Index(fields=["created"]),
        ]
        default_manager_name = "objects"

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        """Cut image before save."""
        if not self.slug:
            self.slug = self.make_slug()
        # do not cut if image is not changed
        if self.pk is not None:
            orig = Advert.objects.get(pk=self.pk)
            if orig.image == self.image:
                super().save(*args, **kwargs)
                return
        if self.image:
            self.image = prepare_advert_image(self.image)
        super().save(*args, **kwargs)

    def activate(self):
        self.is_active = True
        self.save()

    def deactivate(self):
        self.is_active = False
        self.save()

    @property
    def public_status(self):
        if not self.is_active:
            return _("Закрито")
        if self.updated < advert_active_since():
            return _("Строк дії минув")
        return _("Активне")

    def make_slug(self):
        return slugify(self.title.lower(), get_language())

    def get_slug(self):
        return self.slug if self.slug else self.make_slug()

    def get_absolute_url(self):
        return reverse("adverts:detail", kwargs={"pk": self.pk, "slug": self.get_slug()})

    @property
    def photo_urls(self):
        urls = []
        if self.image and self.image.name:
            urls.append(self.image.url)
        urls.extend(photo.image.url for photo in self.photos.all() if photo.image and photo.image.name)
        return urls[: get_advert_max_photos()]

    @property
    def primary_image_url(self):
        urls = self.photo_urls
        return urls[0] if urls else ""


class AdvertImage(models.Model):
    advert = models.ForeignKey(Advert, on_delete=models.CASCADE, related_name="photos")
    image = models.ImageField(upload_to="adverts/images", verbose_name=_("image"))
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("advert photo")
        verbose_name_plural = _("advert photos")
        ordering = ["created", "pk"]

    def __str__(self):
        return self.advert.title

    def save(self, *args, **kwargs):
        if self.pk is not None:
            orig = AdvertImage.objects.get(pk=self.pk)
            if orig.image == self.image:
                super().save(*args, **kwargs)
                return
        if self.image:
            self.image = prepare_advert_image(self.image)
        super().save(*args, **kwargs)


def get_advert_max_photos():
    return getattr(settings, "ADVERT_MAX_PHOTOS", DEFAULT_MAX_PHOTOS)
