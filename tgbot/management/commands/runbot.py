import asyncio
import os
from datetime import date, timedelta
import logging

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command as CommandFilter
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.filters.callback_data import CallbackData
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum
from asgiref.sync import sync_to_async

from finance.models import Transaction, Category, NotificationSettings
from tgbot.models import TelegramProfile


class CategoryCallback(CallbackData, prefix="cat"):
    id: int


class AmountCallback(CallbackData, prefix="amt"):
    category_id: int
    amount: str  # строка для суммы или "custom"


def get_token() -> str:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise CommandError("Переменная окружения TELEGRAM_BOT_TOKEN не установлена")
    return token


# Временное хранилище для ожидаемых сумм (chat_id -> category_id)
_waiting_amount = {}
# Состояние пошаговой регистрации: chat_id -> {'step': 'email'|'password', 'email': str}
_register_state = {}

async def build_dispatcher() -> Dispatcher:
    dp = Dispatcher()

    @dp.message(CommandFilter("start"))
    async def cmd_start(message: Message, bot: Bot):
        # Если нет привязки пользователя — запустить диалог регистрации
        user = await require_linked_user(message)
        if not user:
            _register_state[message.chat.id] = {"step": "email"}
            await message.answer("Вы ещё не зарегистрированы. Укажите email для регистрации:")
            return
        kb = ReplyKeyboardMarkup(keyboard=[
            [KeyboardButton(text="Старт")],
            [KeyboardButton(text="Сегодня"), KeyboardButton(text="Неделя"), KeyboardButton(text="Месяц")],
            [KeyboardButton(text="➕ Добавить трату"), KeyboardButton(text="➕ Добавить доход")]
        ], resize_keyboard=True)
        site_url = "http://127.0.0.1:8000/"
        url_markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🌐 Перейти на сайт", url=site_url)]])
        fio = message.from_user.full_name or message.from_user.username or "Пользователь"
        welcome_text = f"Здравствуйте, {fio}!"
        await message.answer(welcome_text, reply_markup=kb)
        await bot.send_message(message.chat.id, f"Перейдите на сайт: {site_url}", reply_markup=url_markup)

    # Кнопка "Старт" из нижней клавиатуры
    @dp.message(F.text.lower() == "старт")
    async def kb_start(message: Message, bot: Bot):
        await cmd_start(message, bot)

    @dp.message(CommandFilter("link"))
    async def cmd_link(message: Message):
        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            await message.answer("Укажите email: /link email@example.com")
            return
        email = parts[1].strip()
        telegram_id = message.from_user.id
        from django.contrib.auth import get_user_model

        User = get_user_model()
        try:
            # искать по email или username (на сайте username = email)
            try:
                user = await sync_to_async(User.objects.get)(email__iexact=email)
            except User.DoesNotExist:
                user = await sync_to_async(User.objects.get)(username__iexact=email)
        except User.DoesNotExist:
            await message.answer("Пользователь с таким email не найден")
            return
        # Если кто-то уже с этим telegram_id — отвязываем от старого юзера
        profiles = await sync_to_async(list)(TelegramProfile.objects.filter(telegram_id=telegram_id))
        for old in profiles:
            if old.user != user:
                old.telegram_id = None
                await sync_to_async(old.save)()
        # Теперь присваиваем
        profile, _ = await sync_to_async(TelegramProfile.objects.get_or_create)(user=user)
        profile.telegram_id = telegram_id
        await sync_to_async(profile.save)()
        await message.answer("Аккаунт привязан. Теперь доступны все команды бота! (/whoami для проверки)")

    @dp.message(CommandFilter("register"))
    async def cmd_register(message: Message):
        parts = message.text.split(maxsplit=2)
        if len(parts) < 3:
            await message.answer("Использование: /register <email> <password>")
            return
        email = parts[1].strip().lower()
        password = parts[2].strip()
        from django.contrib.auth import get_user_model
        User = get_user_model()
        exists = await sync_to_async(User.objects.filter(email__iexact=email).exists)()
        if exists:
            await message.answer("Такой email уже зарегистрирован. Используйте /link <email>.")
            return
        user = User(username=email, email=email)
        await sync_to_async(user.set_password)(password)
        await sync_to_async(user.save)()
        # Автопривязка к Telegram
        profile, _ = await sync_to_async(TelegramProfile.objects.get_or_create)(user=user)
        profile.telegram_id = message.from_user.id
        await sync_to_async(profile.save)()
        await message.answer("Регистрация выполнена. Аккаунт привязан к вашему Telegram.")

        profile, _ = await sync_to_async(TelegramProfile.objects.get_or_create)(user=user)
        profile.telegram_id = message.from_user.id
        await sync_to_async(profile.save)()
        await message.answer("Аккаунт привязан. Теперь доступны команды: /today, /week, /category <имя>")

    async def require_linked_user(source):
        # source: Message или CallbackQuery
        telegram_id = source.from_user.id if hasattr(source, 'from_user') else source.message.from_user.id
        try:
            profile = await sync_to_async(lambda: TelegramProfile.objects.select_related("user").get(telegram_id=telegram_id))()
            return profile.user
        except TelegramProfile.DoesNotExist:
            # Не найден профиль для telegram_id
            # После /link мы обновим telegram_id, а не просто привяжем второй раз
            return None

    @dp.message(CommandFilter("today"))
    async def cmd_today(message: Message):
        user = await require_linked_user(message)
        if not user:
            return
        today = date.today()
        qs = Transaction.objects.filter(user=user, date=today)
        income = (await sync_to_async(qs.filter(type=Transaction.INCOME).aggregate)(total=Sum("amount")))["total"] or 0
        expense = (await sync_to_async(qs.filter(type=Transaction.EXPENSE).aggregate)(total=Sum("amount")))["total"] or 0
        balance = income - expense
        await message.answer(f"Сегодня: доход {income}, расход {expense}, баланс {balance} (user.id: {user.id})")

    @dp.message(CommandFilter("week"))
    async def cmd_week(message: Message):
        user = await require_linked_user(message)
        if not user:
            return
        today = date.today()
        start = today - timedelta(days=today.weekday())
        qs = Transaction.objects.filter(user=user, date__gte=start, date__lte=today)
        income = (await sync_to_async(qs.filter(type=Transaction.INCOME).aggregate)(total=Sum("amount")))["total"] or 0
        expense = (await sync_to_async(qs.filter(type=Transaction.EXPENSE).aggregate)(total=Sum("amount")))["total"] or 0
        balance = income - expense
        await message.answer(f"Неделя: доход {income}, расход {expense}, баланс {balance} (user.id: {user.id})")

    @dp.message(F.text.lower() == "сегодня")
    async def kb_today(message: Message):
        user = await require_linked_user(message)
        if not user:
            return
        today = date.today()
        qs = Transaction.objects.filter(user=user, date=today)
        income = (await sync_to_async(qs.filter(type=Transaction.INCOME).aggregate)(total=Sum("amount")))["total"] or 0
        expense = (await sync_to_async(qs.filter(type=Transaction.EXPENSE).aggregate)(total=Sum("amount")))["total"] or 0
        balance = income - expense
        await message.answer(f"Сегодня: доход {income}, расход {expense}, баланс {balance} (user.id: {user.id})")

    @dp.message(F.text.lower() == "неделя")
    async def kb_week(message: Message):
        user = await require_linked_user(message)
        if not user:
            return
        today = date.today()
        start = today - timedelta(days=today.weekday())
        qs = Transaction.objects.filter(user=user, date__gte=start, date__lte=today)
        income = (await sync_to_async(qs.filter(type=Transaction.INCOME).aggregate)(total=Sum("amount")))["total"] or 0
        expense = (await sync_to_async(qs.filter(type=Transaction.EXPENSE).aggregate)(total=Sum("amount")))["total"] or 0
        balance = income - expense
        await message.answer(f"Неделя: доход {income}, расход {expense}, баланс {balance} (user.id: {user.id})")

    @dp.message(F.text.lower() == "месяц")
    async def kb_month(message: Message):
        user = await require_linked_user(message)
        if not user:
            return
        today = date.today()
        start = today.replace(day=1)
        qs = Transaction.objects.filter(user=user, date__gte=start, date__lte=today)
        income = (await sync_to_async(qs.filter(type=Transaction.INCOME).aggregate)(total=Sum("amount")))["total"] or 0
        expense = (await sync_to_async(qs.filter(type=Transaction.EXPENSE).aggregate)(total=Sum("amount")))["total"] or 0
        balance = income - expense
        await message.answer(f"Месяц: доход {income}, расход {expense}, баланс {balance} (user.id: {user.id})")

    @dp.message(F.text.contains("Добавить трату"))
    async def kb_add_expense(message: Message):
        user = await require_linked_user(message)
        if not user:
            return
        cats = await sync_to_async(list)(Category.objects.filter(kind__in=["expense", "both"]))
        if not cats:
            await message.answer("Нет доступных категорий расхода. Добавьте их в разделе 'Категории' на сайте.")
            return
        buttons = [[InlineKeyboardButton(text=cat.name, callback_data=f"cat:{cat.id}:expense")] for cat in cats]
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await message.answer("Выберите категорию расхода:", reply_markup=kb)

    @dp.message(F.text.contains("Добавить доход"))
    async def kb_add_income(message: Message):
        user = await require_linked_user(message)
        if not user:
            return
        cats = await sync_to_async(list)(Category.objects.filter(kind__in=["income", "both"]))
        if not cats:
            # создадим базовые категории доходов
            base_names = ["Зарплата", "Премия", "Прочие доходы"]
            created = []
            for n in base_names:
                obj, _ = await sync_to_async(Category.objects.get_or_create)(name=n, defaults={"kind": "income"})
                # если существовал как expense/both — принудительно выставим income
                if obj.kind != "income":
                    obj.kind = "income"
                    await sync_to_async(obj.save)()
                created.append(obj)
            cats = created
        buttons = [[InlineKeyboardButton(text=cat.name, callback_data=f"cat:{cat.id}:income")] for cat in cats]
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await message.answer("Выберите категорию дохода:", reply_markup=kb)

    # Универсальный обработчик inline-кнопок
    @dp.callback_query()
    async def handle_callbacks(callback: CallbackQuery, bot: Bot):
        data = callback.data or ""
        try:
            # Выбор категории
            if data.startswith("cat:"):
                segs = data.split(":")
                category_id = int(segs[1])
                mode = segs[2] if len(segs) > 2 else "expense"
                try:
                    cat = await sync_to_async(Category.objects.get)(id=category_id)
                except Category.DoesNotExist:
                    await callback.answer("Категория не найдена")
                    return
                user = await require_linked_user(callback)
                if not user:
                    await callback.answer()
                    return
                amounts = ["100", "200", "300", "500", "1000", "custom"]
                buttons = []
                row = []
                for amt in amounts:
                    row.append(InlineKeyboardButton(text=amt if amt != "custom" else "✏️ Своя сумма", callback_data=f"amt:{category_id}:{mode}:{amt}"))
                    if len(row) == 3:
                        buttons.append(row)
                        row = []
                if row:
                    buttons.append(row)
                kb = InlineKeyboardMarkup(inline_keyboard=buttons)
                # Пытаемся обновить сообщение; если нельзя — отправляем новое
                try:
                    await callback.message.edit_text(f"Категория: {cat.name}\nВыберите сумму:", reply_markup=kb)
                except Exception:
                    await bot.send_message(callback.message.chat.id, f"Категория: {cat.name}\nВыберите сумму:", reply_markup=kb)
                await callback.answer()
                return
            # Выбор суммы
            if data.startswith("amt:"):
                parts = data.split(":")
                category_id = int(parts[1])
                mode = parts[2] if len(parts) > 3 else "expense"
                amount_str = parts[3] if len(parts) > 3 else parts[2]
                if amount_str == "custom":
                    _waiting_amount[callback.message.chat.id] = (category_id, mode)
                    try:
                        cat = await sync_to_async(Category.objects.get)(id=category_id)
                        try:
                            await callback.message.edit_text(f"Категория: {cat.name}\nВведите сумму (пример: 150.50):")
                        except Exception:
                            await bot.send_message(callback.message.chat.id, f"Категория: {cat.name}\nВведите сумму (пример: 150.50):")
                    except Category.DoesNotExist:
                        await callback.answer("Ошибка")
                        return
                    await callback.answer()
                    return
                amount = float(amount_str)
                cat = await sync_to_async(Category.objects.get)(id=category_id)
                user = await require_linked_user(callback)
                if not user:
                    await callback.answer()
                    return
                ttype = Transaction.EXPENSE if mode == "expense" else Transaction.INCOME
                await sync_to_async(Transaction.objects.create)(user=user, amount=amount, date=date.today(), type=ttype, category=cat, description="")
                try:
                    if mode == "income":
                        await callback.message.edit_text(f"✅ Добавлен доход: +{amount} в '{cat.name}'")
                    else:
                        await callback.message.edit_text(f"✅ Добавлено: -{amount} в '{cat.name}'")
                except Exception:
                    if mode == "income":
                        await bot.send_message(callback.message.chat.id, f"✅ Добавлен доход: +{amount} в '{cat.name}'")
                    else:
                        await bot.send_message(callback.message.chat.id, f"✅ Добавлено: -{amount} в '{cat.name}'")
                await notify_limit_if_needed(user, cat, bot, callback.message.chat.id)
                await callback.answer()
                return
        except Exception:
            logging.exception("Callback processing error")
            try:
                await callback.answer("Ошибка обработки")
            except Exception:
                pass

    async def notify_limit_if_needed(user, category: Category, bot: Bot, chat_id: int):
        from datetime import date
        from django.db.models import Sum
        end = date.today()
        start = end.replace(day=1)
        total = (await sync_to_async(Transaction.objects.filter(user=user, category=category, type=Transaction.EXPENSE, date__gte=start, date__lte=end).aggregate)(total=Sum("amount")))["total"] or 0
        limit = category.limit_monthly
        if limit and float(total) >= float(limit):
            await bot.send_message(chat_id, f"Внимание: превышен лимит по категории '{category.name}'. Траты: {total} из {limit}")

    @dp.message(CommandFilter("income"))
    async def cmd_income(message: Message, bot: Bot):
        user = await require_linked_user(message)
        if not user:
            return
        parts = message.text.split(maxsplit=3)
        if len(parts) < 3:
            await message.answer("Использование: /income <сумма> <категория> [описание]")
            # показать список подходящих категорий (доход)
            cats = await sync_to_async(list)(Category.objects.filter(kind__in=["income", "both"]))
            if cats:
                catnames = ', '.join([c.name for c in cats])
                await message.answer(f"Доступные категории: {catnames}")
            return
        try:
            amount = float(parts[1].replace(',', '.'))
        except ValueError:
            await message.answer("Некорректная сумма")
            return
        cat_name = parts[2]
        desc = parts[3] if len(parts) > 3 else ""
        try:
            cat = await sync_to_async(Category.objects.get)(name__iexact=cat_name, kind__in=["income","both"])
        except Category.DoesNotExist:
            await message.answer("Категория не найдена среди доходов")
            return
        await sync_to_async(Transaction.objects.create)(user=user, amount=amount, date=date.today(), type=Transaction.INCOME, category=cat, description=desc)
        await message.answer(f"Добавлено: +{amount} в '{cat.name}' (доход)")

    # Обработчик ввода произвольной суммы после выбора "custom"
    @dp.message(F.text & ~F.text.startswith("/"))
    async def handle_text_input(message: Message, bot: Bot):
        chat_id = message.chat.id
        # Пошаговая регистрация
        if chat_id in _register_state:
            state = _register_state[chat_id]
            from django.contrib.auth import get_user_model
            User = get_user_model()
            if state["step"] == "email":
                email = (message.text or "").strip().lower()
                if not email or "@" not in email:
                    await message.answer("Введите корректный email")
                    return
                exists = await sync_to_async(User.objects.filter(email__iexact=email).exists)()
                if exists:
                    # Если юзер уже есть — предложить привязку
                    _register_state.pop(chat_id, None)
                    await message.answer("Такой email уже зарегистрирован. Выполните привязку: /link <email>")
                    return
                state["email"] = email
                state["step"] = "password"
                await message.answer("Придумайте пароль и отправьте его сообщением")
                return
            if state["step"] == "password":
                password = (message.text or "").strip()
                if len(password) < 4:
                    await message.answer("Пароль слишком короткий. Минимум 4 символа")
                    return
                email = state.get("email")
                # Создаём пользователя и привязываем к Telegram
                user = User(username=email, email=email)
                await sync_to_async(user.set_password)(password)
                await sync_to_async(user.save)()
                profile, _ = await sync_to_async(TelegramProfile.objects.get_or_create)(user=user)
                profile.telegram_id = message.from_user.id
                await sync_to_async(profile.save)()
                _register_state.pop(chat_id, None)
                await message.answer("Регистрация выполнена! Аккаунт привязан к вашему Telegram.")
                # Показать меню
                return await cmd_start(message, bot)

        if chat_id not in _waiting_amount:
            return  # не ожидаем ввод
        category_id, mode = _waiting_amount.pop(chat_id)
        try:
            amount = float(message.text.replace(',', '.'))
        except ValueError:
            await message.answer("Некорректная сумма. Введите число (например: 150.50)")
            _waiting_amount[chat_id] = (category_id, mode)  # вернуть обратно
            return
        try:
            cat = await sync_to_async(Category.objects.get)(id=category_id)
            user = await require_linked_user(message)
            if not user:
                return
            ttype = Transaction.EXPENSE if mode == "expense" else Transaction.INCOME
            await sync_to_async(Transaction.objects.create)(user=user, amount=amount, date=date.today(), type=ttype, category=cat, description="")
            if mode == "income":
                await message.answer(f"✅ Добавлен доход: +{amount} в '{cat.name}'")
            else:
                await message.answer(f"✅ Добавлено: -{amount} в '{cat.name}'")
            await notify_limit_if_needed(user, cat, bot, message.chat.id)
        except Category.DoesNotExist:
            await message.answer("Ошибка: категория не найдена")

        # не обрабатываем здесь переход на сайт — для этого есть отдельный handler

    @dp.message(CommandFilter("category"))
    async def cmd_category(message: Message):
        user = await require_linked_user(message)
        if not user:
            return
        parts = message.text.split(maxsplit=1)
        if len(parts) < 2:
            await message.answer("Укажите категорию: /category Еда")
            return
        cat_name = parts[1].strip()
        try:
            cat = await sync_to_async(Category.objects.get)(name__iexact=cat_name)
        except Category.DoesNotExist:
            await message.answer("Категория не найдена")
            return
        today = date.today()
        start = today.replace(day=1)
        qs = Transaction.objects.filter(user=user, category=cat, date__gte=start, date__lte=today)
        total = (await sync_to_async(qs.filter(type=Transaction.EXPENSE).aggregate)(total=Sum("amount")))["total"] or 0
        await message.answer(f"Траты по категории '{cat.name}' за месяц: {total}")

    @dp.message(CommandFilter("settings"))
    async def settings_command(message: Message, bot: Bot):
        user = await require_linked_user(message)
        if not user:
            return
        # Получаем/создаём настройки
        settings, _ = await sync_to_async(NotificationSettings.objects.get_or_create)(user=user)
        def val(flag):
            return "✅" if flag else "❌"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(f"Ежедневные отчёты {val(settings.daily_digest)}", callback_data="set_notify_daily")],
            [InlineKeyboardButton(f"Еженедельные отчёты {val(settings.weekly_digest)}", callback_data="set_notify_weekly")],
            [InlineKeyboardButton(f"Лимиты {val(settings.limit_alerts)}", callback_data="set_notify_limit")]
        ])
        await bot.send_message(message.chat.id, "Настройка уведомлений:", reply_markup=kb)

    @dp.callback_query(F.data.in_(["set_notify_daily", "set_notify_weekly", "set_notify_limit"]))
    async def toggle_notify(callback: CallbackQuery, bot: Bot):
        user = await require_linked_user(callback)
        if not user:
            await callback.answer()
            return
        settings, _ = await sync_to_async(NotificationSettings.objects.get_or_create)(user=user)
        field = None
        if callback.data == "set_notify_daily":
            field = 'daily_digest'
        elif callback.data == "set_notify_weekly":
            field = 'weekly_digest'
        elif callback.data == "set_notify_limit":
            field = 'limit_alerts'
        if field:
            current = getattr(settings, field)
            setattr(settings, field, not current)
            await sync_to_async(settings.save)()
            await callback.answer("Настройка обновлена")
            # Перерисовать меню
            def val(flag): return "✅" if flag else "❌"
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(f"Ежедневные отчёты {val(settings.daily_digest)}", callback_data="set_notify_daily")],
                [InlineKeyboardButton(f"Еженедельные отчёты {val(settings.weekly_digest)}", callback_data="set_notify_weekly")],
                [InlineKeyboardButton(f"Лимиты {val(settings.limit_alerts)}", callback_data="set_notify_limit")]
            ])
            await callback.message.edit_text("Настройка уведомлений:", reply_markup=kb)

    @dp.message(CommandFilter("whoami"))
    async def whoami_command(message: Message, bot: Bot):
        telegram_id = message.from_user.id
        text = f"Ваш Telegram ID: {telegram_id}"
        from django.contrib.auth import get_user_model
        User = get_user_model()
        try:
            profile = await sync_to_async(lambda: TelegramProfile.objects.select_related("user").get(telegram_id=telegram_id))()
            user = profile.user
            text += f"\nВаш Fincontrol user_id: {user.id}\nEmail: {user.email}"
        except TelegramProfile.DoesNotExist:
            text += "\nВы пока не привязаны к ни одному пользователю. Используйте /link <email>"
        await bot.send_message(message.chat.id, text)

    @dp.message((F.text == "🌐 Перейти на сайт") | (F.text == "Перейти на сайт") | F.text.contains("Перейти на сайт") | F.text.regexp("(?i)перейти.*сайт"))
    async def go_to_site(message: Message, bot: Bot):
        print(f"DEBUG: go_to_site triggered for text: '{message.text}'")
        site_url = 'http://127.0.0.1:8000/'
        await message.answer(
            f'Перейдите на сайт: {site_url}',
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text='🌐 Перейти на сайт', url=site_url)]]
            )
        )

    # Fallback: если по каким‑то причинам фильтр выше не сработал, подхватим любую фразу с "перейти" и "сайт"
    @dp.message()
    async def go_to_site_fallback(message: Message, bot: Bot):
        txt = (message.text or '').lower()
        if 'перейти' in txt and 'сайт' in txt:
            return await go_to_site(message, bot)

    # удалён отдельный обработчик on_category_selected — его заменил универсальный handle_callbacks

    return dp


class Command(BaseCommand):
    help = "Запуск Telegram-бота (aiogram)"

    def handle(self, *args, **options):
        token = get_token()
        bot = Bot(token)

        async def main():
            dp = await build_dispatcher()
            await dp.start_polling(bot)

        try:
            asyncio.run(main())
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING("Бот остановлен"))

