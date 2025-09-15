from django import template

register = template.Library()

@register.filter
def div(value, arg):
    """Custom filter to perform division"""
    try:
        return float(value) / float(arg)
    except (ValueError, ZeroDivisionError):
        return 0

@register.filter
def mul(value, arg):
    """Custom filter to perform multiplication"""
    try:
        return float(value) * float(arg)
    except ValueError:
        return 0

@register.filter
def subtract(value, arg):
    """Custom filter to perform subtraction"""
    try:
        return int(value) - int(arg)
    except (ValueError, TypeError):
        return 0