from django.conf import settings
from django.db import models

from apps.core.utils import keep_name


class GalleryImage(models.Model):
    """A slide in the homepage gallery, managed by staff."""

    FOCUS = [("center", "Centre"), ("top", "Top"), ("bottom", "Bottom")]

    image = models.ImageField(upload_to=keep_name)
    title = models.CharField(
        max_length=120, help_text="The dark opening line under the slides, e.g. the client or project."
    )
    description = models.CharField(
        max_length=240, blank=True, help_text="The grey sentence that runs on from the title."
    )
    alt_text = models.CharField(
        max_length=200, blank=True, help_text="Describe the picture for people who cannot see it."
    )
    caption = models.CharField(
        max_length=40, blank=True, help_text="Short label shown on the open slide, e.g. 'Flyer design'."
    )
    action_label = models.CharField(max_length=40, blank=True, default="View design")
    action_url = models.URLField(
        blank=True, help_text="Optional. Leave empty to open the full picture instead."
    )
    focus = models.CharField(
        max_length=8, choices=FOCUS, default="center",
        help_text="Which part of the picture stays in view when a slide is narrow.",
    )
    display_order = models.IntegerField(default=0)
    is_published = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    legacy_id = models.IntegerField(unique=True, null=True, blank=True)

    class Meta:
        ordering = ["display_order", "id"]

    def __str__(self):
        return self.title


class SiteReview(models.Model):
    """What a customer says about AD Smart, shown on the landing page.

    A card owner writes their own (one each) and it waits for staff to read it; staff can also type
    one a customer gave them, which shows straight away.
    """

    author = models.CharField(max_length=120)
    text = models.TextField(max_length=400)
    rating = models.PositiveSmallIntegerField(null=True, blank=True, choices=[(n, str(n)) for n in range(1, 6)])
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="site_review",
        help_text="Empty when staff typed it for a customer.",
    )
    is_published = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.author

    @property
    def stars(self):
        return "★" * (self.rating or 0) + "☆" * (5 - (self.rating or 0))
