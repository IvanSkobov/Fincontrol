from django.db import migrations


def seed_income_categories(apps, schema_editor):
    Category = apps.get_model('finance', 'Category')
    names = ["Зарплата", "Премия", "Прочие доходы"]
    for n in names:
        Category.objects.get_or_create(name=n, defaults={"kind": "income"})


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed_income_categories, migrations.RunPython.noop),
    ]


