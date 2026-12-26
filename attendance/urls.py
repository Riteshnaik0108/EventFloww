from django.urls import path

from . import views

urlpatterns = [
    path('', views.AttendanceHomeView.as_view(), name='attendance_home'),
    path('event/<int:pk>/', views.CheckInDeskView.as_view(), name='checkin_desk'),
    path('event/<int:pk>/scan/', views.ScanView.as_view(), name='checkin_scan'),
    path('event/<int:pk>/attendees/', views.AttendeeListView.as_view(), name='attendee_list'),
]
