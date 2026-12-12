"""Staff cards: each administrator's own card, and the company card whose two phones the landing page shows."""

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.forms import inlineformset_factory
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.billing.services import plan_for_limits
from apps.cards import services
from apps.cards.colors import palette
from apps.cards.models import (
    MAX_PICTURES, MAX_SERVICES, MAX_TEAM, BusinessPicture, BusinessProduct, BusinessService, BusinessTeamMember, Card,
    CardPhone, SocialLink,
)
from apps.core.fields import PhoneInput, PictureField
from apps.core.utils import normalise_phone, process_image
from apps.dashboard.forms import (
    BusinessPageForm, PhoneForm, PictureForm, ProductForm, ServiceForm, SocialLinkForm, TeamMemberForm,
)
from apps.dashboard.views import BUSINESS_PICTURE, BUSINESS_RELATION

from ..permissions import can, staff_required

PHONE_MAX = 5


class StaffCardForm(forms.ModelForm):
    """Only what the card shows: no plans, colours or layouts to choose."""

    avatar_upload = PictureField(label="Photo", required=False, help_text="JPG, PNG, HEIC, WebP and more. It is resized for fast loading.")
    logo_upload = PictureField(label="Logo", required=False, help_text="Shown in the top band of the card.")

    class Meta:
        model = Card
        fields = ["full_name", "job_title", "business_name", "bio", "whatsapp", "email", "allow_indexing"]
        labels = {
            "full_name": "Name", "job_title": "Position", "business_name": "Business name", "bio": "Short bio",
            "whatsapp": "WhatsApp number", "email": "Email address", "allow_indexing": "Let search engines show this card",
        }
        help_texts = {
            "bio": "Up to 300 characters.",
            "allow_indexing": "Off by default, so the card only reaches people you share it with.",
        }
        widgets = {
            "bio": forms.Textarea(attrs={"rows": 3, "maxlength": 300}),
            "whatsapp": PhoneInput(),
        }

    def __init__(self, *args, company=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not company:
            del self.fields["logo_upload"]

    def clean_whatsapp(self):
        value = self.cleaned_data.get("whatsapp")
        return normalise_phone(value) if value else ""

    def clean(self):
        cleaned = super().clean()
        for name, folder, size in (("avatar_upload", "avatars", 640), ("logo_upload", "logos", 400)):
            upload = cleaned.get(name)
            if upload:
                try:
                    cleaned[name] = process_image(upload, folder=folder, max_px=size)
                except ValidationError as exc:
                    self.add_error(name, exc)
        return cleaned

    def save(self, commit=True):
        card = super().save(commit=False)
        for upload, field in (("avatar_upload", "avatar"), ("logo_upload", "logo")):
            new_file = self.cleaned_data.get(upload)
            if new_file:
                old = getattr(card, field)
                if old:
                    old.delete(save=False)
                getattr(card, field).save(new_file.name, new_file, save=False)
        if commit:
            card.save()
        return card


class LandingPageForm(BusinessPageForm):
    """The company's business page is always on, so there is no switch."""

    class Meta(BusinessPageForm.Meta):
        fields = ["tagline", "about", "hours", "cover", "leader_name", "leader_title", "leader_bio", "leader_photo"]


def _phones(card, data=None):
    extra = 1 if card.phones.count() < PHONE_MAX else 0
    Phones = inlineformset_factory(
        Card, CardPhone, form=PhoneForm, extra=extra, max_num=PHONE_MAX, validate_max=True, can_delete=True,
    )
    return Phones(data, instance=card, prefix="phones")


def _may_edit(user, card):
    return can(user, "landing") if card.is_company else card.owner_id == user.pk


def _card_screen(request, card, company):
    """The card form, phone numbers and social links shared by both pages: (redirect or None, context)."""
    posted = request.POST.get("form") if request.method == "POST" else ""
    form = StaffCardForm(
        request.POST if posted == "card" else None, request.FILES if posted == "card" else None,
        instance=card, company=company,
    )
    phones = _phones(card, request.POST if posted == "card" else None)
    link_form = SocialLinkForm(request.POST if posted == "social" else None)
    if posted == "card":
        if form.is_valid() and phones.is_valid():
            form.save()
            phones.save()
            for position, phone in enumerate(card.phones.all()):
                if phone.position != position:
                    CardPhone.objects.filter(pk=phone.pk).update(position=position)
            messages.success(request, "Card saved.")
            return redirect(request.path), None
        messages.error(request, "Some details need fixing. Look for the messages in red.")
    elif posted == "social" and link_form.is_valid():
        link = link_form.save(commit=False)
        link.card, link.position = card, card.social_links.count()
        link.save()
        messages.success(request, f"{link.label} added.")
        return redirect(request.path), None
    return None, {
        "card": card, "form": form, "phones": phones, "link_form": link_form, "links": card.social_links.all(),
        "company": company, "preview": _preview(card),
    }


def _preview(card):
    eff = card.effective()
    return {"card": card, "eff": eff, "pal": palette(eff["accent"], eff["card_colour"]), "card_url": card.public_url(),
            "vcf_url": "#", "demo": True}


def _share(card):
    """What staff/_card_share.html needs: the link to send, the QR code and whether people can open it."""
    return {"link_url": card.public_url("link"), "qr_svg": services.qr_svg(card.public_url("qr"), scale=8),
            "is_live": card.is_live}


@staff_required()
def my_card(request):
    card = services.ensure_staff_card(request.user)
    response, context = _card_screen(request, card, company=False)
    return response or render(request, "staff/my_card.html", {**context, "share": _share(card)})


@staff_required("manage_admins")
def member_card(request, pk):
    """The main admin looks at a colleague's card and shares it. Only the colleague edits it."""
    member = get_object_or_404(User, pk=pk, is_staff=True)
    card = services.ensure_staff_card(member)
    return render(request, "staff/member_card.html", {
        "member": member, "card": card, "preview": _preview(card), "share": _share(card),
    })


@staff_required("landing")
def landing(request):
    card = services.ensure_company_card()
    if card is None:
        raise Http404
    page = card.owner.business_page
    if request.method == "POST" and request.POST.get("form") == "page":
        old_pictures = {name: getattr(page, name).name for name in ("cover", "leader_photo")}  # the form swaps them before we can look
        page_form = LandingPageForm(request.POST, request.FILES, instance=page)
        if page_form.is_valid():
            page_form.save()
            for name, old in old_pictures.items():  # a replaced or removed picture leaves no file behind
                if old and getattr(page, name).name != old:
                    page.cover.storage.delete(old)
            messages.success(request, "Business page saved.")
            return redirect("staff:landing")
    else:
        page_form = LandingPageForm(instance=page)
    response, context = _card_screen(request, card, company=True)
    if response:
        return response
    context.update(
        page=page, page_form=page_form, page_public_url=page.public_url(),
        sections=[
            (kind, getattr(page, BUSINESS_RELATION[kind]).all(), _landing_limit(card.owner, kind))
            for kind in LANDING_ITEMS
        ],
    )
    return render(request, "staff/landing.html", context)


LANDING_ITEMS = {
    "products": (BusinessProduct, ProductForm),
    "gallery": (BusinessPicture, PictureForm),
    "team": (BusinessTeamMember, TeamMemberForm),
    "services": (BusinessService, ServiceForm),
}


def _landing_limit(owner, kind):
    """How many of this kind the company page may hold; None means no limit."""
    return {
        "products": plan_for_limits(owner).max_products, "gallery": MAX_PICTURES, "team": MAX_TEAM, "services": MAX_SERVICES,
    }[kind]


def _company_page():
    card = services.ensure_company_card()
    if card is None:
        raise Http404
    return card.owner.business_page


@staff_required("landing")
def landing_item(request, kind, pk=None):
    if kind not in LANDING_ITEMS:
        raise Http404
    page = _company_page()
    model, form_class = LANDING_ITEMS[kind]
    item = get_object_or_404(model, pk=pk, page=page) if pk else None
    limit = _landing_limit(page.owner, kind)
    related = getattr(page, BUSINESS_RELATION[kind])
    if item is None and limit is not None and related.count() >= limit:  # no limit = unlimited
        messages.warning(request, f"You have used all {limit} places here. Remove one to add another.")
        return redirect("staff:landing")
    picture = BUSINESS_PICTURE.get(kind)  # the field that holds this kind's picture, if it has one
    old_picture = getattr(item, picture).name if picture and item else ""  # the form swaps it before we can look
    form = form_class(request.POST or None, request.FILES or None, instance=item)
    if request.method == "POST" and form.is_valid():
        saved = form.save(commit=False)
        saved.page = page
        if item is None:
            saved.position = related.count()
        saved.save()
        if old_picture and getattr(saved, picture).name != old_picture:
            getattr(saved, picture).storage.delete(old_picture)
        if kind == "products":
            form.save_more(saved)  # the extra pictures chosen in this Save
        messages.success(request, "Saved.")
        return redirect("staff:landing")
    title = ("Edit " if item else "Add a ") + {"gallery": "gallery picture", "team": "team member"}.get(kind, kind[:-1])
    return render(request, "staff/landing_item.html", {"form": form, "title": title, "kind": kind, "item": item})


@staff_required("landing")
@require_POST
def landing_item_delete(request, kind, pk):
    if kind not in LANDING_ITEMS:
        raise Http404
    item = get_object_or_404(LANDING_ITEMS[kind][0], pk=pk, page=_company_page())
    if kind == "products":
        for photo in item.photos.all():
            photo.image.delete(save=False)
    if kind in BUSINESS_PICTURE:
        getattr(item, BUSINESS_PICTURE[kind]).delete(save=False)  # the file goes with the row
    item.delete()
    messages.info(request, "Removed.")
    return redirect("staff:landing")


@staff_required()
@require_POST
def social_action(request, link_id, action):
    link = get_object_or_404(SocialLink, pk=link_id)
    card = link.card
    if not _may_edit(request.user, card):
        raise Http404
    if action == "delete":
        link.delete()
        messages.info(request, "Link removed.")
    elif action in ("up", "down"):
        ordered = list(card.social_links.all())
        index = ordered.index(link)
        swap = index - 1 if action == "up" else index + 1
        if 0 <= swap < len(ordered):
            ordered[index], ordered[swap] = ordered[swap], ordered[index]
            for position, item in enumerate(ordered):
                SocialLink.objects.filter(pk=item.pk).update(position=position)
    return redirect("staff:landing" if card.is_company else "staff:my_card")
