from django.contrib import admin

from .models import BudgetAllocation, Expense


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ('title', 'event', 'category', 'amount', 'status', 'expense_date')
    list_filter = ('status', 'category')
    search_fields = ('title', 'invoice_number')


@admin.register(BudgetAllocation)
class BudgetAllocationAdmin(admin.ModelAdmin):
    list_display = ('event', 'category', 'amount')
    list_filter = ('category',)
