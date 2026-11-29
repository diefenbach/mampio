"""Template tags for grouping list items and choosing departments."""

from django import template
from django.utils.translation import gettext as _

from mampio.departments import department_choices as sorted_department_choices

register = template.Library()


@register.simple_tag
def department_groups(shopping_list):
    """Group the list's items by department, in the user's department order, skipping empty ones.

    Within a department the open items come first and the completed ones after them, each in their saved
    order. Every group has its item count and whether all of its items are completed.
    """
    departments = list(shopping_list.user.departments.all())
    groups = {department.pk: [] for department in departments}
    groups[None] = []
    for item in shopping_list.items.all():
        groups[item.department_id].append(item)
    labels = {department.pk: str(department) for department in departments}
    labels[None] = _("Without department")
    codes = {department.pk: department.code for department in departments}
    codes[None] = ""
    return [
        {
            "value": codes[key],
            "label": labels[key],
            "items": sorted(items, key=lambda item: item.checked),
            "count": len(items),
            "done": all(item.checked for item in items),
        }
        for key, items in groups.items()
        if items
    ]


@register.simple_tag
def department_choices(user):
    """Return the user's departments as sorted (code, label) choices for a select."""
    return sorted_department_choices(user)
