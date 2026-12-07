from django import template

register = template.Library()


@register.filter
def lire(mapping, key):
    if isinstance(mapping, dict):
        return mapping.get(key, '')
    return ''
