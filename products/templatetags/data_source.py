from django import template
from django.conf import settings
from django.urls import reverse

from config.data_source import get_source

register = template.Library()


@register.simple_tag(takes_context=True)
def suggest_url(context):
    """
    The address the search box asks for suggestions.
    Source "db":  the website's own /products/search/suggest/
    Source "api": the FastAPI service, called by the browser itself (visible in the Network tab).
    """
    request = context.get("request")

    if request is not None and get_source(request) == "api":
        return settings.API_URL.rstrip("/") + "/api/products/search/suggest"

    return reverse("search_suggest")
