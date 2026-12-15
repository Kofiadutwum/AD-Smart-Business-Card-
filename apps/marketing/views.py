"""Public marketing pages (Section 26)."""

import hashlib
import json
import random
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.contrib.staticfiles import finders
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.translation import get_language, gettext
from django.views.decorators.http import require_POST
from django.views.decorators.clickjacking import xframe_options_sameorigin

from apps.accounts.decorators import customer_required
from apps.billing.fx import latest_rate
from apps.billing.services import TEAM_MAX_SEATS, active_plans
from apps.cards import marketplace
from apps.cards.services import business_page_for, company_card
from apps.cards.views import business_context
from apps.core import geo
from apps.core.models import SiteSettings
from apps.nfc import services as nfc
from apps.nfc.models import DeliveryZone

from .content import HOW_IT_WORKS, SHARING, faq
from .demo import company_demo, demo_business, demo_card, demo_vcard
from .forms import ReviewForm
from .models import GalleryImage, SiteReview

EXAMPLE_QUANTITIES = [1, 4, 5, 10, 20, 21, 30, 50]


def _pricing_context(request):
    tier_list = nfc.tiers(ghana=geo.in_ghana(request))
    examples = []
    for quantity in EXAMPLE_QUANTITIES:
        try:
            examples.append((quantity, nfc.cards_price(quantity, tier_list)))
        except ValueError:
            pass
    return {
        "plans": list(active_plans()),
        "team_max": TEAM_MAX_SEATS,
        "rate": latest_rate(),
        "tiers": tier_list,
        "tiers_json": nfc.tiers_json(tier_list),
        "nfc_examples": examples,
        "nfc_lowest_minor": min((t.unit_price_minor for t in tier_list), default=0),
        "zones": DeliveryZone.objects.filter(is_active=True),
    }


REVIEW_LANE_CARDS = 6  # a row needs about this many cards to be wider than any screen


