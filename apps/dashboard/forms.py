"""Card editor forms (Sections 3.1, 12, PRV-01)."""

import re

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import UploadedFile
from django.forms import inlineformset_factory

from apps.cards.colors import valid_hex
from apps.cards.models import (
    ACCENT_PRESETS, HIDEABLE_FIELDS, MAX_PRODUCT_PICTURES, BusinessPage, BusinessProduct,
    BusinessPicture, BusinessReview, BusinessService, BusinessTeamMember, Card, CardPhone, ProductCategory, ProductPhoto,
    SocialLink, accent_choices,
)
from apps.core.fields import PictureField
from apps.core.fields import PhoneInput
from apps.core.utils import PICTURE_ACCEPT, normalise_phone, process_image
from django.utils.translation import gettext_lazy as _

GPS_RE = re.compile(r"^[A-Z]{2}-\d{1,4}-\d{3,4}$")


class CardForm(forms.ModelForm):
    avatar_upload = PictureField(
        label=_("Profile photo"), required=False, help_text=_("JPG, PNG, HEIC, WebP and more, up to 10 MB. We resize it for fast loading.")
    )
    remove_avatar = forms.BooleanField(label=_("Remove photo"), required=False)
    logo_upload = PictureField(label=_("Business logo"), required=False, help_text=_("PNG with a transparent background works best."))
    remove_logo = forms.BooleanField(label=_("Remove logo"), required=False)
    background_upload = PictureField(label=_("Background image"), required=False)
    remove_background = forms.BooleanField(label=_("Remove background"), required=False)
    accent_preset = forms.ChoiceField(
        label=_("Card colour"), choices=accent_choices() + [("custom", _("Custom"))],
        widget=forms.RadioSelect, required=False,
    )
    accent_custom = forms.CharField(label=_("Custom colour"), required=False, widget=forms.TextInput(attrs={"type": "color"}))
    card_colour = forms.CharField(label=_("Band colour"), required=False, widget=forms.TextInput(attrs={"type": "color"}))
    visible = forms.MultipleChoiceField(
        label=_("Show on my public card"), choices=HIDEABLE_FIELDS, widget=forms.CheckboxSelectMultiple, required=False
    )

    class Meta:
        model = Card
        fields = [
            "full_name", "job_title", "business_name", "bio",
            "whatsapp", "email", "website", "address", "ghana_post_gps", "latitude", "longitude",
            "template", "button_style", "icon_layout", "hide_branding",
            "allow_indexing", "collect_leads", "is_published",
        ]
        labels = {
            "full_name": _("Full name"),
            "job_title": _("Position / job title"),
            "business_name": _("Business name"),
            "bio": _("Short bio"),
            "whatsapp": _("WhatsApp number"),
            "email": _("Email address"),
            "website": _("Website"),
            "address": _("Physical address"),
            "ghana_post_gps": _("Ghana Post GPS address"),
            "template": _("Layout"),
            "button_style": _("Button style"),
            "icon_layout": _("Social links"),
            "hide_branding": _("Remove “Powered by AD Smart”"),
            "allow_indexing": _("Let search engines show my card"),
            "collect_leads": _("Let visitors send me their details"),
            "is_published": _("Card is visible to the public"),
        }
        help_texts = {
            "bio": _("Up to 300 characters."),
            "whatsapp": _("Can differ from your call number."),
            "ghana_post_gps": _("For example GA-123-4567."),
            "allow_indexing": _("Off by default, so your card only reaches people you share it with."),
        }
        widgets = {
            "bio": forms.Textarea(attrs={"rows": 3, "maxlength": 300}),
            "template": forms.RadioSelect,
            "button_style": forms.RadioSelect,
            "icon_layout": forms.RadioSelect,
            "latitude": forms.HiddenInput,
            "longitude": forms.HiddenInput,
            "whatsapp": PhoneInput(),
            "website": forms.URLInput(attrs={"placeholder": "https://"}),
            "ghana_post_gps": forms.TextInput(attrs={"placeholder": "GA-123-4567", "autocapitalize": "characters"}),
        }

    def __init__(self, *args, plan, **kwargs):
        super().__init__(*args, **kwargs)
        self.plan = plan
        card = self.instance
        self.fields["visible"].initial = [k for k, _ in HIDEABLE_FIELDS if k not in (card.hidden_fields or [])]
        if card.accent in ACCENT_PRESETS.values():
            self.fields["accent_preset"].initial = card.accent
        else:
            self.fields["accent_preset"].initial = "custom"
            self.fields["accent_custom"].initial = card.accent
        self.fields["card_colour"].initial = card.card_colour or card.accent
        self.fields["card_colour"].widget.attrs["data-custom"] = "1" if card.card_colour else ""
        # Gate plan features (AC-10). Disabled fields keep their current value.
        self.locked = {}
        gates = {
            "logo_upload": plan.allow_logo,
            "remove_logo": plan.allow_logo,
            "background_upload": plan.allow_advanced_style,
            "remove_background": plan.allow_advanced_style,
            "button_style": plan.allow_advanced_style,
            "icon_layout": plan.allow_advanced_style,
            "template": plan.all_templates,
            "accent_custom": plan.custom_colours,
            "card_colour": plan.custom_colours,
            "hide_branding": plan.branding_footer == "removable",
        }
        for name, allowed in gates.items():
            if not allowed:
                self.fields[name].disabled = True
                self.locked[name] = True
        if not plan.custom_colours:
            self.fields["accent_preset"].choices = accent_choices()

    def clean_whatsapp(self):
        value = self.cleaned_data.get("whatsapp")
        return normalise_phone(value) if value else ""

    def clean_ghana_post_gps(self):
        value = (self.cleaned_data.get("ghana_post_gps") or "").strip().upper()
        if value and not GPS_RE.match(value):
            raise ValidationError(_("Use the format GA-123-4567."))
        return value

    def clean_accent_custom(self):
        value = self.cleaned_data.get("accent_custom") or ""
        if value and not valid_hex(value):
            raise ValidationError(_("Choose a colour."))
        return value.lower()

    def clean_card_colour(self):
        value = self.cleaned_data.get("card_colour") or ""
        if value and not valid_hex(value):
            raise ValidationError(_("Choose a colour."))
        return value.lower()

    def _image(self, name, folder, max_px):
        upload = self.cleaned_data.get(name)
        if upload:
            return process_image(upload, folder=folder, max_px=max_px)
        return None

    def clean(self):
        cleaned = super().clean()
        for name, folder, size in (
            ("avatar_upload", "avatars", 640),
            ("logo_upload", "logos", 400),
            ("background_upload", "backgrounds", 1200),
        ):
            try:
                cleaned[name] = self._image(name, folder, size)
            except ValidationError as exc:
                self.add_error(name, exc)
        return cleaned

    def save(self, commit=True):
        card = super().save(commit=False)
        data = self.cleaned_data
        preset = data.get("accent_preset")
        if preset == "custom" and data.get("accent_custom") and self.plan.custom_colours:
            card.accent = data["accent_custom"]
        elif preset and preset != "custom":
            card.accent = preset
        if self.plan.custom_colours:
            # An untouched picker (still showing the old card colour) or a band
            # equal to the card colour means "follow the card colour".
            band = (data.get("card_colour") or "").lower()
            untouched = not card.card_colour and band == (self.fields["card_colour"].initial or "").lower()
            card.card_colour = "" if untouched or band in ("", card.accent.lower()) else band
        card.hidden_fields = [k for k, _ in HIDEABLE_FIELDS if k not in (data.get("visible") or [])]
        for flag, upload, field in (
            ("remove_avatar", "avatar_upload", "avatar"),
            ("remove_logo", "logo_upload", "logo"),
            ("remove_background", "background_upload", "background"),
        ):
            new_file = data.get(upload)
            if new_file:
                old = getattr(card, field)
                if old:
                    old.delete(save=False)
                getattr(card, field).save(new_file.name, new_file, save=False)
            elif data.get(flag) and getattr(card, field):
                getattr(card, field).delete(save=False)
                setattr(card, field, "")
        if commit:
            card.save()
        return card


