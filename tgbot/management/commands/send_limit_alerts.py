import os
from datetime import date

from aiogram import Bot
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum

from finance.models import Transaction
from tgbot.models import TelegramProfile


def get_token() -> str:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise CommandError("Переменная окружения TELEGRAM_BOT_TOKEN не установлена")
    return token


class Command(BaseCommand):
    help = "Отправка уведомлений о превышении лимитов по категориям"

    def handle(self, *args, **options):
        token = get_token()
        bot = Bot(token)
        end = date.today()
        start = end.replace(day=1)
        profiles = TelegramProfile.objects.select_related("user").exclude(telegram_id__isnull=True)
        sent = 0
        for profile in profiles:
            user = profile.user
            overs = (
                Transaction.objects.filter(user=user, type=Transaction.EXPENSE, date__gte=start, date__lte=end)
                .values("category__name", "category__limit_monthly")
                .annotate(total=Sum("amount"))
            )
            alert_lines = []
            for r in overs:
                limit = r["category__limit_monthly"]
                total = r["total"] or 0
                if limit and float(total) >= float(limit):
                    alert_lines.append(f"{r['category__name']}: {total} из {limit}")
            if alert_lines:
                text = "Превышение лимитов:\n" + "\n".join(alert_lines)
                import asyncio

                async def _send():
                    await bot.send_message(profile.telegram_id, text)

                try:
                    asyncio.run(_send())
                    sent += 1
                except Exception:
                    pass
        self.stdout.write(self.style.SUCCESS(f"Отправлено уведомлений: {sent}"))

