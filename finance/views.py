from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from .forms import TransactionForm
from .models import Category, Transaction, SavedReport

import pandas as pd
import plotly.express as px
from plotly.offline import plot
from datetime import date, timedelta
from django.db.models import Sum
from django.http import HttpResponse
from finance.models import NotificationSettings
from django.contrib import messages


def get_ai_advice(user, start, end):
    '''AI (ML-like) советы: анализ трат, поиск категорий с аномалиями, тренды'''
    tips = []
    # Исторические расходы по категориям за 2 предыдущих аналогичных периода (если есть)
    qs = Transaction.objects.filter(user=user, type=Transaction.EXPENSE)
    df = pd.DataFrame(list(qs.values("date", "amount", "category__name")))
    if df.empty:
        return ["Недостаточно данных для анализа. Добавьте операции для советов!"]
    df["date"] = pd.to_datetime(df["date"])
    df = df[df["date"] <= pd.to_datetime(end)]
    if df.empty:
        return ["Недостаточно трат для анализа." ]
    # Определяем текущий (выбранный) и предыдущий период такой же длины
    period_days = (end - start).days+1
    prev_start = start - timedelta(days=period_days)
    prev_end = start - timedelta(days=1)
    df["period"] = ((df["date"] >= pd.to_datetime(start)) & (df["date"] <= pd.to_datetime(end))).astype(int)
    curr = df[df["period"] == 1]
    prev = df[(df["date"] >= pd.to_datetime(prev_start)) & (df["date"] <= pd.to_datetime(prev_end))]
    gcurr = pd.Series(dtype=float)
    gprev = pd.Series(dtype=float)
    if not curr.empty and not prev.empty:
        gcurr = curr.groupby("category__name")["amount"].sum()
        gprev = prev.groupby("category__name")["amount"].sum()
        for cat in gcurr.index:
            cval, pval = gcurr[cat], gprev.get(cat, 0)
            if pval > 0 and cval > 1.2 * pval and cval > 500:
                tips.append(f"Расходы по категории '{cat}' выросли на {cval-pval:.0f} ₽ (на {int((cval/pval-1)*100)}%) по сравнению с прошлым периодом.")
    # Совет 2: Есть новые категории расходов
    new_cats = set(curr["category__name"]).difference(set(prev["category__name"]))
    if new_cats:
        for cat in new_cats:
            tips.append(f"У вас появились новые расходы в категории '{cat}'. Проверьте, не появились ли неожиданные траты.")
    # Совет 3: Траты выше типичных за последние 3 периода
    last_months = df[df["date"] >= pd.to_datetime(end) - pd.Timedelta(days=92)]
    mean_by_cat = last_months.groupby("category__name")["amount"].mean()
    for cat in gcurr.index:
        avg = mean_by_cat.get(cat, 0)
        val = gcurr[cat]
        if avg > 0 and val > 1.5 * avg:
            tips.append(f"За выбранный период расходы по '{cat}' заметно превышают вашу среднюю ({avg:.0f} ₽).")
    if not tips:
        tips.append("📊 Расходы в пределах нормы, но продолжайте контролировать бюджет!")
    return tips


@login_required
def add_transaction(request):
    if request.method == "POST":
        form = TransactionForm(request.POST, user=request.user)
        if form.is_valid():
            transaction = form.save(commit=False)
            transaction.user = request.user
            transaction.save()
            return redirect("transactions:add")
    else:
        # Поддержка предварительной фильтрации категорий по типу из query (?type=income|expense)
        # И сохранение значений amount и date при перезагрузке страницы
        initial = {}
        initial_type = request.GET.get("type")
        if initial_type in {Transaction.INCOME, Transaction.EXPENSE}:
            initial["type"] = initial_type
        initial_amount = request.GET.get("amount")
        if initial_amount:
            initial["amount"] = initial_amount
        initial_date = request.GET.get("date")
        if initial_date:
            initial["date"] = initial_date
        form = TransactionForm(initial=initial if initial else None, user=request.user)
    return render(request, "finance/transaction_form.html", {"form": form, "title": _("Добавить операцию")})


