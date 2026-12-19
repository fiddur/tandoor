"""
Public, read-only recipe site for anonymous visitors.

Enabled by setting PUBLIC_SPACE to the id of the space whose recipes should be shown.
Only recipes tagged with the keyword named PUBLIC_KEYWORD (or one of its children) are shown, private recipes never.
Categories are the child keywords of the top level keyword named CATEGORY_KEYWORD.
"""
import re
from decimal import Decimal

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Avg, F, Q
from django.http import Http404
from django.shortcuts import render
from django_scopes import scope, scopes_disabled

from cookbook.models import Keyword, Recipe, Space

CATEGORY_ROW_SIZE = 8
PAGE_SIZE = 24

SORT_ORDERS = {
    'new': (F('created_at').desc(),),
    'rating': (F('rating').desc(nulls_last=True), F('created_at').desc()),
    'name': (F('name').asc(),),
}


def get_public_space():
    if not settings.PUBLIC_SPACE:
        return None
    with scopes_disabled():
        return Space.objects.filter(pk=settings.PUBLIC_SPACE).first()


def get_category_root(space):
    """ the top level keyword whose children are the categories, or None """
    if not settings.CATEGORY_KEYWORD:
        return None
    return Keyword.objects.filter(space=space, depth=1, name__iexact=settings.CATEGORY_KEYWORD).first()


def get_categories(space):
    root = get_category_root(space)
    if root is None:
        return []
    return list(root.get_children().order_by('name'))


def get_public_keyword_ids(space):
    keywords = Keyword.objects.filter(space=space, name__iexact=settings.PUBLIC_KEYWORD) if settings.PUBLIC_KEYWORD else Keyword.objects.none()
    ids = set()
    for k in keywords:
        ids.update(k.get_descendants_and_self().values_list('id', flat=True))
    return ids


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


def base_context(request, space):
    return {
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


def recipe_list(request, keyword_id=None):
    space = require_public_space()
    with scope(space=space):
        ctx = base_context(request, space)
        recipes = public_recipes(space)
        if keyword_id is not None:
            # only categories (and their sub keywords) have public pages
            category_ids = set()
            for c in ctx['categories']:
                category_ids.update(c.get_descendants_and_self().values_list('id', flat=True))
            keyword = Keyword.objects.filter(space=space, pk=keyword_id, pk__in=category_ids).first()
            if keyword is None:
                raise Http404()
            ctx['keyword'] = keyword
            recipes = recipes_in_keyword(recipes, keyword)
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


def recipe_detail(request, pk):
    space = require_public_space()
    with scope(space=space):
        recipe = public_recipes(space).filter(pk=pk).first()
        if recipe is None:
            raise Http404()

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
            'steps': steps,
            'ingredient_overview': overview if recipe.show_ingredient_overview else [],
            'keywords': [{'keyword': k, 'is_category': k.id in category_ids} for k in recipe.keywords.exclude(id__in=get_public_keyword_ids(space)).order_by('name')],
            'rating_count': recipe.cooklog_set.filter(rating__gt=0).count(),
        })
        return render(request, 'public/recipe_detail.html', ctx)
