from django.db import transaction
from rest_framework import serializers

from core.classifier.models import Category
from core.posts.localized_content import clean_rich_text
from core.posts.models import Photo, Post
from core.posts.original_editorial import save_original_fields, stage_original


class AbsoluteUrlMixin:
    def get_abs_url(self, instance):
        return instance.get_absolute_url()


class PhotoSerializer(serializers.ModelSerializer):
    description = serializers.CharField(required=False)
    author = serializers.CharField(required=False)
    source = serializers.CharField(required=False)
    image = serializers.ImageField()

    class Meta:
        model = Photo
        fields = ("description", "author", "source", "image")


class PhotoThumbnailSerializer(PhotoSerializer):
    """For make thumbnails in lists."""

    # TODO: parametrization
    image = serializers.SerializerMethodField()

    @staticmethod
    def get_image(obj):
        return obj.thumbnail(340, 230)


class PostSerializer(serializers.ModelSerializer):
    title = serializers.CharField(max_length=500)
    text = serializers.CharField()
    author = serializers.CharField(max_length=250)
    source = serializers.CharField(max_length=250)
    status = serializers.BooleanField()
    photo = PhotoSerializer(many=True, source="photo.all")

    class Meta:
        model = Post
        fields = (
            "title",
            "text",
            "author",
            "source",
            "status",
            "photo",
        )


class ShortPostSerializer(AbsoluteUrlMixin, serializers.ModelSerializer):
    title = serializers.CharField(max_length=500)
    text = serializers.CharField()
    url = serializers.SerializerMethodField("get_abs_url")
    photo = PhotoSerializer(source="photo.first")

    class Meta:
        model = Post
        fields = (
            "title",
            "text",
            "url",
            "photo",
        )


class ShortPostListSerializer(ShortPostSerializer):
    photo = PhotoThumbnailSerializer(source="photo.first")


class CategoryPKRelatedField(serializers.RelatedField):
    # TODO: changing null error message to required
    def to_internal_value(self, data):
        return self.get_queryset().get(pk=data)

    def to_representation(self, value):
        return {"pk": value.pk, "value": str(value)}


class UserPostSerializer(AbsoluteUrlMixin, serializers.ModelSerializer):
    """Serializer for user post view set.

    By default created with inactive status.
    """

    title = serializers.CharField(max_length=500)
    text = serializers.CharField()
    source = serializers.CharField(max_length=250, required=False)
    status = serializers.BooleanField(required=False)
    url = serializers.SerializerMethodField("get_abs_url")
    rubric = CategoryPKRelatedField(queryset=Category.objects.filter(level=1))
    photo = PhotoSerializer(source="photo.first", read_only=True)
    photos = serializers.ListField(child=serializers.ImageField(), allow_empty=False, write_only=True)

    class Meta:
        model = Post
        fields = (
            "id",
            "title",
            "text",
            "source",
            "status",
            "rubric",
            "url",
            "photos",
            "photo",
        )

    def validate_text(self, body):
        if not clean_rich_text(body, original=True).strip():
            raise serializers.ValidationError("A title and body are required.")
        return body

    def validate(self, attrs):
        # DRF treats omitted multipart checkboxes as false by default.
        if "status" not in self.initial_data:
            attrs.pop("status", None)
        return attrs

    def get_abs_url(self, instance):
        return instance.get_absolute_url() if instance.status else ""

    def to_representation(self, instance):
        data = super().to_representation(instance)
        revision = getattr(instance, "_editorial_proposal", None)
        data["editorial_revision_id"] = revision.pk if revision else None
        data["editorial_status"] = revision.status if revision else ("published" if instance.status else "draft")
        return data

    @transaction.atomic
    def update(self, instance, validated_data):
        instance = Post.objects.select_for_update().get(pk=instance.pk)
        photos = validated_data.pop("photos", [])
        revision = save_original_fields(instance, self.context["request"].user, validated_data)
        post = super().update(instance, validated_data)
        for image in photos:
            Photo.objects.create(image=image, post=post)
        post._editorial_proposal = revision
        return post

    @transaction.atomic
    def create(self, validated_data):
        """Create a non-public original and attach its submitted photos."""
        photos = validated_data.pop("photos")
        rubric = validated_data.pop("rubric")
        user_rubric, created = Category.objects.get_or_create(
            defaults={"slug": "%s-user" % rubric.slug}, **{"parent": rubric, "value": "Статті користувачів"}
        )
        validated_data.update(rubric=user_rubric, status=False)
        post = Post.objects.create(**validated_data)
        post.get_absolute_url()
        post._editorial_proposal = stage_original(post=post, actor=post.publisher, fields=validated_data, new=True)
        for image in photos:
            Photo.objects.create(image=image, post=post)
        return post
