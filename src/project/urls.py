"""Root URLs: admin, allauth accounts, allauth's headless API for the native app under /_allauth/ and its
apple-app-site-association file, the language switch under /i18n/, the REST API under /api/v1/, and the
app. Media is served here only with DEBUG.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from accounts.views import ChangeEmailView
from mampio.account_views import apple_app_site_association
from mampio.recipe_views import RecipePublicView

urlpatterns = [
    path("admin/", admin.site.urls),
    # Passkeys are the only kind of authenticator, so allauth's MFA overview goes straight to their list.
    path("accounts/2fa/", RedirectView.as_view(pattern_name="mfa_list_webauthn")),
    path("accounts/email/", ChangeEmailView.as_view(), name="account_email"),
    path("accounts/", include("allauth.urls")),
    path("_allauth/", include("allauth.headless.urls")),
    path(".well-known/apple-app-site-association", apple_app_site_association, name="apple-app-site-association"),
    path("i18n/", include("django.conf.urls.i18n")),
    path("api/v1/", include("mampio.api.urls")),
    # Public, outside the app namespace: a shared recipe, found only by its secret token.
    path("r/<str:token>/", RecipePublicView.as_view(), name="recipe-public"),
    path("", include("mampio.urls")),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
