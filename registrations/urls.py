from django.urls import path

from . import views

urlpatterns = [
    path('register/<int:event_pk>/', views.RegisterView.as_view(), name='register'),
    path('my/', views.MyDashboardView.as_view(), name='my_dashboard'),
    path('registrations/', views.RegistrationListView.as_view(), name='registration_list'),
    path('registrations/group/<str:group_id>/', views.GroupDetailView.as_view(), name='group_detail'),
    path('registrations/<str:reg_id>/cancel/', views.CancelRegistrationView.as_view(), name='registration_cancel'),
]
