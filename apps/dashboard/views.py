"""The subscriber's dashboard (Section 10)."""

import csv
from collections import Counter, OrderedDict
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import logout
from django.core.exceptions import ValidationError
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import dateformat, timezone
from django.views.decorators.http import require_POST

from apps.accounts.decorators import customer_required
from apps.accounts.forms import AccountForm
from apps.billing import paystack
from apps.billing.models import Payment
from apps.billing.services import (
    activate_cards, card_limit, card_update_quote, checkout_url, create_payment, plan_for_card, plan_for_limits,
    processing_fee,
)
from apps.cards import marketplace
from apps.cards import services as card_services
from apps.cards.colors import palette
from apps.cards.models import (
    ACCENT_PRESETS, MAX_PICTURES, MAX_REVIEWS, MAX_SERVICES, MAX_TEAM, BusinessPage, BusinessPicture, BusinessProduct,
    BusinessReview, BusinessService, BusinessTeamMember, Card, CardEvent, CardPhone, CardUpdate, Lead, SocialLink,
)
from apps.core.emails import notify_admins, send_email, subject_text
from apps.core.models import AuditLog
from apps.nfc.models import NFCOrder

from . import updates
from .forms import (
    BusinessPageForm, NewCardForm, PictureForm, ProductForm, ReviewForm, ServiceForm, SlugForm, SocialLinkForm,
    TeamMemberForm,
)
from django.utils.translation import gettext as _, ngettext


def _cards(user):
    return user.cards.filter(deleted_at__isnull=True).order_by("created_at")


def _card(request, pk=None):
    cards = _cards(request.user)
    if pk is None:
        card = cards.first()
        if card is None:
            card = card_services.create_card(request.user, request.user.display_name or request.user.email.split("@")[0], email=request.user.email)
        return card
    card = cards.filter(pk=pk).first()
    if card is None:
        raise Http404
    return card


def _base(request, active, **extra):
    user = request.user
    subscription = user.subscription
    context = {
        "active": active,
        "subscription": subscription,
        "plan": plan_for_limits(user),
        "cards": list(_cards(user)),
    }
    context.update(extra)
    return context


# --------------------------------------------------------------------------
# Overview
# --------------------------------------------------------------------------


@customer_required
def home(request):
    user = request.user
    cards = list(_cards(user))
    if not cards:
        return redirect("dashboard:editor")
    card = cards[0]
    since = timezone.now() - timedelta(days=30)
    events = CardEvent.objects.filter(card__in=cards, occurred_at__gte=since)
    counts = Counter(events.values_list("kind", flat=True))
    series = _daily(events.filter(kind=CardEvent.VIEW), 30)
    return render(
        request,
        "dashboard/home.html",
        _base(
            request,
            "home",
            card=card,
            views_30=counts.get(CardEvent.VIEW, 0),
            saves_30=counts.get(CardEvent.SAVE_CONTACT, 0),
            clicks_30=sum(v for k, v in counts.items() if k not in (CardEvent.VIEW, CardEvent.SAVE_CONTACT)),
            series=series,
            series_max=max(series.values()) if series else 0,
            unread_leads=Lead.objects.filter(card__in=cards, is_read=False).count(),
            open_orders=user.nfc_orders.exclude(status__in=[NFCOrder.DELIVERED, NFCOrder.CANCELLED, NFCOrder.REFUNDED]),
            qr_svg=card_services.qr_svg(card.public_url("qr"), scale=4, css_class="qr-mini"),
        ),
    )


def _daily(queryset, days):
    start = timezone.localdate() - timedelta(days=days - 1)
    buckets = OrderedDict((start + timedelta(days=i), 0) for i in range(days))
    for when in queryset.values_list("occurred_at", flat=True):
        day = timezone.localtime(when).date()
        if day in buckets:
            buckets[day] += 1
    return buckets


# --------------------------------------------------------------------------
# Card editor with live preview (Section 25)
# --------------------------------------------------------------------------


