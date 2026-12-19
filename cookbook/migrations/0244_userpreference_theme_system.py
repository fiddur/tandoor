from django.db import migrations, models
from django_scopes import scopes_disabled


def light_default_to_system(apps, schema_editor):
    # TANDOOR (light) was the old default, so most users never picked it: let them follow the OS/browser setting
    with scopes_disabled():
        UserPreference = apps.get_model('cookbook', 'UserPreference')
        UserPreference.objects.filter(theme='TANDOOR').update(theme='SYSTEM')


class Migration(migrations.Migration):

    dependencies = [
        ("cookbook", "0243_auto_20261018_1149"),
    ]

    operations = [
        migrations.AlterField(
            model_name="userpreference",
            name="theme",
            field=models.CharField(
                choices=[
                    ("SYSTEM", "System"),
                    ("TANDOOR", "Tandoor"),
                    ("BOOTSTRAP", "Bootstrap"),
                    ("DARKLY", "Darkly"),
                    ("FLATLY", "Flatly"),
                    ("SUPERHERO", "Superhero"),
                    ("TANDOOR_DARK", "Tandoor Dark (INCOMPLETE)"),
                ],
                default="SYSTEM",
                max_length=128,
            ),
        ),
        migrations.RunPython(light_default_to_system, migrations.RunPython.noop),
    ]
