from django import forms
from .models import Transaction
from .models import Category


class TransactionForm(forms.ModelForm):
    class Meta:
        model = Transaction
        fields = ["type", "amount", "date", "category", "description"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }
        labels = {
            "type": "Тип",
            "amount": "Сумма",
            "date": "Дата",
            "category": "Категория",
            "description": "Описание",
        }

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        # Определяем тип транзакции с учётом отправленных данных, initial и instance
        txn_type = (
            (self.data.get('type') if self.data else None)
            or self.initial.get('type')
            or getattr(self.instance, 'type', None)
            or Transaction.EXPENSE
        )
        # Фильтруем категории по назначению
        if txn_type == Transaction.INCOME:
            kind_filter = ['income', 'both']
        else:
            kind_filter = ['expense', 'both']
        qs = Category.objects.filter(kind__in=kind_filter)
        # Категории общие для всех пользователей, фильтрация по user не требуется
        self.fields['category'].queryset = qs

