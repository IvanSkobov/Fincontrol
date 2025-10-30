from django.contrib import admin
from .models import TelegramProfile


@admin.register(TelegramProfile)
class TelegramProfileAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "telegram_id", "created_at")
    search_fields = ("user__username", "user__email", "telegram_id")
