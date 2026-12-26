"""Account management views of the web UI: deleting the signed-in user's own account; and the
apple-app-site-association file that lets the iPhone app use the site's passkeys."""

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views import View

from accounts.apple import APPLE_REFRESH_TOKEN_SESSION_KEY

from .authentication import signed_in_user
from .forms import DeleteAccountForm
from .services import delete_account


class AccountDeleteView(LoginRequiredMixin, View):
    """Explain what deleting the account removes and delete it after the user confirms (POST only)."""

    template_name = "mampio/account_delete.html"

    def get(self, request: HttpRequest) -> HttpResponse:
        """Show the explanation and the confirmation form."""
        form = DeleteAccountForm(user=signed_in_user(request))
        return render(request, self.template_name, {"form": form})

    def post(self, request: HttpRequest) -> HttpResponse:
        """Delete the account, log out and go to the login page; a wrong confirmation deletes nothing."""
        user = signed_in_user(request)
        form = DeleteAccountForm(request.POST, user=user)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})
        apple_refresh_token = request.session.get(APPLE_REFRESH_TOKEN_SESSION_KEY, "")
        logout(request)
        apple_done = delete_account(user, apple_refresh_token=apple_refresh_token)
        messages.success(request, _("Your account has been deleted."))
        if not apple_done:
            messages.info(
                request,
                _("To end the connection with Apple too, remove Mampio in the settings of your Apple Account under "
                  "“Sign in with Apple”."),
            )
        return redirect("account_login")


def apple_app_site_association(request: HttpRequest) -> JsonResponse:
    """Name the iPhone app (settings.APPLE_APP_ID) as allowed to use this site's passkeys; 404 without an app.

    iOS fetches this file without cookies and follows no redirects; it must be JSON.
    """
    if not settings.APPLE_APP_ID:
        raise Http404
    return JsonResponse({"webcredentials": {"apps": [settings.APPLE_APP_ID]}})
