from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin


class StaffRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Only logged-in Super Admins and Event Managers may open the view.

    Anonymous visitors are redirected to the login page;
    logged-in users with the wrong role get a 403 page.
    """

    def test_func(self):
        return self.request.user.is_event_staff


class VolunteerRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Only logged-in users whose role is Volunteer may enter."""

    def test_func(self):
        user = self.request.user
        return user.role == user.Role.VOLUNTEER