@customer_required
def editor(request, pk=None):
    card = _card(request, pk)
    form, phones = updates.editor_forms(card, request.POST or None, request.FILES or None)
    if request.method == "POST":
        if form.is_valid() and phones.is_valid():
            if card.edit_locked:
                # A pay-when-you-update card: keep this Save until the Update Price is paid.
                updates.hold(card, request.POST, request.FILES)
                return redirect("dashboard:unlock_updates", pk=card.pk)
            updates.save_editor(card, form, phones)
            messages.success(request, "Card saved." + ("" if card.activated_at else " Preview it, then choose a plan to make it live."))
            return redirect(request.path)
        messages.error(request, _("Some details need fixing. Look for the messages in red."))
    eff = card.effective()
    return render(
        request,
        "dashboard/editor.html",
        _base(
            request,
            "editor",
            card=card,
            form=form,
            phones=phones,
            slug_form=SlugForm(initial={"slug": card.slug}),
            preview={
                "card": card,
                "eff": eff,
                "pal": palette(eff["accent"], eff["card_colour"]),
                "card_url": card.public_url(),
                "vcf_url": "#",
                "demo": True,
            },
            presets=ACCENT_PRESETS,
            is_draft=card.activated_at is None,
            held_update=CardUpdate.objects.filter(card=card).first() if card.edit_locked else None,
        ),
    )


def _pay_first(card):
    """Small screens never hold changes: a locked pay-when-you-update card goes to pay first."""
    if card.edit_locked:
        return redirect("dashboard:unlock_updates", pk=card.pk)
    return None


@customer_required
def unlock_updates(request, pk):
    """Pay the Update Price: changes to this card are then open for 12 months."""
    card = _card(request, pk)
    if not card.edit_locked:
        return redirect("dashboard:editor_card", pk=card.pk)
    quote = card_update_quote(card)
    fee = processing_fee(quote["total_minor"])
    # The card paid with last time is charged after a confirm, unless the owner picks "pay another way".
    can_charge = card.pays_automatically and not card.update_card_expired
    action = request.POST.get("action") or ""
    if request.method == "POST" and action == "confirm" and can_charge:
        payment = updates.charge_kept_card(card)
        if payment.status != Payment.FAILED:
            return redirect("billing:result", reference=payment.reference)
        messages.error(
            request,
            _("Your card (%(card)s) was declined. You have not been charged. You can pay another way below.")
            % {"card": card.update_card_label},
        )
        return redirect(f"{request.path}?other=1")
    if request.method == "POST":
        method = "momo" if action == "pay_momo" else "card"  # the small "Don't have a card?" button
        if not request.POST.get("accept_policy"):
            messages.error(request, _("Please tick the box to accept the Terms and Refund Policy before paying."))
        else:
            payment = create_payment(
                user=request.user, purpose=Payment.PURPOSE_CARD_UPDATE, quote=quote, months=updates.UNLOCK_MONTHS,
                card=card, set_up_auto_renew=method == "card",
            )
            try:
                return redirect(checkout_url(payment, request, method=method))
            except paystack.PaymentError as exc:
                Payment.objects.filter(pk=payment.pk).update(status=Payment.FAILED)
                messages.error(request, _("%(reason)s You have not been charged.") % {"reason": exc})
    return render(
        request, "dashboard/unlock_updates.html",
        _base(
            request, "editor", card=card, quote=quote, fee=fee, total=quote["total_minor"] + fee,
            held_update=CardUpdate.objects.filter(card=card).first(),
            confirm_kept_card=can_charge and not request.GET.get("other"),
        ),
    )


@customer_required
@require_POST
def discard_update(request, pk):
    card = _card(request, pk)
    updates.discard(card)
    messages.info(request, _("The changes that were waiting have been thrown away."))
    return redirect("dashboard:editor_card", pk=card.pk)


@customer_required
@require_POST
def change_slug(request, pk):
    card = _card(request, pk)
    if blocked := _pay_first(card):
        return blocked
    form = SlugForm(request.POST)
    if form.is_valid():
        try:
            old = card.slug
            card_services.change_slug(card, form.cleaned_data["slug"])
            AuditLog.record(request.user, "slug_changed", card, old=old, new=card.slug)
            messages.success(request, _("Your link is now /c/%(slug)s. The old link redirects here.") % {"slug": card.slug})
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
    else:
        messages.error(request, _("Enter a link between 3 and 40 characters."))
    return redirect("dashboard:editor_card", pk=card.pk)