class PhoneForm(forms.ModelForm):
    class Meta:
        model = CardPhone
        fields = ["number", "label"]
        labels = {"number": _("Phone number"), "label": _("Label")}
        widgets = {
            "number": PhoneInput(),
            "label": forms.TextInput(attrs={"placeholder": _("MTN, Telecel, Office…")}),
        }

    def clean_number(self):
        return normalise_phone(self.cleaned_data["number"])


PhoneFormSet = inlineformset_factory(
    Card, CardPhone, form=PhoneForm, extra=0, max_num=3, validate_max=True, can_delete=True,
    min_num=1, validate_min=True,
)


class SlugForm(forms.Form):
    slug = forms.CharField(
        label=_("Your card link"), max_length=40,
        help_text=_("3 to 40 lowercase letters, numbers and hyphens."),
    )


class SocialLinkForm(forms.ModelForm):
    class Meta:
        model = SocialLink
        fields = ["platform", "url"]
        labels = {"platform": _("Platform"), "url": _("Link")}
        widgets = {"url": forms.URLInput(attrs={"placeholder": "https://"})}


class NewCardForm(forms.Form):
    full_name = forms.CharField(label=_("Full name on the new card"), max_length=120)
    job_title = forms.CharField(label=_("Position"), max_length=120, required=False)


