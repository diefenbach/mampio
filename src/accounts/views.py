"""Account pages where allauth's own view is not enough."""

from typing import Any

from allauth.account.internal.flows.email_verification import consume_email_verification_rate_limit
from allauth.account.models import EmailAddress
from allauth.account.views import EmailView
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.utils.translation import gettext as _

from mampio.authentication import signed_in_user


class ChangeEmailView(EmailView):
    """allauth's page to change the email address, which also says when no confirmation mail went out.

    allauth sends one mail per address every few minutes and silently skips any more.
    """

    def post(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        """Handle the request as allauth does; warn when the limit held back the mail for the pending address."""
        email = request.POST.get("email", "").strip().lower()
        wants_mail = "action_add" in request.POST or "action_send" in request.POST
        held_back = wants_mail and not consume_email_verification_rate_limit(request, email, dry_run=True)
        response = super().post(request, *args, **kwargs)
        pending = EmailAddress.objects.filter(user=signed_in_user(request), email=email, verified=False)
        if held_back and response.status_code == 302 and pending.exists():
            messages.warning(
                request,
                _("An email was just sent to %(email)s. Please wait a few minutes, then use “Send again”.")
                % {"email": email},
            )
        return response