# --------------------------------------------------------------------------
# Social links
# --------------------------------------------------------------------------


@customer_required
def links(request, pk=None):
    card = _card(request, pk)
    if blocked := _pay_first(card):
        return blocked
    plan = plan_for_card(card)
    form = SocialLinkForm(request.POST or None)
    count = card.social_links.count()
    limit = plan.max_social_links
    if request.method == "POST" and form.is_valid():
        if limit is not None and count >= limit:
            messages.warning(request, _("The %(plan)s plan includes %(limit)s social links. Upgrade for unlimited links.") % {"plan": plan.name, "limit": limit})
        else:
            link = form.save(commit=False)
            link.card = card
            link.position = count
            link.save()
            messages.success(request, _("%(label)s added.") % {"label": link.label})
        return redirect(request.path)
    return render(
        request,
        "dashboard/links.html",
        _base(request, "links", card=card, form=form, links=card.social_links.all(), limit=limit, used=count),
    )


@customer_required
@require_POST
def link_action(request, link_id, action):
    link = get_object_or_404(SocialLink, pk=link_id, card__owner=request.user)
    card = link.card
    if blocked := _pay_first(card):
        return blocked
    if action == "delete":
        link.delete()
        messages.info(request, _("Link removed."))
    elif action in ("up", "down"):
        ordered = list(card.social_links.all())
        index = ordered.index(link)
        swap = index - 1 if action == "up" else index + 1
        if 0 <= swap < len(ordered):
            ordered[index], ordered[swap] = ordered[swap], ordered[index]
            for position, item in enumerate(ordered):
                SocialLink.objects.filter(pk=item.pk).update(position=position)
    return redirect("dashboard:links_card", pk=card.pk)


# --------------------------------------------------------------------------
# Share
# --------------------------------------------------------------------------


@customer_required
def share(request, pk=None):
    card = _card(request, pk)
    return render(
        request,
        "dashboard/share.html",
        _base(
            request,
            "share",
            card=card,
            card_url=card.public_url(),
            link_url=card.public_url("link"),
            qr_svg=card_services.qr_svg(card.public_url("qr"), scale=8),
            is_live=card.is_live,
            state=card.public_state(),
        ),
    )


# --------------------------------------------------------------------------
# Analytics (Section 11, plan-aware)
# --------------------------------------------------------------------------

PERIODS = {"7": 7, "30": 30, "90": 90, "365": 365}


@customer_required
def analytics(request, pk=None):
    card = _card(request, pk)
    plan = plan_for_card(card)
    period = request.GET.get("days", "30")
    days = PERIODS.get(period, 30)
    since = timezone.now() - timedelta(days=days)
    events = card.events.filter(occurred_at__gte=since)
    total_views = card.events.filter(kind=CardEvent.VIEW).count()
    context = _base(request, "analytics", card=card, total_views=total_views, days=days, period=str(days))
    if plan.full_analytics:
        by_kind = dict(events.values_list("kind").annotate(n=Count("id")))
        views = events.filter(kind=CardEvent.VIEW)
        by_source = dict(views.values_list("source").annotate(n=Count("id")))
        if days <= 90:
            series = _daily(views, days)
            labels = [dateformat.format(d, _("d M")) for d in series]
        else:
            series = OrderedDict()
            for when in views.values_list("occurred_at", flat=True):
                key = dateformat.format(timezone.localtime(when), _("M Y"))
                series[key] = series.get(key, 0) + 1
            labels = list(series.keys())
        socials = dict(
            events.filter(kind=CardEvent.SOCIAL).values_list("detail").annotate(n=Count("id")).order_by("-n")[:8]
        )
        context.update(
            {
                "full": True,
                "views": by_kind.get(CardEvent.VIEW, 0),
                "unique": views.exclude(visitor_hash="").values("visitor_hash").distinct().count(),
                "saves": by_kind.get(CardEvent.SAVE_CONTACT, 0),
                "sources": [
                    (_("QR code scans"), by_source.get("qr", 0), "qr-code"),
                    (_("NFC taps"), by_source.get("nfc", 0), "nfc"),
                    (_("Direct link"), by_source.get("link", 0), "link"),
                ],
                "clicks": [
                    (label, by_kind.get(kind, 0))
                    for kind, label in CardEvent.KINDS
                    if kind not in (CardEvent.VIEW,)
                ],
                "series": list(zip(labels, series.values())),
                "series_max": max(series.values()) if series else 0,
                "socials": socials,
            }
        )
    return render(request, "dashboard/analytics.html", context)


