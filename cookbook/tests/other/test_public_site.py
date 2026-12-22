import pytest
from django.contrib import auth
from django.urls import reverse
from django_scopes import scopes_disabled

from cookbook.models import Keyword, Recipe, UserFile
from cookbook.views.public import category_url, recipe_url


@pytest.fixture
def public_space(space_1):
    space_1.name = 'Our Kitchen'
    space_1.public_enabled = True
    space_1.save()
    return space_1


@pytest.fixture
def categorized(public_space, recipe_1_s1, recipe_2_s1):
    with scopes_disabled():
        root = Keyword.add_root(name='Categories', space=public_space)
        dessert = root.add_child(name='Dessert', space=public_space)
        cake = dessert.add_child(name='Cake', space=public_space)
        public = Keyword.add_root(name='Public', space=public_space)
        Keyword.add_root(name='Not public', space=public_space)
        public_space.public_keyword = public
        public_space.category_keyword = root
        public_space.save()
        recipe_1_s1.keywords.add(public)
        recipe_2_s1.keywords.add(public)
        recipe_1_s1.name = 'Chocolate cake'
        recipe_1_s1.save()
        recipe_1_s1.keywords.add(cake)
        recipe_2_s1.name = 'Secret sauce'
        recipe_2_s1.private = True
        recipe_2_s1.save()
        recipe_2_s1.keywords.add(dessert)
    return {'dessert': dessert, 'public': recipe_1_s1, 'private': recipe_2_s1}


def test_disabled_without_setting(a_u, space_1):
    assert a_u.get(reverse('index')).status_code == 302
    assert a_u.get(reverse('public_index')).status_code == 302


def test_front_page_shows_categories(a_u, categorized):
    r = a_u.get(reverse('index'))
    assert r.status_code == 200
    html = r.content.decode()
    assert 'Our Kitchen' in html
    assert 'Dessert' in html
    assert 'Chocolate cake' in html
    assert 'Secret sauce' not in html
    assert 'Tandoor Recipes' in html  # "built on" credit


def test_category_and_search(a_u, categorized):
    r = a_u.get(reverse('public_category', args=[categorized['dessert'].id]) + '?sort=rating', follow=True)
    assert r.status_code == 200
    assert 'Chocolate cake' in r.content.decode()
    assert 'Secret sauce' not in r.content.decode()

    r = a_u.get(reverse('public_recipes') + '?q=sauce')
    assert r.status_code == 200
    assert 'Secret sauce' not in r.content.decode()


def test_recipe_detail(a_u, categorized):
    r = a_u.get(reverse('public_recipe', args=[categorized['public'].id]), follow=True)
    assert r.status_code == 200
    assert 'Chocolate cake' in r.content.decode()
    assert a_u.get(reverse('public_recipe', args=[categorized['private'].id]), follow=True).status_code == 404


def test_other_space_not_visible(a_u, public_space, recipe_1_s2):
    assert a_u.get(reverse('public_recipe', args=[recipe_1_s2.id]), follow=True).status_code == 404


def test_logged_in_user_gets_app(u1_s1, categorized):
    # the public pages stay reachable for logged in users (the start page itself is the vue app, not tested here)
    assert u1_s1.get(reverse('public_index')).status_code == 200


def test_api_still_requires_login(a_u, categorized):
    assert a_u.get(reverse('api:recipe-list')).status_code == 403


def test_only_public_tagged_recipes(a_u, categorized, recipe_1_s1):
    with scopes_disabled():
        untagged = Recipe.objects.create(name='Unlisted stew', created_by=recipe_1_s1.created_by, space=recipe_1_s1.space)
        untagged.keywords.add(categorized['dessert'])
    assert 'Unlisted stew' not in a_u.get(reverse('index')).content.decode()
    assert 'Unlisted stew' not in a_u.get(reverse('public_category', args=[categorized['dessert'].id]), follow=True).content.decode()
    assert a_u.get(reverse('public_recipe', args=[untagged.id]), follow=True).status_code == 404
    # the public marker keyword itself is not listed on the recipe
    html = a_u.get(reverse('public_recipe', args=[categorized['public'].id]), follow=True).content.decode()
    assert '>Public<' not in html


