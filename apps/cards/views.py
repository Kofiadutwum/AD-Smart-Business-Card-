"""Public card pages (Figures 5A and 5B)."""

import json
from types import SimpleNamespace

from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.core.emails import notify_admins, send_email, subject_text
from apps.core.models import SiteSettings
from apps.core.utils import rate_limited, visitor_hash

from . import marketplace, services
from .colors import palette
from .forms import EnquiryForm, LeadForm, ReportForm
from .models import BusinessEvent, CardEvent, initials_of, shop_accent
from django.utils.translation import gettext as _


def card_context(card, request=None, lead_form=None, **extra):
    eff = card.effective()
    page = services.business_page_for(card)
    context = {
        "card": card,
        "eff": eff,
        "pal": palette(eff["accent"], eff["card_colour"]),
        "card_url": card.public_url(),
        "business_url": page.get_absolute_url() if page else "",
        "vcf_url": card.get_absolute_url() + "/card.vcf" + _src_suffix(request),
        "qr_svg": services.qr_svg(card.public_url("qr"), scale=5),
        "lead_form": lead_form,
    }
    context.update(extra)
    return context


def _src_suffix(request):
    if request is None:
        return ""
    source = services.source_from(request)
    return f"?src={source}" if source != "link" else ""


def _lookup(request, slug, suffix="", prefix="c"):
    card, current = services.resolve_slug(slug)
    if card is None:
        return None, render(request, "cards/state.html", {"state": "missing"}, status=404)
    if card.is_unclaimed:
        # A pre-made card nobody has set up yet: the link leads to its set-up page, nothing else.
        if suffix or prefix != "c":
            return None, render(request, "cards/state.html", {"state": "missing"}, status=404)
        return None, redirect("cards:claim", slug=card.slug)
    if current:
        # URL-05: an old slug permanently redirects, keeping ?src= for analytics.
        query = request.META.get("QUERY_STRING")
        target = f"/{prefix}/{current}{suffix}" + (f"?{query}" if query else "")
        return None, redirect(target, permanent=True)
    return card, None


def _state_response(request, card):
    state = card.public_state()
    if state == card.STATE_LIVE:
        return None
    status = 410 if state == card.STATE_DELETED else 200
    return render(request, "cards/state.html", {"state": state, "card": card}, status=status)


def public_card(request, slug):
    card, response = _lookup(request, slug)
    if response:
        return response
    blocked = _state_response(request, card)
    if blocked:
        return blocked
    services.record(request, card, CardEvent.VIEW)
    lead_form = LeadForm(auto_id="lead_%s") if card.collect_leads and SiteSettings.load().leads_enabled else None
    return render(request, "cards/public.html", card_context(card, request, lead_form))


def vcf(request, slug):
    card, response = _lookup(request, slug, "/card.vcf")
    if response:
        return response
    if card.public_state() != card.STATE_LIVE:
        return _state_response(request, card)
    services.record(request, card, CardEvent.SAVE_CONTACT)
    payload = services.build_vcard(card, card.effective())
    return HttpResponse(
        payload,
        content_type="text/vcard; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{services.vcard_filename(card)}"',
            "Cache-Control": "no-store",
        },
    )


def qr(request, slug, fmt):
    """QR images for the public (and for the owner's downloads, SHR-03)."""
    if fmt not in ("png", "svg"):
        raise Http404
    card, response = _lookup(request, slug, f"/qr.{fmt}")
    if response:
        return response
    if card.public_state() == card.STATE_DELETED:
        return _state_response(request, card)
    url = card.public_url("qr")
    filename = f"{card.slug}-qr.{fmt}"
    disposition = "attachment" if request.GET.get("download") else "inline"
    if fmt == "svg":
        body = services.qr_svg(url, scale=10, light="#ffffff")
        content_type = "image/svg+xml"
    else:
        scale = request.GET.get("scale", "")
        body = services.qr_png(url, scale=min(int(scale), 40) if scale.isdigit() and int(scale) > 0 else 12)
        content_type = "image/png"
    return HttpResponse(
        body, content_type=content_type, headers={"Content-Disposition": f'{disposition}; filename="{filename}"'}
    )