# --------------------------------------------------------------------------
# Leads
# --------------------------------------------------------------------------


@customer_required
def leads(request):
    cards = list(_cards(request.user))
    rows = Lead.objects.filter(card__in=cards).select_related("card")
    unread = list(rows.filter(is_read=False).values_list("pk", flat=True))
    response = render(request, "dashboard/leads.html", _base(request, "leads", leads=rows, unread=set(unread)))
    if unread:
        Lead.objects.filter(pk__in=unread).update(is_read=True)
    return response


@customer_required
def leads_csv(request):
    rows = Lead.objects.filter(card__owner=request.user).select_related("card")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="contacts.csv"'
    response.write("﻿")  # so Excel opens UTF-8 names correctly
    writer = csv.writer(response)
    writer.writerow([_("Date"), _("Name"), _("Phone"), _("Email"), _("Company"), _("Message"), _("Came via"), _("Card")])
    for lead in rows:
        writer.writerow([
            timezone.localtime(lead.created_at).strftime("%Y-%m-%d %H:%M"), lead.name, lead.phone, lead.email,
            lead.organisation, (lead.note or "").replace("\n", " "), lead.source, lead.card.slug,
        ])
    return response


@customer_required
@require_POST
def lead_delete(request, pk):
    get_object_or_404(Lead, pk=pk, card__owner=request.user).delete()
    messages.info(request, _("Contact removed."))
    return redirect("dashboard:leads")


# --------------------------------------------------------------------------
# Several cards (Business plan) and choosing which stay live (PLN-02)
# --------------------------------------------------------------------------


@customer_required
def cards_list(request):
    """Team cards. Only live cards count against the people paid for, so when
    someone leaves, switching their card off (or deleting it) makes room for a
    card for the person who replaces them."""
    user = request.user
    limit = card_limit(user)
    form = NewCardForm(request.POST or None)
    cards = list(_cards(user))
    enabled = [c for c in cards if c.is_enabled and not c.is_update_card]  # pay-when-you-update cards use no place
    if request.method == "POST" and form.is_valid():
        if len(enabled) >= limit:
            messages.warning(
                request,
                ngettext(
                    "All %(limit)d place on your plan is in use. Switch off or delete a card you no longer need, or add people to your plan.",
                    "All %(limit)d places on your plan are in use. Switch off or delete a card you no longer need, or add people to your plan.",
                    limit,
                ) % {"limit": limit},
            )
        else:
            card = card_services.create_card(user, form.cleaned_data["full_name"], job_title=form.cleaned_data["job_title"])
            messages.success(request, _("New card created. Fill in the details."))
            return redirect("dashboard:editor_card", pk=card.pk)
    return render(
        request, "dashboard/cards.html",
        _base(request, "cards", form=form, limit=limit, enabled_count=len(enabled), over_limit=len(enabled) > limit),
    )


@customer_required
@require_POST
def card_toggle(request, pk):
    card = _card(request, pk)
    enabled = _cards(request.user).filter(is_enabled=True, update_plan__isnull=True).count()
    if not card.is_enabled and not card.is_update_card and enabled >= card_limit(request.user):
        messages.warning(request, _("Switch another card off first, or add people to your plan."))
    else:
        card.is_enabled = not card.is_enabled
        card.save(update_fields=["is_enabled"])
        messages.success(
            request,
            (_("%(name)s is now live.") if card.is_enabled else _("%(name)s is now switched off.")) % {"name": card.full_name},
        )
    return redirect("dashboard:cards")


