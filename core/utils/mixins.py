class PaginatedCanonicalMixin:
    """Expose the resolved page for indexable lists with no filters or sort."""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        page = context["page_obj"]
        if page.number > 1 and self.request.GET.keys() == {"page"} and len(self.request.GET.getlist("page")) == 1:
            context["canonical_page"] = page.number
        return context