def _review_lanes(reviews):
    """Two rows of customer words running in opposite directions (one row when there are few).

    Each row is repeated an even number of times so the loop never shows a gap.
    """
    rows = [reviews[0::2], reviews[1::2]] if len(reviews) >= 4 else [reviews]
    lanes = []
    for row in rows:
        copies = -(-REVIEW_LANE_CARDS // len(row))
        lanes.append({"items": row, "repeat": range(2 * copies), "seconds": len(row) * copies * 10})
    return lanes


def _company():
    """The company card when it exists and is live: the landing page's phones then show it, not the fixed sample."""
    card = company_card()
    return card if card and card.is_live else None


def home(request):
    site = SiteSettings.load()
    company = _company()
    context = _pricing_context(request)
    questions = faq(site, ghana=geo.in_ghana(request))
    gallery = list(GalleryImage.objects.filter(is_published=True))
    reviews = list(SiteReview.objects.filter(is_published=True)[:40])
    owner = request.user.is_authenticated and not request.user.is_staff
    my_review = SiteReview.objects.filter(user=request.user).first() if owner else None
    context.update(
        {
            "review_lanes": _review_lanes(reviews) if reviews else [],
            "review_form": ReviewForm(instance=my_review) if owner else None,
            "my_review": my_review,
            "gallery": gallery,
            "gallery_grid": random.sample(gallery, min(10, len(gallery))),  # a fresh ten on every visit
            "gallery_json": [
                {
                    "id": image.pk,
                    "title": image.title,
                    "image": image.image.url,
                    "imageAlt": image.alt_text or image.title,
                    "overlay": image.caption,
                    "focus": image.focus,
                }
                for image in gallery
            ],
            "how_it_works": HOW_IT_WORKS,
            "sharing": SHARING,
            "faq": questions[:4] + [q for q in questions[4:] if q.get("home")],
            "demo": company_demo(company) if company else demo_card(site),
            "market_slides": marketplace.slider(),
            "over_hero": True,
        }
    )
    return render(request, "marketing/home.html", context)


@customer_required
@require_POST
def review_submit(request):
    """A card owner writes (or rewrites) their review; staff read it before it shows on the landing page."""
    review = SiteReview.objects.filter(user=request.user).first()
    form = ReviewForm(request.POST, instance=review)
    if form.is_valid():
        review = form.save(commit=False)
        review.user = request.user
        name = request.user.display_name
        review.author = (gettext("A customer") if "@" in name else name)[:120]  # never show an email address
        review.is_published = False
        review.save()
        messages.success(request, gettext("Thank you. Your review will show on this page once our team has read it."))
    else:
        messages.error(request, gettext("Your review needs some words, up to 400 characters."))
    return redirect(f"{reverse('marketing:home')}#reviews")


SHOPS_PER_PAGE = 8


def shops(request):
    """The marketplace: every listed shop with its products, the busiest shops first, with search and categories."""
    data = marketplace.get_data()
    query = request.GET.get("q", "").strip()[:80]
    category = request.GET.get("c", "")[:70]
    found = marketplace.search(data["shops"], query, category)
    page = Paginator(found, SHOPS_PER_PAGE).get_page(request.GET.get("page"))
    context = {
        "page": page,
        "shops": [marketplace.with_buy_links(shop) for shop in page],
        "query": query,
        "category": category,
        "categories": data["categories"],
        "all_count": sum(len(shop["products"]) for shop in data["shops"]),
        "keep": urlencode({k: v for k, v in (("q", query), ("c", category)) if v}),
    }
    return render(request, "marketing/shops.html", context)


@xframe_options_sameorigin  # shown in a phone frame on the home page; the site otherwise refuses to be framed
def demo_business_page(request):
    company = _company()
    page = business_page_for(company) if company else None
    if page:
        return render(request, "cards/business.html", business_context(page, demo=True, preview=False))
    gallery = GalleryImage.objects.filter(is_published=True)
    return render(request, "cards/business.html", demo_business(SiteSettings.load(), list(gallery)) | {"demo": True})


def pricing(request):
    return render(request, "marketing/pricing.html", _pricing_context(request))


def nfc_cards(request):
    context = _pricing_context(request)
    context["faq"] = [item for item in faq(SiteSettings.load(), ghana=geo.in_ghana(request)) if "NFC" in item["q"] or "deliver" in item["q"].lower() or "cancel" in item["q"].lower()]
    return render(request, "marketing/nfc.html", context)


def faq_page(request):
    return render(request, "marketing/faq.html", {"faq": faq(SiteSettings.load(), ghana=geo.in_ghana(request))})


def legal(request, page):
    return render(request, f"marketing/legal_{page}.html", {"page": page})


SITEMAP_PAGES = ["marketing:home", "marketing:shops", "marketing:pricing", "marketing:nfc", "marketing:faq", "marketing:terms",
                 "marketing:privacy", "marketing:refunds"]
# Everything behind a sign-in, a payment or a staff login, which search engines have no use for.
ROBOTS_DISALLOW = ["/dashboard/", "/staff/", "/auth/", "/billing/", "/nfc/", "/internal/", "/prefs/"]


def robots_txt(request):
    lines = ["User-agent: *", *(f"Disallow: {path}" for path in ROBOTS_DISALLOW), "", f"Sitemap: {settings.SITE_URL}/sitemap.xml", ""]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


# --- the installable app (PWA) -------------------------------------------------
# The browser installs the site as an app from these three: the manifest says what
# the app is called and looks like, the service worker lets it open without a
# connection, and the offline page is what it shows then.


def manifest(request):
    icons = [
        {"src": static("brand/icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
        {"src": static("brand/icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
        {"src": static("brand/icon-maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
    ]
    data = {
        "id": "/",
        "name": settings.SITE_NAME,
        "short_name": "AD Smart",
        "description": gettext("Share your contact details by link, QR code or NFC tap."),
        "lang": get_language(),
        "start_url": "/dashboard/?source=app",  # owners land on their dashboard; anyone else is asked to log in
        "scope": "/",
        "display": "standalone",
        "background_color": "#1f1f1f",
        "theme_color": "#1f1f1f",
        "categories": ["business", "productivity"],
        "icons": icons,
    }
    return JsonResponse(data, content_type="application/manifest+json")


def offline(request):
    return render(request, "pwa/offline.html")


def touch_icon(request):
    """An iPhone asks for its home-screen icon at the site root as well as at the link in the page; answer both with the logo."""
    path = finders.find("brand/apple-touch-icon.png")
    if not path:
        raise Http404
    return FileResponse(open(path, "rb"), content_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


def service_worker(request):
    """Served from the site root so it can cover every page. The cache name changes whenever the
    offline page or a static file it keeps changes, so a deploy replaces the old cache by itself."""
    page = render_to_string("pwa/offline.html", request=request)
    keep = [static("brand/logo-96.webp")]
    version = hashlib.sha1((page + "".join(keep)).encode()).hexdigest()[:10]
    response = render(
        request,
        "pwa/sw.js",
        {"cache_name": f"adsmart-{version}", "keep_json": json.dumps(["/offline", *keep]), "debug": settings.DEBUG},
        content_type="application/javascript; charset=utf-8",
    )
    response["Cache-Control"] = "no-cache"  # the browser re-checks it on every visit, so updates arrive
    response["Service-Worker-Allowed"] = "/"
    return response


def sitemap_xml(request):
    urls = "".join(f"<url><loc>{settings.SITE_URL}{reverse(name)}</loc></url>" for name in SITEMAP_PAGES)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    return HttpResponse(xml, content_type="application/xml; charset=utf-8")


def demo_vcf(request):
    """'Save contact' on the homepage sample card: AD Graphics' real details."""
    return HttpResponse(
        demo_vcard(SiteSettings.load()),
        content_type="text/vcard; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="kofi-adutwum-ad-graphics.vcf"'},
    )
