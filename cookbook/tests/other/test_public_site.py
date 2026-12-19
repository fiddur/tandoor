import pytest
from django.contrib import auth
from django.urls import reverse
from django_scopes import scopes_disabled

from cookbook.models import Keyword, Recipe


@pytest.fixture
def public_space(space_1, settings):
    settings.PUBLIC_SPACE = space_1.pk
    settings.CATEGORY_KEYWORD = 'Categories'
    space_1.name = 'Our Kitchen'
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


def test_disabled_without_setting(a_u, space_1, settings):
    settings.PUBLIC_SPACE = 0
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
    r = a_u.get(reverse('public_category', args=[categorized['dessert'].id]) + '?sort=rating')
    assert r.status_code == 200
    assert 'Chocolate cake' in r.content.decode()
    assert 'Secret sauce' not in r.content.decode()

    r = a_u.get(reverse('public_recipes') + '?q=sauce')
    assert r.status_code == 200
    assert 'Secret sauce' not in r.content.decode()


def test_recipe_detail(a_u, categorized):
    r = a_u.get(reverse('public_recipe', args=[categorized['public'].id]))
    assert r.status_code == 200
    assert 'Chocolate cake' in r.content.decode()
    assert a_u.get(reverse('public_recipe', args=[categorized['private'].id])).status_code == 404


def test_other_space_not_visible(a_u, public_space, recipe_1_s2):
    assert a_u.get(reverse('public_recipe', args=[recipe_1_s2.id])).status_code == 404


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
    assert 'Unlisted stew' not in a_u.get(reverse('public_category', args=[categorized['dessert'].id])).content.decode()
    assert a_u.get(reverse('public_recipe', args=[untagged.id])).status_code == 404
    # the public marker keyword itself is not listed on the recipe
    html = a_u.get(reverse('public_recipe', args=[categorized['public'].id])).content.decode()
    assert '>Public<' not in html


def test_only_category_keywords_have_pages(a_u, categorized):
    with scopes_disabled():
        other = Keyword.objects.get(name='Not public')
    assert a_u.get(reverse('public_category', args=[other.id])).status_code == 404
