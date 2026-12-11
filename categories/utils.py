from .models import Category


def get_category_choices(exclude_ids=None, only_active=False):
    """
    Categories for a dropdown. Each one has its full path,
    e.g. 'Electronics > Mobiles'.
    exclude_ids: categories that must not be listed.
    only_active: leave out inactive categories.
    """
    exclude_ids = exclude_ids or []

    # One query for everything, then build the paths in Python
    rows = {
        row["pk"]: row
        for row in Category.objects.values("pk", "name", "slug", "parent_id", "is_active")
    }

    choices = []

    for pk, row in rows.items():

        if pk in exclude_ids:
            continue

        if only_active and not row["is_active"]:
            continue

        names = [row["name"]]
        parent_id = row["parent_id"]

        while parent_id is not None:
            names.append(rows[parent_id]["name"])
            parent_id = rows[parent_id]["parent_id"]

        names.reverse()

        choices.append({
            "pk": pk,
            "slug": row["slug"],
            "path": " > ".join(names),
        })

    choices.sort(key=lambda choice: choice["path"].lower())

    return choices
