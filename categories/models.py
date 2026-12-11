from django.db import models
from django.utils.text import slugify


# Create your models here.
class Category(models.Model):
    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
    )
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="categories/", blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "categories"
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        # Make a unique slug from the name (only the first time)
        if not self.slug:
            base_slug = slugify(self.name) or "category"
            slug = base_slug
            number = 2

            while Category.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base_slug}-{number}"
                number += 1

            self.slug = slug

        super().save(*args, **kwargs)

    def get_ancestors(self):
        """Parents from the top-level category down to the direct parent."""
        ancestors = []
        node = self.parent

        while node is not None:
            ancestors.append(node)
            node = node.parent

        ancestors.reverse()
        return ancestors

    def get_descendant_ids(self):
        """IDs of all children, grandchildren and so on."""
        ids = []
        parent_ids = [self.pk]

        while parent_ids:
            parent_ids = list(
                Category.objects.filter(parent_id__in=parent_ids)
                .values_list("pk", flat=True)
            )
            ids.extend(parent_ids)

        return ids
