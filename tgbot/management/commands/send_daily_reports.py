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
    help = "Ежедневные отчёты пользователям в Telegram"

    def handle(self, *args, **options):
        token = get_token()
        bot = Bot(token)
        today = date.today()

        profiles = TelegramProfile.objects.select_related("user").exclude(telegram_id__isnull=True)
        sent = 0
        for profile in profiles:
            user = profile.user
            qs = Transaction.objects.filter(user=user, date=today)
            income = qs.filter(type=Transaction.INCOME).aggregate(total=Sum("amount"))["total"] or 0
            expense = qs.filter(type=Transaction.EXPENSE).aggregate(total=Sum("amount"))["total"] or 0
            balance = income - expense
            text = (
                f"Ежедневная сводка за {today:%d.%m.%Y}:\n"
                f"Доход: {income}\nРасход: {expense}\nБаланс: {balance}"
            )

            try:
                # aiogram send_message is async; use simple runner
                import asyncio

                async def _send():
                    await bot.send_message(profile.telegram_id, text)

                asyncio.run(_send())
                sent += 1
            except Exception as e:
                self.stderr.write(self.style.ERROR(f"Не удалось отправить {user} ({profile.telegram_id}): {e}"))

        self.stdout.write(self.style.SUCCESS(f"Отправлено сообщений: {sent}"))

