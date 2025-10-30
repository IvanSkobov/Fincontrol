from django.contrib import admin

from .models import Category, Transaction


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "parent", "budget_monthly", "limit_monthly")
    search_fields = ("name",)
    list_filter = ("parent",)


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("id", "date", "type", "category", "amount", "user")
    list_filter = ("type", "category", "date")
    search_fields = ("description",)
    autocomplete_fields = ("category", "user")
