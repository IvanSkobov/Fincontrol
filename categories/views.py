from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django import forms
from finance.models import Category


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ['name', 'kind', 'parent', 'budget_monthly', 'limit_monthly']
        labels = {
            'name': 'Название',
            'kind': 'Тип (доход/расход)',
            'parent': 'Родительская категория',
            'budget_monthly': 'Бюджет на месяц',
            'limit_monthly': 'Лимит на месяц',
        }


@login_required
def categories_list(request):
    categories = Category.objects.all()
    return render(request, "categories/list.html", {"categories": categories})


@login_required
def categories_add(request):
    if request.method == "POST":
        form = CategoryForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect("categories:list")
    else:
        form = CategoryForm()
    return render(request, "categories/form.html", {"form": form, "title": "Добавить категорию"})


@login_required
def categories_edit(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if request.method == "POST":
        form = CategoryForm(request.POST, instance=category)
        if form.is_valid():
            form.save()
            return redirect("categories:list")
    else:
        form = CategoryForm(instance=category)
    return render(request, "categories/form.html", {"form": form, "title": "Редактировать категорию"})


@login_required
def categories_delete(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if request.method == "POST":
        category.delete()
        return redirect("categories:list")
    return render(request, "categories/confirm_delete.html", {"category": category})
