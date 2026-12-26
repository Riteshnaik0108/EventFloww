from django.conf import settings
from django.db import models
from django.utils import timezone


class ScanLog(models.Model):
    """An audit trail: every scan attempt is stored, whether it worked or not."""

    class Result(models.TextChoices):
        CHECKED_IN = 'checked_in', 'Checked in'
        DUPLICATE = 'duplicate', 'Already checked in'
        INVALID = 'invalid', 'Invalid ticket'
        WRONG_EVENT = 'wrong_event', 'Wrong event'
        CANCELLED = 'cancelled', 'Cancelled ticket'

    event = models.ForeignKey('events.Event', on_delete=models.CASCADE, related_name='scan_logs')
    registration = models.ForeignKey('registrations.Registration', on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name='scan_logs')
    scanned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, related_name='scans')
    result = models.CharField(max_length=15, choices=Result.choices)
    method = models.CharField(max_length=10, blank=True)
    raw_input = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at', '-pk']

    def __str__(self):
        return f'{self.get_result_display()} · {self.event}'
