"""
Public, read-only recipe site for anonymous visitors.

Enabled in the space settings (Space.public_enabled, only one space can be public).
Only recipes tagged with the space's public keyword (or one of its children) are shown, private recipes never.
Categories are the child keywords of the space's category keyword.
"""
import re
from decimal import Decimal

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Avg, F, Q
from django.http import Http404, HttpResponsePermanentRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.text import slugify
from django_scopes import scope, scopes_disabled

from cookbook.models import Keyword, Recipe, Space

CATEGORY_ROW_SIZE = 8
PAGE_SIZE = 24

SORT_ORDERS = {
    'new': (F('created_at').desc(),),
    'rating': (F('rating').desc(nulls_last=True), F('created_at').desc()),
    'name': (F('name').asc(),),
}


def public_url(name, obj):
    """ /public/<kind>/<id>-<slug>/, the id keeps links working when the name changes """
    slug = slugify(obj.name)[:60].strip('-')
    if slug:
        return reverse(name, kwargs={'pk': obj.pk, 'slug': slug})
    return reverse(name, kwargs={'pk': obj.pk})


def recipe_url(recipe):
    return public_url('public_recipe', recipe)


def category_url(keyword):
    return public_url('public_category', keyword)


def canonical_redirect(request, url):
    """ permanent redirect to the canonical url if the request used another one (old id-only url or outdated slug) """
    if request.path == url:
        return None
    query = request.GET.urlencode()
    return HttpResponsePermanentRedirect(url + ('?' + query if query else ''))


def get_public_space():
    """ the space shown to anonymous visitors, or None if no space has the public site enabled """
    with scopes_disabled():
        return Space.objects.filter(public_enabled=True).order_by('pk').first()


def get_category_root(space):
    """ the keyword whose children are the categories, or None """
    if not space.category_keyword_id:
        return None
    return Keyword.objects.filter(space=space, pk=space.category_keyword_id).first()


def get_categories(space):
    """ the children of the category keyword that have at least one public recipe (also counting sub keywords) """
    root = get_category_root(space)
    if root is None:
        return []
    recipes = public_recipes(space)
    return [c for c in root.get_children().order_by('name') if recipes_in_keyword(recipes, c).exists()]


def get_public_keyword_ids(space):
    if not space.public_keyword_id:
        return set()
    keyword = Keyword.objects.filter(space=space, pk=space.public_keyword_id).first()
    if keyword is None:
        return set()
    return set(keyword.get_descendants_and_self().values_list('id', flat=True))


def public_recipes(space):
    """ recipes visible on the public site: tagged with the public keyword and not private """
    public_ids = Recipe.objects.filter(space=space, private=False, keywords__in=get_public_keyword_ids(space)).values('id')
    return Recipe.objects.filter(space=space, pk__in=public_ids).annotate(
        rating=Avg('cooklog__rating', filter=Q(cooklog__rating__gt=0)),
    )


def sorted_recipes(qs, sort):
    return qs.order_by(*SORT_ORDERS.get(sort, SORT_ORDERS['new']))


def recipes_in_keyword(qs, keyword):
    return qs.filter(keywords__in=keyword.get_descendants_and_self()).distinct()


def get_sort(request):
    sort = request.GET.get('sort', 'new')
    return sort if sort in SORT_ORDERS else 'new'


def get_color_scheme(request, space):
    """ 'light' or 'dark' to force a colour scheme, '' to follow the visitor's system setting """
    if request.user.is_authenticated:
        # a logged-in user's own light/dark theme wins over the space setting
        theme = getattr(getattr(request.user, 'userpreference', None), 'theme', None)
        if theme == 'TANDOOR':
            return 'light'
        if theme == 'TANDOOR_DARK':
            return 'dark'
    return {'LIGHT': 'light', 'DARK': 'dark'}.get(space.public_color_scheme, '')


def base_context(request, space):
    return {
        'color_scheme': get_color_scheme(request, space),
        'space': space,
        'site_name': space.app_name or space.name,
        'categories': get_categories(space),
        'source_code_url': settings.SOURCE_CODE_URL,
        'sort': get_sort(request),
        'query': request.GET.get('q', '').strip()[:128],
    }


def require_public_space():
    space = get_public_space()
    if space is None:
        raise Http404()
    return space


def front_page(request):
    space = require_public_space()
    with scope(space=space):
        ctx = base_context(request, space)
        recipes = public_recipes(space)
        rows = []
        for category in ctx['categories']:
            category_recipes = list(sorted_recipes(recipes_in_keyword(recipes, category), ctx['sort'])[:CATEGORY_ROW_SIZE])
            if category_recipes:
                rows.append({'category': category, 'recipes': category_recipes})
        ctx['rows'] = rows
        if not rows:
            # no categories configured (yet), show the latest recipes instead
            ctx['latest'] = list(sorted_recipes(recipes, ctx['sort'])[:PAGE_SIZE])
        return render(request, 'public/front_page.html', ctx)


