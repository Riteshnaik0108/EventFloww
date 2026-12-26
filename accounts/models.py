from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        SUPER_ADMIN = 'super_admin', 'Super Admin'
        MANAGER = 'manager', 'Event Manager'
        VOLUNTEER = 'volunteer', 'Volunteer'
        PARTICIPANT = 'participant', 'Participant'

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.PARTICIPANT)
    phone = models.CharField(max_length=20, blank=True)

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.SUPER_ADMIN
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def is_super_admin(self):
        return self.role == self.Role.SUPER_ADMIN

    @property
    def is_event_staff(self):
        """Super Admins and Event Managers can create and manage events."""
        return self.role in (self.Role.SUPER_ADMIN, self.Role.MANAGER)
