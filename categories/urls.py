from django.urls import path
from . import views

app_name = 'categories'

urlpatterns = [
    path('', views.categories_list, name='list'),
    path('add/', views.categories_add, name='add'),
    path('<int:pk>/edit/', views.categories_edit, name='edit'),
    path('<int:pk>/delete/', views.categories_delete, name='delete'),
]