def test_only_category_keywords_have_pages(a_u, categorized):
    with scopes_disabled():
        other = Keyword.objects.get(name='Not public')
    assert a_u.get(reverse('public_category', args=[other.id]), follow=True).status_code == 404


def test_recipe_detail_servings_scaler(a_u, categorized):
    html = a_u.get(reverse('public_recipe', args=[categorized['public'].id]), follow=True).content.decode()
    # the fixture recipe has 4 servings and ingredients with amount 1
    assert 'class="scaler" data-base="4" data-mode="servings"' in html
    assert '<span class="scalable" data-amount="1">1</span>' in html


def test_recipe_detail_factor_scaler_without_servings(a_u, categorized):
    recipe = categorized['public']
    with scopes_disabled():
        recipe.servings = 0
        recipe.save()
    html = a_u.get(reverse('public_recipe', args=[recipe.id]), follow=True).content.decode()
    assert 'data-base="1" data-mode="factor"' in html
    assert '×1' in html


def test_scalable_amounts():
    from cookbook.views.public import SCALABLE_NUMBER_RE, scalable_amount_html
    assert scalable_amount_html('10.000') == '<span class="scalable" data-amount="10">10</span>'
    assert scalable_amount_html('0.3333333') == '<span class="scalable" data-amount="0.3333333">0.333</span>'
    vue = "<scalable-number v-bind:number='2.5' v-bind:factor='ingredient_factor'></scalable-number>"
    assert SCALABLE_NUMBER_RE.sub(lambda m: scalable_amount_html(m.group(1)), vue) == '<span class="scalable" data-amount="2.5">2.5</span>'


def test_color_scheme_follows_system_by_default(a_u, u1_s1, categorized):
    html = a_u.get(reverse('public_index')).content.decode()
    assert 'prefers-color-scheme: dark' in html
    assert ' data-theme=' not in html
    # a new user's preference is SYSTEM, so no forced scheme either
    assert ' data-theme=' not in u1_s1.get(reverse('public_index')).content.decode()


@pytest.mark.parametrize('theme, forced', [('TANDOOR', 'light'), ('TANDOOR_DARK', 'dark')])
def test_color_scheme_forced_by_user_preference(u1_s1, categorized, theme, forced):
    with scopes_disabled():
        up = auth.get_user(u1_s1).userpreference
        up.theme = theme
        up.save()
    assert f'data-theme="{forced}"' in u1_s1.get(reverse('public_index')).content.decode()


def test_no_public_keyword_shows_nothing(a_u, categorized, public_space):
    public_space.public_keyword = None
    public_space.save()
    assert 'Chocolate cake' not in a_u.get(reverse('index')).content.decode()
    assert a_u.get(reverse('public_recipe', args=[categorized['public'].id]), follow=True).status_code == 404


def test_disabling_turns_site_off(a_u, categorized, public_space):
    public_space.public_enabled = False
    public_space.save()
    assert a_u.get(reverse('index')).status_code == 302
    assert a_u.get(reverse('public_index')).status_code == 302


def space_url(space):
    return reverse('api:space-detail', args=[space.pk])


@pytest.fixture
def space_admin(a1_s1, space_1):
    """ space settings can only be changed by the space owner, enabling the public site needs a superuser """
    user = auth.get_user(a1_s1)
    user.is_superuser = True
    user.save()
    space_1.created_by = user
    space_1.save()
    return a1_s1


def test_space_admin_cannot_enable_public_site_without_superuser(a1_s1, space_1):
    space_1.created_by = auth.get_user(a1_s1)
    space_1.save()
    r = a1_s1.patch(space_url(space_1), {'public_enabled': True}, content_type='application/json')
    assert r.status_code == 200
    space_1.refresh_from_db()
    assert not space_1.public_enabled


