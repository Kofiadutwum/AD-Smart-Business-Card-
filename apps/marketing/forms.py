from django import forms
from django.utils.translation import gettext_lazy as _

from .models import SiteReview


class ReviewForm(forms.ModelForm):
    """A card owner's own words for the landing page."""

    rating = forms.TypedChoiceField(
        label=_("Stars (optional)"), required=False, coerce=int, empty_value=None,
        choices=[("", "—")] + [(n, "★" * n + "☆" * (5 - n)) for n in range(5, 0, -1)],
    )

    class Meta:
        model = SiteReview
        fields = ["text", "rating"]
        labels = {"text": _("Your review")}
        widgets = {"text": forms.Textarea(attrs={"rows": 4})}
