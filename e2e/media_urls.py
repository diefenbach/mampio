"""URLs for browser tests that load stored images: the project's URLs plus /media/ from MEDIA_ROOT.

The project serves media only with DEBUG; the `served_media` fixture switches to these URLs.
"""

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.urls import path
from django.views.static import serve

from project.urls import urlpatterns as project_urlpatterns


def media(request: HttpRequest, name: str) -> HttpResponse:
    """Serve a stored file from the MEDIA_ROOT that is active for this test."""
    return serve(request, name, document_root=settings.MEDIA_ROOT)


urlpatterns = [path("media/<path:name>", media), *project_urlpatterns]
