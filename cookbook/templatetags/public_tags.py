from django import template

register = template.Library()


@register.filter
def public_recipe_url(recipe):
    from cookbook.views.public import recipe_url
    return recipe_url(recipe)


@register.filter
def public_category_url(keyword):
    from cookbook.views.public import category_url
    return category_url(keyword)