# --------------------------------------------------------------------------
# Business page
# --------------------------------------------------------------------------


# Where each kind of business picture is saved, how big, and the shape it is cropped to. The browser's crop box
# (static/js/cropper.js, switched on by ``data-crop``) cuts the same shape first; the server repeats it for any
# picture the browser could not open, so every cover and portrait always fits its frame.
COVER_SHAPE = (16, 9)
PORTRAIT_SHAPE = (4, 5)  # the arch frame on the page


def _crop_input(shape):
    """A file box the crop script finds: ``shape`` is "16:9", "4:5" or "free"."""
    return forms.FileInput(attrs={"data-crop": shape})


def _swap_or_clear(cleaned, picture_field, remove_field):
    """A new upload replaces the picture; the Remove box clears it; otherwise it stays as it is."""
    if cleaned.get(remove_field) and not isinstance(cleaned.get(picture_field), ContentFile):
        cleaned[picture_field] = False  # False clears a file field, None leaves it alone


class BusinessPageForm(forms.ModelForm):
    cover = PictureField(
        label=_("Cover picture"), required=False, widget=_crop_input("16:9"),
        help_text=_("The wide picture across the top of your page. You choose which part of it shows."),
    )
    remove_cover = forms.BooleanField(label=_("Remove the cover picture"), required=False)
    leader_photo = PictureField(label=_("Photo"), required=False, widget=_crop_input("4:5"))
    remove_leader_photo = forms.BooleanField(label=_("Remove the photo"), required=False)

    field_order = [
        "is_on", "in_marketplace", "tagline", "about", "hours",
        "cover", "remove_cover",
        "leader_name", "leader_title", "leader_bio", "leader_photo", "remove_leader_photo",
    ]

    class Meta:
        model = BusinessPage
        fields = [
            "is_on", "in_marketplace", "tagline", "about", "hours", "cover",
            "leader_name", "leader_title", "leader_bio", "leader_photo",
        ]
        labels = {
            "is_on": _("Show my business page to everyone"),
            "in_marketplace": _("List my shop in the AD Smart marketplace"),
            "tagline": _("Tagline"),
            "about": _("About your business"),
            "hours": _("Opening hours"),
            "leader_name": _("Name"),
            "leader_title": _("Position"),
            "leader_bio": _("A few lines about them"),
        }
        help_texts = {
            "is_on": _("When it is on, an “Explore Business” button appears on your card."),
            "in_marketplace": _("Shoppers can find your products on our shops page and our home page, and message you on WhatsApp. Untick it to stay out."),
            "tagline": _("One short line under your business name."),
            "hours": _("One line for each day or group of days, for example Mon–Fri 8am–6pm."),
            "leader_name": _("The leader section shows on your page once you write a name here."),
        }
        widgets = {
            "about": forms.Textarea(attrs={"rows": 6}),
            "hours": forms.Textarea(attrs={"rows": 4}),
            "leader_bio": forms.Textarea(attrs={"rows": 4}),
        }

    def clean_cover(self):
        upload = self.cleaned_data.get("cover")
        if isinstance(upload, UploadedFile):
            return process_image(upload, folder="covers", max_px=1600, ratio=COVER_SHAPE)
        return upload

    def clean_leader_photo(self):
        upload = self.cleaned_data.get("leader_photo")
        if isinstance(upload, UploadedFile):
            return process_image(upload, folder="people", max_px=800, ratio=PORTRAIT_SHAPE)
        return upload

    def clean(self):
        cleaned = super().clean()
        _swap_or_clear(cleaned, "cover", "remove_cover")
        _swap_or_clear(cleaned, "leader_photo", "remove_leader_photo")
        return cleaned


