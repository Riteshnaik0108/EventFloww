from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('events/', include('events.urls')),
    path('tickets/', include('tickets.urls')),
    path('attendance/', include('attendance.urls')),
    path('finance/', include('finance.urls')),
    path('vendors/', include('vendors.urls')),
    path('volunteers/', include('volunteers.urls')),
    path('schedule/', include('schedule.urls')),
    path('', include('registrations.urls')),
    path('', include('accounts.urls')),
    path('', include('core.urls')),
]

# Serve uploaded posters while developing (DEBUG=True only).
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
