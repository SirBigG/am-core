from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from core.classifier.models import Category, Country
from core.posts.attribute_validation import validate_category_attributes
from core.posts.category_attributes import rebuild_post_attribute_values
from core.posts.localized_content import clean_rich_text
from core.posts.metadata import resolve_publication_metadata
from core.posts.models import Photo, Post
from core.posts.original_editorial import save_original_fields, stage_original


class CategoryTreeSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(read_only=True)
    title = serializers.CharField(source="value", read_only=True)
    children = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ("id", "slug", "title", "children")

    def get_children(self, instance):
        children = instance.get_children().filter(is_active=True).order_by("tree_id", "lft")
        return CategoryTreeSerializer(children, many=True).data


class CountrySerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(read_only=True)
    title = serializers.CharField(source="value", read_only=True)

    class Meta:
        model = Country
        fields = ("id", "slug", "short_slug", "title")


class PostPhotoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Photo
        fields = ("id", "image", "description", "author", "source")


class PostCategorySerializer(serializers.ModelSerializer):
    title = serializers.CharField(source="value", read_only=True)

    class Meta:
        model = Category
        fields = ("id", "slug", "title")


class PostCountrySerializer(CountrySerializer):
    pass


class ContentPostSerializer(serializers.ModelSerializer):
    publisher = serializers.PrimaryKeyRelatedField(read_only=True)
    rubric = serializers.PrimaryKeyRelatedField(queryset=Category.objects.filter(is_active=True))
    country = serializers.PrimaryKeyRelatedField(queryset=Country.objects.all(), allow_null=True, required=False)
    photos = PostPhotoSerializer(source="photo", many=True, read_only=True)
    tags = serializers.SlugRelatedField(many=True, read_only=True, slug_field="name")
    url = serializers.CharField(source="absolute_url", read_only=True)
    resolved_metadata = serializers.SerializerMethodField()
    review_original = serializers.BooleanField(write_only=True, required=False)

    class Meta:
        model = Post
        fields = (
            "id",
            "title",
            "text",
            "slug",
            "work_status",
            "author",
            "source",
            "sources",
            "publisher",
            "publish_date",
            "update_date",
            "hits",
            "status",
            "rubric",
            "country",
            "meta_description",
            "meta_title",
            "resolved_metadata",
            "review_original",
            "url",
            "tags",
            "category_attributes",
            "photos",
        )
        read_only_fields = ("slug", "publisher", "publish_date", "update_date", "hits", "url", "tags", "photos")
        extra_kwargs = {
            "title": {"required": True},
            "text": {"required": True},
        }

    def validate_text(self, body):
        if not clean_rich_text(body, original=True).strip():
            raise serializers.ValidationError("A title and body are required.")
        return body

    def validate(self, attrs):
        category = attrs.get("rubric") or getattr(self.instance, "rubric", None)
        if category and "category_attributes" in attrs:
            try:
                supplied = validate_category_attributes(category, attrs["category_attributes"])
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"category_attributes": exc.messages}) from exc
            historical = dict(getattr(self.instance, "category_attributes", {}) or {})
            historical.pop(str(category.pk), None)
            historical.update(supplied)
            attrs["category_attributes"] = historical
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        category = Category.objects.select_for_update().get(pk=validated_data["rubric"].pk)
        if "category_attributes" in validated_data:
            try:
                validated_data["category_attributes"] = validate_category_attributes(
                    category, validated_data["category_attributes"]
                )
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"category_attributes": exc.messages}) from exc
        validated_data.pop("review_original", None)
        validated_data["status"] = False
        post = super().create(validated_data)
        if category.parent_id:
            # The first save assigns the PK; the existing Post.save URL logic
            # can now persist a canonical route before the create transaction
            # commits, without relying on a later GET or editorial update.
            post.rubric = category
            post.save(update_fields=["absolute_url"])
        rebuild_post_attribute_values(post)
        post._editorial_proposal = stage_original(post=post, actor=post.publisher, fields=validated_data, new=True)
        return post

    @transaction.atomic
    def update(self, instance, validated_data):
        # Serialize editorial writes before replacing the JSON and derived rows.
        instance = Post.objects.select_for_update().get(pk=instance.pk)
        if "category_attributes" in validated_data or "rubric" in validated_data:
            category = validated_data.get("rubric", instance.rubric)
            Category.objects.select_for_update().get(pk=category.pk)
        if "category_attributes" in validated_data:
            category = validated_data.get("rubric", instance.rubric)
            supplied = validated_data["category_attributes"].get(str(category.pk), {})
            try:
                validated = validate_category_attributes(category, {str(category.pk): supplied})
                supplied = validated.get(str(category.pk), {})
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"category_attributes": exc.messages}) from exc
            historical = dict(instance.category_attributes or {})
            historical.pop(str(category.pk), None)
            if supplied:
                historical[str(category.pk)] = supplied
            validated_data["category_attributes"] = historical
        changed = "category_attributes" in validated_data or "rubric" in validated_data
        proposal = save_original_fields(instance, self.context["request"].user, validated_data)
        if proposal and not changed:
            validated_data.pop("update_date", None)
        post = super().update(instance, validated_data)
        post._editorial_proposal = proposal
        if changed:
            rebuild_post_attribute_values(post)
        return post

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["rubric"] = PostCategorySerializer(instance.rubric).data
        data["country"] = PostCountrySerializer(instance.country).data if instance.country else None
        proposal = getattr(instance, "_editorial_proposal", None)
        data["published"] = bool(instance.status and instance.publish_date <= timezone.now())
        data["editorial_status"] = proposal.status if proposal else ("published" if data["published"] else "draft")
        data["editorial_revision_id"] = proposal.pk if proposal else None
        if not data["published"]:
            data["url"] = ""
        return data

    def get_resolved_metadata(self, instance):
        return resolve_publication_metadata(instance)