def test_admin_can_configure_public_site(space_admin, space_1):
    with scopes_disabled():
        public = Keyword.add_root(name='Public', space=space_1)
        root = Keyword.add_root(name='Categories', space=space_1)
    r = space_admin.patch(space_url(space_1), {'public_enabled': True, 'public_keyword': public.pk, 'category_keyword': root.pk}, content_type='application/json')
    assert r.status_code == 200, r.content
    space_1.refresh_from_db()
    assert space_1.public_enabled
    assert space_1.public_keyword_id == public.pk
    assert space_1.category_keyword_id == root.pk
    assert r.json()['category_keyword'] == root.pk


def test_user_cannot_configure_public_site(u1_s1, space_1):
    assert u1_s1.patch(space_url(space_1), {'public_enabled': True}, content_type='application/json').status_code == 403
    space_1.refresh_from_db()
    assert not space_1.public_enabled


def test_only_one_public_space(space_admin, space_1, space_2):
    space_2.public_enabled = True
    space_2.save()
    r = space_admin.patch(space_url(space_1), {'public_enabled': True}, content_type='application/json')
    assert r.status_code == 400
    space_1.refresh_from_db()
    assert not space_1.public_enabled


def test_keyword_from_other_space_rejected(space_admin, space_1, space_2):
    with scopes_disabled():
        foreign = Keyword.add_root(name='Public', space=space_2)
    r = space_admin.patch(space_url(space_1), {'public_keyword': foreign.pk}, content_type='application/json')
    assert r.status_code == 400
    space_1.refresh_from_db()
    assert space_1.public_keyword_id is None


def test_migration_copies_env_settings(space_1, space_2, monkeypatch):
    import importlib
    from django.apps import apps
    migration = importlib.import_module('cookbook.migrations.0245_space_public_site')
    with scopes_disabled():
        public = Keyword.add_root(name='public', space=space_1)
        root = Keyword.add_root(name='Categories', space=space_1)
        root_2 = Keyword.add_root(name='Categories', space=space_2)
    monkeypatch.setenv('PUBLIC_SPACE', str(space_1.pk))
    monkeypatch.delenv('PUBLIC_KEYWORD', raising=False)
    monkeypatch.delenv('CATEGORY_KEYWORD', raising=False)
    migration.from_env(apps, None)
    space_1.refresh_from_db()
    space_2.refresh_from_db()
    assert space_1.public_enabled and space_1.public_keyword_id == public.pk and space_1.category_keyword_id == root.pk
    assert not space_2.public_enabled and space_2.public_keyword_id is None and space_2.category_keyword_id == root_2.pk


@pytest.mark.parametrize('scheme, forced', [('AUTO', None), ('LIGHT', 'light'), ('DARK', 'dark')])
def test_space_color_scheme(a_u, categorized, public_space, scheme, forced):
    public_space.public_color_scheme = scheme
    public_space.save()
    html = a_u.get(reverse('public_index')).content.decode()
    if forced:
        assert f'data-theme="{forced}"' in html
    else:
        assert ' data-theme=' not in html


def test_generic_servings_text_hidden(a_u, categorized):
    recipe = categorized['public']
    with scopes_disabled():
        recipe.servings_text = 'servings'
        recipe.save()
    html = a_u.get(reverse('public_recipe', args=[recipe.id]), follow=True).content.decode()
    assert '<span>servings</span>' not in html
    with scopes_disabled():
        recipe.servings_text = 'pancakes'
        recipe.save()
    assert '<span>pancakes</span>' in a_u.get(reverse('public_recipe', args=[recipe.id]), follow=True).content.decode()


def test_slug_urls(a_u, categorized):
    recipe = categorized['public']
    dessert = categorized['dessert']
    assert recipe_url(recipe) == reverse('public_recipe', kwargs={'pk': recipe.pk, 'slug': 'chocolate-cake'})
    html = a_u.get(reverse('index')).content.decode()
    assert f'href="{recipe_url(recipe)}"' in html
    assert f'href="{category_url(dessert)}' in html

    r = a_u.get(recipe_url(recipe))
    assert r.status_code == 200
    assert f'<link rel="canonical" href="http://testserver{recipe_url(recipe)}">' in r.content.decode()
    assert a_u.get(category_url(dessert) + '?sort=name').status_code == 200


