"""Account management views of the web UI: deleting the signed-in user's own account."""

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views import View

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
        logout(request)
        delete_account(user)
        messages.success(request, _("Your account has been deleted."))
        return redirect("account_login")