@require_POST
def connect(request, slug):
    card, response = _lookup(request, slug)
    if response:
        return response
    if card.public_state() != card.STATE_LIVE or not (card.collect_leads and SiteSettings.load().leads_enabled):
        return redirect(card.get_absolute_url())
    first_name = card.full_name.split()[0]
    if request.POST.get("website_url"):  # honeypot
        messages.success(request, _("Thank you. %(name)s has your details.") % {"name": first_name})
        return redirect(card.get_absolute_url())
    form = LeadForm(request.POST, auto_id="lead_%s")
    if not form.is_valid():
        return render(
            request, "cards/public.html", card_context(card, request, form, open_lead_form=True), status=400
        )
    fingerprint = visitor_hash(request)
    if rate_limited(f"lead:{card.pk}:{fingerprint}", 3, 3600):
        messages.warning(request, _("You have already sent your details. Try again in an hour."))
        return redirect(card.get_absolute_url())
    lead = form.save(commit=False)
    lead.card = card
    lead.source = services.source_from(request)
    lead.visitor_hash = fingerprint
    lead.save()
    send_email(
        to=card.owner.email,
        subject=subject_text("%(name)s shared their details with you", name=lead.name),
        template="new_lead",
        context={"lead": lead, "card": card, "user": card.owner},
        user=card.owner,
        kind="new_lead",
    )
    messages.success(request, _("Thank you. %(name)s has your details.") % {"name": first_name})
    return redirect(card.get_absolute_url())


def business_context(page, form=None, **extra):
    """The owner's business page: the primary card's colours and contact details, the plan's product limit."""
    card = page.primary_card()
    eff = card.effective()
    page_url = page.public_url()
    # Products staff hid are gone for the public. Each shown one carries its "Buy" (WhatsApp) link: the card's
    # WhatsApp number, else a WhatsApp link the owner pasted, with the product and price already typed in.
    products = [p for p in page.products.select_related("category").prefetch_related("photos") if not p.is_hidden][: eff["plan"].max_products]
    target = marketplace.whatsapp_target(card)
    name = card.business_name or card.full_name
    named = {}  # the active categories these products use, for the filter chips
    for product in products:
        link = f"{page_url}?p={product.pk}"
        product.buy_url = marketplace.buy_url(target, marketplace.buy_text(name, product.title, product.price, link))
        product.options = []  # one button per size, each with its own price and order message
        for size, price in product.size_options():
            title = marketplace.sized(product.title, size)
            buy_url = marketplace.buy_url(target, marketplace.buy_text(name, title, price, link))
            product.options.append({"size": size, "price": price, "title": title, "buy_url": buy_url})
        colours = product.colour_choices()  # one named colour alone is nothing to choose between
        product.colours = [{**c, "note": _("Colour: %(colour)s") % {"colour": c["name"]}} for c in colours] if len(colours) > 1 else []
        category = product.category if product.category and product.category.is_active else None
        product.cat =category.slug if category else marketplace.OTHER
        product.search_text = f"{product.title} {product.description} {category.name if category else ''}"
        # The other pictures, for the arrows in the big view; empty (so no attribute) for a one-picture product.
        product.more = json.dumps([photo.image.url for photo in product.photos.all()]) if product.photos.all() else ""
        if category:
            named[category.slug] = category
    chips = [{"slug": c.slug, "name": c.name} for c in sorted(named.values(), key=lambda c: (c.position, c.name))]
    if chips and any(p.cat == marketplace.OTHER for p in products):
        chips.append({"slug": marketplace.OTHER, "name": ""})  # named in the template, so it is translated
    # The cart sends one message to the same chat as Buy, so it needs a chat link that can carry a typed message.
    cart_url = marketplace.buy_url(target, "")
    gallery = [SimpleNamespace(url=p.image.url, caption=p.caption, kind=p.kind) for p in page.pictures.all()]
    leader = (  # the section shows once the owner has written a name
        SimpleNamespace(
            name=page.leader_name, title=page.leader_title, bio=page.leader_bio, photo=page.leader_photo,
            initials=initials_of(page.leader_name),
        )
        if page.leader_name.strip() else None
    )
    context = {
        "cover": page.cover or None,
        "gallery": gallery,
        "has_kinds": len({g.kind for g in gallery}) > 1,  # kind chips only help when both kinds are there
        "leader": leader,
        "team": list(page.team.all()),
        "shop_cats": chips if len({p.cat for p in products}) > 1 else [],
        "cart_url": cart_url if "text=" in cart_url and products else "",
        "cart_intro": marketplace.cart_intro(name),
        "page": page,
        "preview": not page.is_on,  # only the owner gets here while the page is off
        "card": card,
        "eff": eff,
        "pal": palette(shop_accent(eff), eff["card_colour"]),
        "logo": eff["logo"] or card.avatar or None,  # the page never asks for a second logo
        "page_url": page_url,
        "card_url": card.public_url(),
        "products": products,
        "services": list(page.services.all()),
        "reviews": list(page.reviews.all()),
        "enquiry_form": form,
    }
    context.update(extra)
    return context


def _business(request, slug):
    """The live business page behind /b/<slug>, or the response to show instead."""
    card, response = _lookup(request, slug, prefix="b")
    if response:
        return None, response
    blocked = _state_response(request, card)
    if blocked:
        return None, blocked
    page = services.business_page_for(card, request.user)
    if page is None:
        return None, render(request, "cards/state.html", {"state": "missing"}, status=404)
    return page, None


