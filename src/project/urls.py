"""Root URLs: admin, allauth accounts, the language switch under /i18n/, the REST API under /api/v1/, and the
app. Media is served here only with DEBUG.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from mampio.recipe_views import RecipePublicView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),
    path("i18n/", include("django.conf.urls.i18n")),
    path("api/v1/", include("mampio.api.urls")),
    # Public, outside the app namespace: a shared recipe, found only by its secret token.
    path("r/<str:token>/", RecipePublicView.as_view(), name="recipe-public"),
    path("", include("mampio.urls")),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
