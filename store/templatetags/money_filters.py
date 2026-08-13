from django import template

register = template.Library()

@register.filter
def money(value):
    try:
        amount = int(value)
    except (TypeError, ValueError):
        try:
            amount = int(float(value))
        except (TypeError, ValueError):
            return ''
    return f"{amount:,}".replace(",", ".") + "₫"

@register.filter
def dict_get(dictionary, key):
    if not isinstance(dictionary, dict):
        return ''
    return dictionary.get(key, '')
