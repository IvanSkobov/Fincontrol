from django.conf import settings
from django.db import models


class Category(models.Model):
    KIND_CHOICES = (
        ("expense", "Расход"),
        ("income", "Доход"),
        ("both", "Оба"),
    )
    name = models.CharField(max_length=100, unique=True)
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, default="expense")
    limit_monthly = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    budget_monthly = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.CASCADE, related_name='subcategories')

    class Meta:
        verbose_name = "Категория"
        verbose_name_plural = "Категории"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Transaction(models.Model):
    INCOME = "income"
    EXPENSE = "expense"
    TYPE_CHOICES = [
        (INCOME, "Доход"),
        (EXPENSE, "Расход"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="transactions")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    date = models.DateField()
    type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="transactions")
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Операция"
        verbose_name_plural = "Операции"
        ordering = ["-date", "-id"]

    def __str__(self) -> str:
        sign = "+" if self.type == self.INCOME else "-"
        return f"{self.date} {sign}{self.amount} {self.category.name}"


class SavedReport(models.Model):
    PERIOD_CHOICES = (
        ("day", "День"),
        ("week", "Неделя"),
        ("month", "Месяц"),
        ("year", "Год"),
    )

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_reports")
    name = models.CharField(max_length=120)
    period = models.CharField(max_length=10, choices=PERIOD_CHOICES, default="month")
    # Простая сериализация параметров: категория и тип
    category_id = models.IntegerField(null=True, blank=True)
    txn_type = models.CharField(max_length=10, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Сохранённый отчёт"
        verbose_name_plural = "Сохранённые отчёты"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.name} ({self.period})"


class NotificationSettings(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications_settings")
    daily_digest = models.BooleanField(default=True)
    weekly_digest = models.BooleanField(default=False)
    limit_alerts = models.BooleanField(default=True)
    monthly_budget = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    def __str__(self):
        return f"Уведомления для {self.user}"