class TeamMemberForm(forms.ModelForm):
    photo = PictureField(label=_("Photo (optional)"), required=False, widget=_crop_input("4:5"))
    remove_photo = forms.BooleanField(label=_("Remove the photo"), required=False)

    class Meta:
        model = BusinessTeamMember
        fields = ["photo", "name", "role", "text"]
        labels = {"name": _("Name"), "role": _("Position"), "text": _("One line about them or their work (optional)")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            del self.fields["remove_photo"]

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        if isinstance(upload, UploadedFile):
            return process_image(upload, folder="people", max_px=600, ratio=PORTRAIT_SHAPE)
        return upload

    def clean(self):
        cleaned = super().clean()
        _swap_or_clear(cleaned, "photo", "remove_photo")
        return cleaned


class PictureForm(forms.ModelForm):
    """A gallery picture. Any shape is kept: the crop box is optional here."""

    image = PictureField(label=_("Picture"), widget=_crop_input("free"), help_text=_("A product or an event. JPG, PNG, HEIC, WebP and more."))

    class Meta:
        model = BusinessPicture
        fields = ["image", "caption", "kind"]
        labels = {"caption": _("Caption (optional)"), "kind": _("This is a")}
        help_texts = {"caption": _("Shown under the picture when it is opened.")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = [(BusinessPicture.PRODUCT, _("Product")), (BusinessPicture.EVENT, _("Event"))]
        if self.instance.pk:
            self.fields["image"].required = False  # keep the current picture unless a new one is chosen

    def clean_image(self):
        upload = self.cleaned_data.get("image")
        if isinstance(upload, UploadedFile):
            return process_image(upload, folder="gallery", max_px=1400)
        return upload


class MultipleFileInput(forms.FileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """Several files from one input; ``clean`` gives a list (empty when none were chosen)."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput(attrs={"accept": PICTURE_ACCEPT}))
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        clean_one = super().clean
        if isinstance(data, (list, tuple)):
            return [clean_one(item, initial) for item in data if item]
        return [clean_one(data, initial)] if data else []


class ProductForm(forms.ModelForm):
    image = PictureField(label=_("Picture"), help_text=_("JPG, PNG, HEIC, WebP and more. This one is the cover."))
    more = MultipleFileField(
        label=_("More pictures (optional)"), required=False,
        help_text=_("A product can have up to 5 pictures. Shoppers see the others with arrows when they open the product."),
    )
    colours = forms.CharField(
        label=_("Colours (optional)"), required=False, max_length=200,
        help_text=_("One name for each picture, in the same order, such as Pink, Red, Blue. Shoppers pick a colour and see that picture."),
    )

    class Meta:
        model = BusinessProduct
        fields = ["image", "title", "price", "sizes", "category", "description"]
        labels = {
            "title": _("Name"), "price": _("Price (optional)"), "sizes": _("Sizes (optional)"),
            "category": _("Category"), "description": _("Description (optional)"),
        }
        help_texts = {
            "price": _("Write it the way you want it shown, for example GHS 120 or From GHS 50."),
            "sizes": _("For example S, M, L. If some sizes cost more, add a line for them such as 2XL, 3XL = GHS 160."),
            "category": _("Where shoppers find it in the marketplace."),
        }
        widgets = {"sizes": forms.Textarea(attrs={"rows": 2}), "description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = ProductCategory.objects.filter(is_active=True)
        self.fields["category"].empty_label = _("Other")
        if self.instance.pk:
            self.fields["image"].required = False  # keep the current picture unless a new one is chosen
            pictures = [self.instance, *self.instance.photos.all()]
            self.initial["colours"] = ", ".join(p.colour for p in pictures).rstrip(", ")

    def clean_image(self):
        upload = self.cleaned_data.get("image")
        if isinstance(upload, UploadedFile):
            return process_image(upload, folder="products", max_px=1000)
        return upload

    def clean_colours(self):
        """One name per picture, in picture order; a gap keeps its place."""
        return [name.strip()[:30] for name in self.cleaned_data["colours"].split(",")]

    def clean_more(self):
        uploads = self.cleaned_data.get("more") or []
        room = MAX_PRODUCT_PICTURES - 1 - (self.instance.photos.count() if self.instance.pk else 0)  # the cover is one
        if len(uploads) > max(room, 0):
            raise ValidationError(
                _("A product can have %(max)d pictures. You can add %(room)d more here.") % {"max": MAX_PRODUCT_PICTURES, "room": max(room, 0)}
            )
        return [process_image(upload, folder="products", max_px=1000) for upload in uploads]

    def save_more(self, product):
        """Keep the extra pictures chosen in this Save, after the ones the product already has, then name the colours."""
        start = product.photos.count()
        for place, picture in enumerate(self.cleaned_data.get("more") or [], start):
            ProductPhoto.objects.create(product=product, image=picture, position=place)
        names = self.cleaned_data.get("colours") or []
        for n, picture in enumerate([product, *product.photos.all()]):
            name = names[n] if n < len(names) else ""
            if picture.colour != name:
                picture.colour = name
                picture.save(update_fields=["colour"])


class ServiceForm(forms.ModelForm):
    class Meta:
        model = BusinessService
        fields = ["title", "description"]
        labels = {"title": _("Service"), "description": _("Description (optional)")}
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}


class ReviewForm(forms.ModelForm):
    rating = forms.TypedChoiceField(
        label=_("Stars (optional)"), required=False, coerce=int, empty_value=None,
        choices=[("", "—")] + [(n, "★" * n + "☆" * (5 - n)) for n in range(5, 0, -1)],
    )

    class Meta:
        model = BusinessReview
        fields = ["author", "text", "rating"]
        labels = {"author": _("Customer name"), "text": _("What they said")}
        help_texts = {"text": _("Only add words your customer has agreed to share.")}
        widgets = {"text": forms.Textarea(attrs={"rows": 3})}
