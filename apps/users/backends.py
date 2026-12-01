"""The sign-in backend: allauth's, except that the right password for an account still waiting
for approval counts as a sign-in rather than a failure, so django-axes never locks a pending
person out for checking on their account. They still get no session: the adapter's `pre_login`
and `login` send them to the waiting page, and `get_user` loads only active accounts."""

from allauth.account.auth_backends import AuthenticationBackend


class ApprovalAuthenticationBackend(AuthenticationBackend):
    def user_can_authenticate(self, user):
        # Django's backend refuses inactive users, and a refused right password is a failed
        # sign-in to axes. A pending account is inactive only because it waits for approval.
        return super().user_can_authenticate(user) or getattr(user, "is_pending_approval", False)

    def get_user(self, user_id):
        # Sessions load active accounts only, pending or not (user_can_authenticate above is
        # for the password check alone).
        user = super().get_user(user_id)
        return user if user is not None and user.is_active else None