def recipe_list(request, pk=None, slug=None):
    space = require_public_space()
    with scope(space=space):
        ctx = base_context(request, space)
        recipes = public_recipes(space)
        if pk is not None:
            # only categories (and their sub keywords) with public recipes have public pages
            category_ids = set()
            for c in ctx['categories']:
                category_ids.update(c.get_descendants_and_self().values_list('id', flat=True))
            keyword = Keyword.objects.filter(space=space, pk=pk, pk__in=category_ids).first()
            if keyword is None:
                raise Http404()
            recipes = recipes_in_keyword(recipes, keyword)
            if not recipes.exists():
                raise Http404()
            if redirect := canonical_redirect(request, category_url(keyword)):
                return redirect
            ctx['keyword'] = keyword
            ctx['canonical_url'] = request.build_absolute_uri(category_url(keyword))
        if ctx['query']:
            recipes = recipes.filter(Q(name__icontains=ctx['query']) | Q(keywords__name__icontains=ctx['query'])).distinct()

        ctx['page'] = Paginator(sorted_recipes(recipes, ctx['sort']), PAGE_SIZE).get_page(request.GET.get('page'))
        return render(request, 'public/recipe_list.html', ctx)


SCALABLE_NUMBER_RE = re.compile(r"<scalable-number v-bind:number=['\"]([0-9.eE+-]+)['\"][^>]*>\s*</scalable-number>")


def format_amount(amount):
    if amount is None:
        return ''
    amount = Decimal(amount).quantize(Decimal('0.001')).normalize()
    if amount == 0:
        return ''
    text = format(amount, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def ingredient_display(ingredient):
    amount = '' if ingredient.no_amount else format_amount(ingredient.amount)
    plural = ingredient.amount is not None and ingredient.amount > 1
    unit = ''
    if ingredient.unit and not ingredient.no_amount:
        unit = (ingredient.unit.plural_name if plural and ingredient.unit.plural_name else ingredient.unit.name) or ''
    food = ''
    if ingredient.food:
        food = (ingredient.food.plural_name if plural and ingredient.food.plural_name else ingredient.food.name) or ''
    return {
        'is_header': ingredient.is_header,
        'amount': amount,
        # unrounded base amount for client side scaling, empty when the amount must not be scaled
        'base_amount': '' if not amount else format(Decimal(ingredient.amount).normalize(), 'f'),
        'unit': unit,
        'food': food,
        'note': ingredient.note or '',
    }


def scalable_amount_html(value):
    """ a number that the servings control on the recipe page can scale """
    value = Decimal(value)
    return f'<span class="scalable" data-amount="{format(value.normalize(), 'f')}">{format_amount(value)}</span>'


def render_step_instructions(step):
    html = step.get_instruction_render()
    # the instruction renderer emits a vue component for scalable amounts, replace it with a plain span
    return SCALABLE_NUMBER_RE.sub(lambda m: scalable_amount_html(m.group(1)), html)


# servings texts that only repeat the (translated) "Servings" label, mostly left over from imported english recipes ("4 servings")
GENERIC_SERVINGS_TEXTS = {'serving', 'servings', 'serves', 'portion', 'portions', 'portioner', 'yield', 'yields', 'people', 'persons'}


def servings_text(recipe):
    text = (recipe.servings_text or '').strip()
    return '' if text.lower().strip('.:() ') in GENERIC_SERVINGS_TEXTS else text


def recipe_detail(request, pk, slug=None):
    space = require_public_space()
    with scope(space=space):
        recipe = public_recipes(space).filter(pk=pk).first()
        if recipe is None:
            raise Http404()
        if redirect := canonical_redirect(request, recipe_url(recipe)):
            return redirect

        ctx = base_context(request, space)
        category_ids = set()
        for c in ctx['categories']:
            category_ids.update(c.get_descendants_and_self().values_list('id', flat=True))

        steps = []
        overview = []
        for step in recipe.steps.all().prefetch_related('ingredients__food', 'ingredients__unit').order_by('order', 'pk'):
            ingredients = [ingredient_display(i) for i in step.ingredients.all().order_by('order', 'pk')]
            overview += ingredients
            sub_recipe = None
            if step.step_recipe_id:
                sub_recipe = public_recipes(space).filter(pk=step.step_recipe_id).first()
            steps.append({
                'step': step,
                'ingredients': ingredients,
                'instructions': render_step_instructions(step),
                'sub_recipe': sub_recipe,
            })

        if recipe.show_ingredient_overview and len(steps) == 1:
            # a single step would just repeat the ingredient overview
            steps[0]['ingredients'] = []

        ctx.update({
            'recipe': recipe,
            # recipes without servings are scaled with a plain multiplier instead
            'base_servings': recipe.servings if recipe.servings and recipe.servings > 0 else None,
            'servings_text': servings_text(recipe),
            'steps': steps,
            'ingredient_overview': overview if recipe.show_ingredient_overview else [],
            'keywords': [{'keyword': k, 'is_category': k.id in category_ids} for k in recipe.keywords.exclude(id__in=get_public_keyword_ids(space)).order_by('name')],
            'rating_count': recipe.cooklog_set.filter(rating__gt=0).count(),
            'canonical_url': request.build_absolute_uri(recipe_url(recipe)),
        })
        return render(request, 'public/recipe_detail.html', ctx)