def business(request, slug):
    page, response = _business(request, slug)
    if response:
        return response
    form = EnquiryForm(auto_id="enq_%s") if SiteSettings.load().leads_enabled else None
    context = business_context(page, form)
    if page.is_on:  # an owner previewing a page that is still off is not a visitor
        services.record_business(request, context["card"], page, BusinessEvent.VIEW)
        wanted = request.GET.get("p", "")  # arriving from the slider, the marketplace or a WhatsApp message
        product = next((p for p in context["products"] if wanted.isdigit() and p.pk == int(wanted)), None)
        if product:
            services.record_business(request, context["card"], page, BusinessEvent.PRODUCT, product)
            context["picked"] = product.pk
    return render(request, "cards/business_v2.html", context)


@require_POST
def enquire(request, slug):
    page, response = _business(request, slug)
    if response:
        return response
    if not SiteSettings.load().leads_enabled:
        return redirect(page.get_absolute_url())
    card = page.primary_card()
    name = card.business_name or card.full_name
    thanks = _("Thank you. %(name)s has your enquiry.") % {"name": name}
    if request.POST.get("website_url"):  # honeypot
        messages.success(request, thanks)
        return redirect(page.get_absolute_url())
    form = EnquiryForm(request.POST, auto_id="enq_%s")
    if not form.is_valid():
        return render(request, "cards/business_v2.html", business_context(page, form, open_enquiry=True), status=400)
    fingerprint = visitor_hash(request)
    if rate_limited(f"enquiry:{page.pk}:{fingerprint}", 3, 3600):
        messages.warning(request, _("You have already sent an enquiry. Try again in an hour."))
        return redirect(page.get_absolute_url())
    lead = form.save(commit=False)
    lead.card = card
    lead.source = "business"
    lead.visitor_hash = fingerprint
    lead.save()
    services.record_business(request, card, page, BusinessEvent.ENQUIRY)
    send_email(
        to=page.owner.email,
        subject=subject_text("New enquiry from %(name)s", name=lead.name),
        template="new_enquiry",
        context={"lead": lead, "card": card, "user": page.owner},
        user=page.owner,
        kind="new_enquiry",
    )
    messages.success(request, thanks)
    return redirect(page.get_absolute_url())


@csrf_exempt
@require_POST
def business_event(request, slug):
    """Beacon from a shop page or the marketplace: a product was opened, or "Buy" was tapped."""
    card, response = _lookup(request, slug, "/e", prefix="b")
    if card is None or card.public_state() != card.STATE_LIVE:
        return HttpResponse(status=204)
    page = services.business_page_for(card)  # no viewer: a page that is still off counts nothing
    try:
        data = json.loads(request.body or b"{}")
        product_id = int(data.get("product"))
    except (ValueError, TypeError, AttributeError):
        return HttpResponseBadRequest()
    kind = data.get("kind")
    if page is None or kind not in {BusinessEvent.PRODUCT, BusinessEvent.BUY}:
        return HttpResponse(status=204)
    product = page.products.filter(pk=product_id, is_hidden=False).first()
    if product and not rate_limited(f"bevt:{page.pk}:{visitor_hash(request)}", 120, 600):
        services.record_business(request, card, page, kind, product)
    return HttpResponse(status=204)


def report(request, slug):
    card, response = _lookup(request, slug, "/report")
    if response:
        return response
    form = ReportForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if rate_limited(f"report:{visitor_hash(request)}", 5, 3600):
            messages.error(request, _("You have sent several reports already. Try again later."))
            return redirect(card.get_absolute_url())
        report_obj = form.save(commit=False)
        report_obj.card = card
        report_obj.visitor_hash = visitor_hash(request)
        report_obj.save()
        notify_admins(
            f"Card reported: {card.slug}", "admin_card_report",
            {"report": report_obj, "card": card, "staff_url": settings.SITE_URL + "/staff/reports/"},
        )
        messages.success(request, _("Thank you. Our support team will review this card."))
        return redirect(card.get_absolute_url())
    return render(request, "cards/report.html", {"form": form, "card": card})


@csrf_exempt
@require_POST
def event(request, slug):
    """Click beacons from the public card (Section 11). No personal data."""
    card, response = _lookup(request, slug)
    if card is None or card.public_state() != card.STATE_LIVE:
        return HttpResponse(status=204)
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return HttpResponseBadRequest()
    kind = data.get("kind")
    allowed = {k for k, _ in CardEvent.KINDS} - {CardEvent.VIEW, CardEvent.SAVE_CONTACT}
    if kind not in allowed:
        return HttpResponse(status=204)
    source = data.get("src") if data.get("src") in {"link", "qr", "nfc"} else "link"
    if not rate_limited(f"evt:{card.pk}:{visitor_hash(request)}", 60, 600):
        services.record(request, card, kind, detail=str(data.get("detail", ""))[:32], source=source)
    return HttpResponse(status=204)
