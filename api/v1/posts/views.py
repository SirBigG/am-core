from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet

from api.v1.posts.permissions import UserPostPermissions
from api.v1.posts.serializers import ShortPostListSerializer, UserPostSerializer
from core.posts.localized_models import OriginalArticle
from core.posts.models import Post, UsefulStatistic
from core.posts.original_editorial import DETAIL_VISIBILITY


class SmallPagesPagination(PageNumberPagination):
    page_size = 10


class ApiPostList(ListAPIView):
    """Returns all active posts."""

    queryset = Post.objects.filter(status=1).order_by("-id")
    serializer_class = ShortPostListSerializer
    pagination_class = SmallPagesPagination


class RandomListPaginator(PageNumberPagination):
    page_size = 4


class RandomApiPostList(ListAPIView):
    """Returned five random post objects."""

    queryset = Post.objects.filter(status=1).order_by("?")
    serializer_class = ShortPostListSerializer
    pagination_class = RandomListPaginator


class UserPostsViewSet(ModelViewSet):
    """Working just with user posts."""

    serializer_class = UserPostSerializer
    pagination_class = SmallPagesPagination
    permission_classes = [UserPostPermissions, IsAuthenticated]

    def get_queryset(self):
        return Post.objects.filter(publisher=self.request.user)

    def perform_create(self, serializer):
        """Adding some extra data to created object."""
        serializer.save(publisher=self.request.user)

    @transaction.atomic
    def perform_destroy(self, instance):
        post = get_object_or_404(self.get_queryset().select_for_update(), pk=instance.pk)
        if post.status or not OriginalArticle.objects.filter(post=post, awaiting_first_publication=True).exists():
            raise PermissionDenied(_("Only a draft that has never been published can be deleted here."))
        super().perform_destroy(post)


class PostView(APIView):
    permission_classes = []

    def post(self, request, *args, **kwargs):
        posts = Post.objects.filter(DETAIL_VISIBILITY)
        post = get_object_or_404(posts, pk=request.data.get("post_id"))
        posts.filter(pk=post.pk).update(hits=F("hits") + 1)
        return Response({"code": 200, "message": "Success"})


class PostUsefulView(APIView):
    permission_classes = []

    def post(self, request, *args, **kwargs):
        if request.data and "fingerprint" in request.data:
            if UsefulStatistic.objects.filter(**request.data).exists() is False:
                UsefulStatistic.objects.create(**request.data)
        return Response({"code": 200, "message": "Success"})