@login_required
def list_transactions(request):
    qs = Transaction.objects.filter(user=request.user).select_related("category")

    date_from = request.GET.get("date_from")
    date_to = request.GET.get("date_to")
    category_id = request.GET.get("category")
    txn_type = request.GET.get("type")

    if date_from:
        qs = qs.filter(date__gte=date_from)
    if date_to:
        qs = qs.filter(date__lte=date_to)
    if category_id:
        qs = qs.filter(category_id=category_id)
    if txn_type in {Transaction.INCOME, Transaction.EXPENSE}:
        qs = qs.filter(type=txn_type)

    categories = Category.objects.all()
    context = {
        "transactions": qs.order_by("-date", "-id"),
        "categories": categories,
        "selected": {
            "date_from": date_from or "",
            "date_to": date_to or "",
            "category": int(category_id) if category_id else "",
            "type": txn_type or "",
        },
        "title": _("Операции"),
    }
    return render(request, "finance/transaction_list.html", context)


@login_required
def analytics_dashboard(request):
    period = request.GET.get("period", "month")  # day|week|month|year
    end = date.today()
    if period == "day":
        start = end
        group = "date"
    elif period == "week":
        start = end - timedelta(days=6)
        group = "date"
    elif period == "year":
        start = end.replace(month=1, day=1)
        group = "month"
    else:  # month
        start = end.replace(day=1)
        group = "date"

    qs = Transaction.objects.filter(user=request.user, date__gte=start, date__lte=end).select_related("category")
    df = pd.DataFrame(list(qs.values("date", "type", "amount", "category__name")))
    income_total = 0
    expense_total = 0
    balance = 0
    line_div = ""
    pie_div = ""

    if not df.empty:
        df["amount"] = df["amount"].astype(float)
        income_total = float(df[df["type"] == Transaction.INCOME]["amount"].sum())
        expense_total = float(df[df["type"] == Transaction.EXPENSE]["amount"].sum())
        balance = income_total - expense_total

        # Линейный график доходов/расходов по времени
        df_line = df.copy()
        if group == "month":
            df_line["date"] = pd.to_datetime(df_line["date"]).dt.to_period("M").dt.to_timestamp()
        fig_line = px.line(
            df_line,
            x="date",
            y="amount",
            color="type",
            title="Доходы и расходы во времени",
        )
        line_div = plot(fig_line, output_type="div", include_plotlyjs=False)

        # Круговая диаграмма расходов по категориям
        df_exp = df[df["type"] == Transaction.EXPENSE]
        if not df_exp.empty:
            df_exp = df_exp.groupby("category__name", as_index=False)["amount"].sum()
            fig_pie = px.pie(df_exp, names="category__name", values="amount", title="Распределение расходов по категориям")
            pie_div = plot(fig_pie, output_type="div", include_plotlyjs=False)

    # Простые предупреждения по лимитам за месяц
    month_start = end.replace(day=1)
    spend_month = (
        Transaction.objects.filter(user=request.user, type=Transaction.EXPENSE, date__gte=month_start, date__lte=end)
        .values("category__id", "category__name", "category__limit_monthly")
        .annotate(total=Sum("amount"))
    )
    limit_alerts = []
    for row in spend_month:
        limit = row["category__limit_monthly"]
        total = float(row["total"]) if row["total"] is not None else 0.0
        if limit is not None and total >= float(limit):
            limit_alerts.append({"category": row["category__name"], "total": total, "limit": float(limit)})

    # Простейшая аномалия: если траты по категории за текущий период > 1.5 * средних трат за прошлый период той же длины
    prev_start = start - (end - start)
    prev_end = start - timedelta(days=1)
    anomalies = []
    curr = (
        Transaction.objects.filter(user=request.user, type=Transaction.EXPENSE, date__gte=start, date__lte=end)
        .values("category__name").annotate(total=Sum("amount"))
    )
    prev = (
        Transaction.objects.filter(user=request.user, type=Transaction.EXPENSE, date__gte=prev_start, date__lte=prev_end)
        .values("category__name").annotate(total=Sum("amount"))
    )
    prev_map = {r["category__name"]: float(r["total"]) for r in prev}
    for r in curr:
        name = r["category__name"]
        total_curr = float(r["total"]) if r["total"] is not None else 0.0
        total_prev = prev_map.get(name, 0.0)
        if total_prev > 0 and total_curr > 1.5 * total_prev:
            anomalies.append({"category": name, "current": total_curr, "previous": total_prev})

    # Бюджет vs факт за месяц по категориям
    spend_vs_budget_qs = (
        Transaction.objects.filter(user=request.user, type=Transaction.EXPENSE, date__gte=month_start, date__lte=end)
        .values("category__name", "category__budget_monthly")
        .annotate(total=Sum("amount"))
        .order_by("category__name")
    )
    spend_vs_budget = []
    for row in spend_vs_budget_qs:
        name = row["category__name"]
        budget = float(row["category__budget_monthly"]) if row["category__budget_monthly"] is not None else None
        total = float(row["total"]) if row["total"] is not None else 0.0
        percent = int(min(100, (total / budget * 100))) if budget and budget > 0 else None
        spend_vs_budget.append({"name": name, "budget": budget, "total": total, "percent": percent})

    # Советы (rule-based): если факт > 80% бюджета к середине месяца; если нет бюджета — предложить задать
    tips = []
    day_of_month = end.day
    days_in_month = (end.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    days_in_month = days_in_month.day
    for row in spend_vs_budget:
        budget = row["budget"]
        total = row["total"]
        if budget:
            threshold = 0.8 * budget * (day_of_month / days_in_month)
            if total > threshold:
                tips.append(f"Категория {row['name']}: траты опережают план. Сократите или пересмотрите бюджет.")
        else:
            if total > 0:
                tips.append(f"Категория {row['name']}: задайте месячный бюджет для контроля.")

    ai_advices = get_ai_advice(request.user, start, end)
    # Глобальный месячный бюджет пользователя
    global_budget = None
    global_spent = float(Transaction.objects.filter(user=request.user, type=Transaction.EXPENSE, date__gte=month_start, date__lte=end).aggregate(total=Sum('amount'))['total'] or 0)
    try:
        ns = request.user.notifications_settings
        if ns.monthly_budget is not None:
            global_budget = float(ns.monthly_budget)
    except NotificationSettings.DoesNotExist:
        ns = None
    global_diff = (global_budget - global_spent) if global_budget is not None else None
    global_diff_abs = abs(global_diff) if global_diff is not None else None
    global_percent_used = None
    if global_budget and global_budget > 0:
        global_percent_used = min(100, int((global_spent / global_budget) * 100))
    context = {
        "title": _("Аналитика"),
        "period": period,
        "income_total": income_total,
        "expense_total": expense_total,
        "balance": balance,
        "line_div": line_div,
        "pie_div": pie_div,
        "limit_alerts": limit_alerts,
        "anomalies": anomalies,
        "spend_vs_budget": spend_vs_budget,
        "tips": tips,
        "start": start,
        "end": end,
        "ai_advices": ai_advices,
        "global_budget": global_budget,
        "global_spent": global_spent,
        "global_diff": global_diff,
        "global_diff_abs": global_diff_abs,
        "global_percent_used": global_percent_used,
    }
    return render(request, "finance/analytics.html", context)


@login_required
def analytics_export_excel(request):
    # Экспорт текущего периода в Excel
    period = request.GET.get("period", "month")
    end = date.today()
    if period == "day":
        start = end
    elif period == "week":
        start = end - timedelta(days=6)
    elif period == "year":
        start = end.replace(month=1, day=1)
    else:
        start = end.replace(day=1)

    qs = Transaction.objects.filter(user=request.user, date__gte=start, date__lte=end).select_related("category")
    df = pd.DataFrame(list(qs.values("date", "type", "amount", "category__name", "description")))
    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="analytics_{period}.xlsx"'
    if df.empty:
        df = pd.DataFrame(columns=["date", "type", "amount", "category__name", "description"])  # пустой шаблон
    with pd.ExcelWriter(response, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Data')
    return response


@login_required
def analytics_export_pdf(request):
    # Простой PDF со сводными числами
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    period = request.GET.get("period", "month")
    end = date.today()
    if period == "day":
        start = end
    elif period == "week":
        start = end - timedelta(days=6)
    elif period == "year":
        start = end.replace(month=1, day=1)
    else:
        start = end.replace(day=1)

    qs = Transaction.objects.filter(user=request.user, date__gte=start, date__lte=end)
    income = qs.filter(type=Transaction.INCOME).aggregate(total=Sum("amount"))["total"] or 0
    expense = qs.filter(type=Transaction.EXPENSE).aggregate(total=Sum("amount"))["total"] or 0
    balance = income - expense

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="analytics_{period}.pdf"'
    p = canvas.Canvas(response, pagesize=A4)
    width, height = A4
    y = height - 72
    p.setFont("Helvetica-Bold", 14)
    p.drawString(72, y, "Финансовая сводка")
    p.setFont("Helvetica", 11)
    y -= 24
    p.drawString(72, y, f"Период: {start} — {end}")
    y -= 18
    p.drawString(72, y, f"Доход: {income}")
    y -= 18
    p.drawString(72, y, f"Расход: {expense}")
    y -= 18
    p.drawString(72, y, f"Баланс: {balance}")
    p.showPage()
    p.save()
    return response


@login_required
def save_report(request):
    if request.method == 'POST':
        name = request.POST.get('name') or 'Отчёт'
        period = request.POST.get('period') or 'month'
        category_id = request.POST.get('category') or None
        txn_type = request.POST.get('type') or None
        if category_id == '':
            category_id = None
        if txn_type == '':
            txn_type = None
        SavedReport.objects.create(
            user=request.user,
            name=name,
            period=period,
            category_id=int(category_id) if category_id else None,
            txn_type=txn_type,
        )
    return redirect('transactions:saved_reports')


@login_required
def saved_reports(request):
    reports = SavedReport.objects.filter(user=request.user)
    return render(request, 'finance/saved_reports.html', {"reports": reports, "title": _("Сохранённые отчёты")})


@login_required
def open_saved_report(request, report_id: int):
    report = SavedReport.objects.get(id=report_id, user=request.user)
    params = {"period": report.period}
    if report.category_id:
        params["category"] = report.category_id
    if report.txn_type:
        params["type"] = report.txn_type
    from django.urls import reverse
    from django.http import HttpResponseRedirect
    url = reverse('transactions:analytics') + "?" + "&".join([f"{k}={v}" for k, v in params.items()])
    return HttpResponseRedirect(url)


from django import forms

class NotificationSettingsForm(forms.ModelForm):
    class Meta:
        model = NotificationSettings
        fields = ['daily_digest', 'weekly_digest', 'limit_alerts', 'monthly_budget']
        labels = {
            'daily_digest': 'Получать ежедневные отчёты',
            'weekly_digest': 'Получать еженедельные отчёты',
            'limit_alerts': 'Получать уведомления о лимитах',
            'monthly_budget': 'План расходов на месяц',
        }

@login_required
def profile_settings(request):
    settings, _ = NotificationSettings.objects.get_or_create(user=request.user)
    if request.method == 'POST':
        form = NotificationSettingsForm(request.POST, instance=settings)
        if form.is_valid():
            form.save()
            messages.success(request, 'Настройки уведомлений сохранены.')
            return redirect('profile_settings')
    else:
        form = NotificationSettingsForm(instance=settings)
    return render(request, 'finance/profile_settings.html', {'form': form, 'title': 'Настройки уведомлений'})
