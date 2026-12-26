from django.urls import path

from . import views

urlpatterns = [
    path('', views.FinanceOverviewView.as_view(), name='finance_overview'),
    path('event/<int:pk>/', views.EventBudgetView.as_view(), name='finance_event'),
    path('event/<int:pk>/allocations/', views.AllocationView.as_view(), name='finance_allocations'),
    path('expenses/', views.ExpenseListView.as_view(), name='expense_list'),
    path('expenses/new/', views.ExpenseCreateView.as_view(), name='expense_create'),
    path('expenses/export/', views.ExpenseExportView.as_view(), name='expense_export'),
    path('expenses/<int:pk>/edit/', views.ExpenseUpdateView.as_view(), name='expense_update'),
    path('expenses/<int:pk>/delete/', views.ExpenseDeleteView.as_view(), name='expense_delete'),
    path('expenses/<int:pk>/status/', views.ExpenseStatusView.as_view(), name='expense_status'),
    path('expenses/<int:pk>/receipt/', views.ExpenseReceiptView.as_view(), name='expense_receipt'),
]