def test_old_and_wrong_slug_urls_redirect(a_u, categorized):
    recipe = categorized['public']
    for old in (reverse('public_recipe', args=[recipe.pk]), reverse('public_recipe', kwargs={'pk': recipe.pk, 'slug': 'old-name'})):
        r = a_u.get(old)
        assert r.status_code == 301
        assert r['Location'] == recipe_url(recipe)
    r = a_u.get(reverse('public_category', args=[categorized['dessert'].pk]) + '?sort=name')
    assert r.status_code == 301
    assert r['Location'] == category_url(categorized['dessert']) + '?sort=name'


def test_slug_with_swedish_letters(categorized):
    recipe = categorized['public']
    recipe.name = 'Kladdkaka med grädde & bär'
    assert recipe_url(recipe).endswith(f'/{recipe.pk}-kladdkaka-med-gradde-bar/')
    recipe.name = '???'
    assert recipe_url(recipe).endswith(f'/recipe/{recipe.pk}/')


def test_app_recipe_link_redirects_anonymous_to_public_page(a_u, categorized):
    r = a_u.get(f"/recipe/{categorized['public'].pk}")
    assert r.status_code == 302
    assert r['Location'] == recipe_url(categorized['public'])
    # recipes that are not public still go to the login
    assert a_u.get(f"/recipe/{categorized['private'].pk}")['Location'] != recipe_url(categorized['private'])


def test_empty_categories_hidden(a_u, categorized, public_space):
    with scopes_disabled():
        root = public_space.category_keyword
        empty = root.add_child(name='Soups', space=public_space)
        # a category whose only public recipe sits in a sub keyword is still shown
        bread = root.add_child(name='Bread', space=public_space)
        rye = bread.add_child(name='Rye', space=public_space)
        categorized['public'].keywords.add(rye)
    html = a_u.get(reverse('public_recipes')).content.decode()
    assert 'Soups' not in html
    assert 'Bread' in html
    assert a_u.get(reverse('public_category', args=[empty.pk]), follow=True).status_code == 404
    assert a_u.get(reverse('public_category', args=[bread.pk]), follow=True).status_code == 200


def test_installable_for_visitors(a_u, categorized):
    html = a_u.get(reverse('index')).content.decode()
    assert f'href="{reverse("web_manifest")}"' in html
    assert reverse('service_worker') in html

    r = a_u.get(reverse('web_manifest'))
    assert r.status_code == 200
    manifest = r.json()
    assert manifest['name'] == 'Our Kitchen'
    assert manifest['id'] == reverse('index')
    # these need a login
    assert 'shortcuts' not in manifest
    assert 'share_target' not in manifest
    assert {'192x192', '512x512'} <= {i['sizes'] for i in manifest['icons']}

    # cached by the service worker, a redirect to the login page would break its installation
    r = a_u.get(reverse('view_offline'))
    assert r.status_code == 200
    assert 'Our Kitchen' in r.content.decode()


def test_installable_for_users(u1_s1, public_space):
    manifest = u1_s1.get(reverse('web_manifest')).json()
    assert manifest['name'] == 'Our Kitchen'
    assert len(manifest['shortcuts']) == 2
    assert manifest['share_target']['action'] == '/recipe/import'


def test_manifest_uses_only_uploaded_icons(a_u, u1_s1, public_space):
    with scopes_disabled():
        public_space.logo_color_512 = UserFile.objects.bulk_create([  # save() needs the file to exist
            UserFile(name='logo', file='files/our_logo.png', space=public_space, created_by=auth.get_user(u1_s1))])[0]
        public_space.save()
    icons = a_u.get(reverse('web_manifest')).json()['icons']
    assert [i['sizes'] for i in icons] == ['512x512']
    assert 'our_logo.png' in icons[0]['src']