@customer_required
@require_POST
def card_delete(request, pk):
    card = _card(request, pk)
    if _cards(request.user).count() <= 1:
        messages.error(request, _("You need at least one card. Edit this one instead."))
        return redirect("dashboard:cards")
    card_services.retire_card(card)
    AuditLog.record(request.user, "card_deleted_by_owner", card)
    messages.info(request, _("%(name)s's card was deleted. Its link will show that the card no longer exists.") % {"name": card.full_name})
    return redirect("dashboard:cards")


# --------------------------------------------------------------------------
# Business page (Professional and Business plans)
# --------------------------------------------------------------------------

# What can be added to the page: the model, its form, and how many the plan allows.
BUSINESS_ITEMS = {
    "products": (BusinessProduct, ProductForm, lambda plan: plan.max_products),
    "gallery": (BusinessPicture, PictureForm, lambda plan: MAX_PICTURES),
    "team": (BusinessTeamMember, TeamMemberForm, lambda plan: MAX_TEAM),
    "services": (BusinessService, ServiceForm, lambda plan: MAX_SERVICES),
    "reviews": (BusinessReview, ReviewForm, lambda plan: MAX_REVIEWS),
}
# The page's own relation for each kind (the model's related_name), and the field that holds its picture.
BUSINESS_RELATION = {"products": "products", "gallery": "pictures", "team": "team", "services": "services", "reviews": "reviews"}
BUSINESS_PICTURE = {"products": "image", "gallery": "image", "team": "photo"}


def _business_page(request):
    """The owner's business page, or None when their plan does not include one."""
    card = _card(request)  # the page borrows the first card's link, colours and contact details
    if not plan_for_card(card).allow_business_page:
        return None
    return BusinessPage.objects.get_or_create(owner=request.user)[0]


@customer_required
def business(request):
    page = _business_page(request)
    if page is None:
        return render(request, "dashboard/business.html", _base(request, "business", locked=True))
    plan = plan_for_card(_card(request))
    old_pictures = {name: getattr(page, name).name for name in ("cover", "leader_photo")}  # the form swaps them before we can look
    form = BusinessPageForm(request.POST or None, request.FILES or None, instance=page)
    if request.method == "POST" and form.is_valid():
        form.save()
        for name, old in old_pictures.items():  # a replaced or removed picture leaves no file behind
            if old and getattr(page, name).name != old:
                page.cover.storage.delete(old)
        messages.success(request, _("Business page saved."))
        return redirect("dashboard:business")
    stats = marketplace.shop_stats(page)  # the last 30 days, shown next to each product
    products = list(page.products.all())
    for product in products:
        seen = stats["products"].get(product.pk, {})
        product.views, product.buys = seen.get("product", 0), seen.get("buy", 0)
    return render(
        request,
        "dashboard/business.html",
        _base(
            request,
            "business",
            page=page,
            form=form,
            page_url=page.public_url(),
            totals=stats["totals"],
            sections=[
                ("products", products, plan.max_products),
                ("gallery", page.pictures.all(), MAX_PICTURES),
                ("team", page.team.all(), MAX_TEAM),
                ("services", page.services.all(), MAX_SERVICES),
                ("reviews", page.reviews.all(), MAX_REVIEWS),
            ],
        ),
    )


