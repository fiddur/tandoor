import os

from django.db import migrations, models
import django.db.models.deletion
from django_scopes import scopes_disabled


def from_env(apps, schema_editor):
    """
    the public site used to be configured with the env vars PUBLIC_SPACE, PUBLIC_KEYWORD and CATEGORY_KEYWORD,
    copy them to the space settings once so existing deployments keep working
    """
    Space = apps.get_model('cookbook', 'Space')
    Keyword = apps.get_model('cookbook', 'Keyword')
    public_space = int(os.getenv('PUBLIC_SPACE', 0) or 0)
    public_keyword = os.getenv('PUBLIC_KEYWORD', 'Public')
    category_keyword = os.getenv('CATEGORY_KEYWORD', 'Categories')

    with scopes_disabled():
        for space in Space.objects.all():
            changed = False
            if category_keyword:
                space.category_keyword = Keyword.objects.filter(space=space, depth=1, name__iexact=category_keyword).order_by('pk').first()
                changed = space.category_keyword is not None
            if public_space and space.pk == public_space:
                space.public_enabled = True
                if public_keyword:
                    space.public_keyword = Keyword.objects.filter(space=space, name__iexact=public_keyword).order_by('depth', 'pk').first()
                changed = True
            if changed:
                space.save()


class Migration(migrations.Migration):

    dependencies = [
        ('cookbook', '0244_userpreference_theme_system'),
    ]

    operations = [
        migrations.AddField(
            model_name='space',
            name='public_enabled',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='space',
            name='public_keyword',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='space_public_keyword', to='cookbook.keyword'),
        ),
        migrations.AddField(
            model_name='space',
            name='category_keyword',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='space_category_keyword', to='cookbook.keyword'),
        ),
        migrations.AddField(
            model_name='space',
            name='public_color_scheme',
            field=models.CharField(choices=[('AUTO', 'Auto'), ('LIGHT', 'Light'), ('DARK', 'Dark')], default='AUTO', max_length=8),
        ),
        migrations.RunPython(from_env, migrations.RunPython.noop),
    ]