@customer_required
def business_item(request, kind, pk=None):
    page = _business_page(request)
    if page is None or kind not in BUSINESS_ITEMS:
        raise Http404
    model, form_class, limit_for = BUSINESS_ITEMS[kind]
    item = get_object_or_404(model, pk=pk, page=page) if pk else None
    limit = limit_for(plan_for_card(_card(request)))
    related = getattr(page, BUSINESS_RELATION[kind])
    if item is None and limit is not None and related.count() >= limit:  # no limit = unlimited
        messages.warning(request, _("You have used all %(limit)d places here. Remove one to add another.") % {"limit": limit})
        return redirect("dashboard:business")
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
            form.save_more(saved)
        messages.success(request, _("Saved."))
        return redirect("dashboard:business")
    titles = {
        "products": (_("Add a product"), _("Edit product")),
        "gallery": (_("Add a gallery picture"), _("Edit gallery picture")),
        "team": (_("Add a team member"), _("Edit team member")),
        "services": (_("Add a service"), _("Edit service")),
        "reviews": (_("Add a customer review"), _("Edit customer review")),
    }
    return render(
        request,
        "dashboard/business_item.html",
        _base(request, "business", form=form, kind=kind, item=item, title=titles[kind][1 if item else 0]),
    )


@customer_required
@require_POST
def business_item_delete(request, kind, pk):
    page = _business_page(request)
    if page is None or kind not in BUSINESS_ITEMS:
        raise Http404
    item = get_object_or_404(BUSINESS_ITEMS[kind][0], pk=pk, page=page)
    if kind == "products":
        for photo in item.photos.all():
            photo.image.delete(save=False)
    if kind in BUSINESS_PICTURE:
        getattr(item, BUSINESS_PICTURE[kind]).delete(save=False)  # the file goes with the row
    item.delete()
    messages.info(request, _("Removed."))
    return redirect("dashboard:business")


@customer_required
@require_POST
def product_picture(request, pk, which, action):
    """Make one of a product's pictures the cover, or remove it. ``which`` is "cover" or an extra picture's id."""
    page = _business_page(request)
    if page is None:
        raise Http404
    product = get_object_or_404(BusinessProduct, pk=pk, page=page)
    if which == "cover":
        photo = product.photos.first()
        if action != "remove" or photo is None:
            raise Http404
        product.image.delete(save=False)  # the first extra picture steps up to be the cover
        product.image = photo.image.name
        product.colour = photo.colour  # a colour name stays with its picture
        product.save(update_fields=["image", "colour"])
        photo.delete()  # the row only: its file is the cover now
    else:
        photo = get_object_or_404(product.photos, pk=which if which.isdigit() else 0)
        if action == "remove":
            photo.image.delete(save=False)
            photo.delete()
        elif action == "cover":
            product.image.name, photo.image.name = photo.image.name, product.image.name
            product.colour, photo.colour = photo.colour, product.colour
            product.save(update_fields=["image", "colour"])
            photo.save(update_fields=["image", "colour"])
        else:
            raise Http404
    messages.success(request, _("Saved."))
    return redirect("dashboard:business_edit", "products", pk)


# --------------------------------------------------------------------------
# NFC orders and account
# --------------------------------------------------------------------------


@customer_required
def nfc_orders(request):
    orders = request.user.nfc_orders.prefetch_related("items__card").order_by("-created_at")
    return render(request, "dashboard/nfc_orders.html", _base(request, "nfc", orders=orders))


@customer_required
def settings_view(request):
    form = AccountForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Account details saved."))
        return redirect("dashboard:settings")
    return render(request, "dashboard/settings.html", _base(request, "settings", form=form))


@customer_required
@require_POST
def request_deletion(request):
    """PRV-04: personal data is removed within 30 days; slugs are retired."""
    user = request.user
    if request.POST.get("confirm_email", "").strip().lower() != user.email.lower():
        messages.error(request, _("Type your email address exactly to confirm."))
        return redirect("dashboard:settings")
    user.deletion_requested_at = timezone.now()
    user.save(update_fields=["deletion_requested_at"])
    for card in _cards(user):
        card.is_published = False
        card.save(update_fields=["is_published"])
    AuditLog.record(user, "deletion_requested", user)
    send_email(to=user.email, subject=subject_text("We received your account deletion request"), template="deletion_requested",
               context={"user": user}, user=user, kind="deletion_requested")
    notify_admins(f"Account deletion requested: {user.email}", "admin_deletion_requested", {"user_obj": user})
    logout(request)
    messages.info(request, _("Your deletion request is recorded. Your data will be removed within 30 days."))
    return redirect("marketing:home")
