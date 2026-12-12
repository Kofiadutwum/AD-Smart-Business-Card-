"""The sample card shown on the homepage, rendered by the real card template.

It is a working card: Call, WhatsApp and Email reach AD Graphics, and "Save
contact" downloads AD Graphics' details as a real .vcf.
"""

import base64
import io
from types import SimpleNamespace

from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.urls import reverse
from django.utils.translation import gettext as _

from apps.cards.colors import palette
from apps.cards.services import CRLF, _escape, _fold


def demo_card(site):
    card = SimpleNamespace(
        slug="kofi-adutwum",
        full_name="Kofi Adutwum",
        job_title=_("CEO"),
        business_name="AD Graphics",
        bio=_("Brand identity, print and digital design for businesses, churches, schools and events across Ghana."),
        # The AD logo sits in the profile circle.
        avatar=SimpleNamespace(url=static("brand/logo-192.webp")),
        avatar_is_logo=True,
        avatar_alt=_("AD Graphics logo"),
        initials="KA",
        whatsapp=site.support_whatsapp,
        email=site.support_email,
        website="",
        address="",
        ghana_post_gps="",
        latitude=None,
        longitude=None,
        hidden_fields=[],
    )
    effective = {
        "template": "classic",
        "button_style": "pill",
        "icon_layout": "list",
        "logo": None,
        "background": None,
        "phones": [SimpleNamespace(number=site.support_phone, label=_("Office"))],
        "social_links": [
            SimpleNamespace(
                url=site.instagram_link, platform="instagram", label="Instagram", brand_icon="instagram"
            ),
        ],
        "branding": "shown",
    }
    return {
        "card": card,
        "eff": effective,
        "pal": palette("#0048A9", "#0A0E9C"),
        "card_url": settings.SITE_URL + "/",
        "vcf_url": reverse("marketing:demo_vcf"),
        "demo": True,
    }


def company_demo(card):
    """The company card as the landing page's phone shows it: the real card, in sample mode (no tracking, no forms)."""
    from apps.cards.views import card_context

    return card_context(card) | {"demo": True, "lead_form": None, "qr_svg": None, "business_url": ""}


def demo_business(site, gallery):
    """AD Graphics' own business page, rendered by the real business-page template.

    The products are the studio's published gallery designs, so nothing is made up: no prices and no
    customer reviews are shown, because we would be inventing them.
    """
    context = demo_card(site)
    card, eff = context["card"], context["eff"]
    card.allow_indexing = False  # a sample, not a page for search engines
    eff["branding"] = "hidden"  # the page already sits inside our own site
    products = [
        SimpleNamespace(image=image.image, title=image.title, description=image.description, price="")
        for image in gallery[:4]
    ]
    services = [
        SimpleNamespace(title=_("Logos and brand identity"), description=_("A mark and a look your customers remember.")),
        SimpleNamespace(title=_("Flyers, posters and social media designs"), description=_("Ready for print and for your feed.")),
        SimpleNamespace(title=_("Printing and packaging"), description=_("T-shirts, packaging and printed materials.")),
        SimpleNamespace(title=_("Digital and NFC business cards"), description=_("Made, printed and tap-tested in our studio.")),
    ]
    context.update(
        {
            "page": SimpleNamespace(
                tagline=_("Design and print studio in Cape Coast"), about=card.bio, hours=""
            ),
            "preview": False,
            "logo": card.avatar,
            "page_url": settings.SITE_URL + reverse("marketing:demo_business"),
            "card_url": context["vcf_url"],  # "Contact card" saves AD Graphics' contact
            "products": products,
            "services": services,
            "reviews": [],
            "enquiry_form": None,
        }
    )
    return context


def demo_shop_redesign(site, gallery):
    """The redesigned shop page, for review: AD Graphics' sample shop plus a cover, gallery, leader, team and services.

    Pictures are the studio's own gallery designs and brand photos. Names, roles and prices are marked samples:
    nothing here is saved, and no real shop is changed.
    """
    context = demo_business(site, gallery)
    names = [(image.image.url, image.title) for image in gallery] + [
        (static("brand/hand-ad-card-900.webp"), _("A card in the hand")),
        (static("brand/hand-qr-card-900.webp"), _("Scan to open the card")),
        (static("brand/hero-1280.webp"), _("A card on a phone")),
        (static("brand/hero-phone-908.webp"), _("The page on a phone")),
    ]
    kinds = ["product", "event"]
    pictures = [
        SimpleNamespace(url=url, caption=caption, kind=kinds[n % 2], kind_label=_("Product") if n % 2 == 0 else _("Event"))
        for n, (url, caption) in enumerate(names)
    ]
    titles = [
        (_("Printed business cards"), "GHS 150", "print"),
        (_("Roll-up banner"), "GHS 320", "print"),
        (_("Branded mugs"), "GHS 45", "print"),
        (_("Logo and brand identity"), "GHS 500", "design"),
        (_("Flyer design"), "GHS 80", "design"),
        (_("NFC business card"), "GHS 120", "print"),
        (_("Social media pack"), "GHS 200", "design"),
        (_("Printed T-shirts"), "GHS 60", "print"),
    ]
    products = [
        SimpleNamespace(
            pk=n + 1, image=SimpleNamespace(url=pictures[n % len(pictures)].url), title=title, price=price,
            description=_("A short line about this product."), buy_url="#", cat=cat, search_text=title, more="",
        )
        for n, (title, price, cat) in enumerate(titles)
    ]
    context.update(
        {
            "review": True,
            "cover": SimpleNamespace(url=static("brand/hero-1920.webp")),
            "gallery": pictures,
            "has_kinds": True,
            "products": products,
            "shop_cats": [{"slug": "print", "name": _("Print")}, {"slug": "design", "name": _("Design")}],
            "leader": SimpleNamespace(
                name=context["card"].full_name, title=context["card"].job_title, initials="KA", photo=None,
                bio=_("A few lines from the founder about the business and what it stands for."),
            ),
            "team": [
                SimpleNamespace(name=_("Team member"), role=_("Role"), text=_("One line about them or their work."), initials="TM", photo=None)
                for _unused in range(3)
            ],
            "services": context["services"]
            + [
                SimpleNamespace(title=_("Branding for events"), description=_("Banners, programmes and badges for your day.")),
                SimpleNamespace(title=_("Delivery across Ghana"), description=_("Your order brought to your door.")),
            ],
            "reviews": sample_reviews(),
        }
    )
    return context


def sample_reviews():
    """Twelve clearly-marked placeholder customer comments, so the review page can show its two running rows.

    Nothing is made up about the business: the words are placeholders, never praise.
    """
    lines = [
        _("A short comment from a customer goes here."),
        _("A longer comment from a customer goes here. It can run to two or three lines, so the card grows a little taller."),
        _("One line from a customer."),
        _("A comment from a customer goes here, about what they bought or how it was to deal with the shop."),
        _("Short comment."),
        _("A medium comment from a customer goes here, about a product or the service they got."),
    ]
    order = [0, 1, 2, 3, 4, 5, 3, 0, 5, 2, 1, 4]  # mixes short and long comments in both rows
    ratings = [5, 5, 4, 5, 5, 4, 5, 5, 5, 4, 5, 5]
    return [
        SimpleNamespace(author=_("Customer name"), text=lines[i], rating=r, stars="★" * r + "☆" * (5 - r))
        for i, r in zip(order, ratings)
    ]


def _logo_photo_line():
    """The AD logo on white, as the contact photo."""
    try:
        from PIL import Image
    except ImportError:  # the contact still saves, just without the logo photo
        return None
    path = finders.find("brand/logo-192.png")
    if not path:
        return None
    logo = Image.open(path).convert("RGBA")
    canvas = Image.new("RGB", (240, 240), "white")
    logo.thumbnail((190, 190))
    canvas.paste(logo, ((240 - logo.width) // 2, (240 - logo.height) // 2), logo)
    out = io.BytesIO()
    canvas.save(out, format="JPEG", quality=85)
    return "PHOTO;ENCODING=b;TYPE=JPEG:" + base64.b64encode(out.getvalue()).decode("ascii")


def demo_vcard(site):
    lines = [
        "BEGIN:VCARD",
        "VERSION:3.0",
        "N:Adutwum;Kofi;;;",
        "FN:Kofi Adutwum",
        f"ORG:{_escape('AD Graphics')}",
        "TITLE:CEO",
        f"TEL;TYPE=WORK,VOICE:{_escape(site.support_phone)}",
        f"TEL;TYPE=CELL:{_escape(site.support_whatsapp)}",
        f"EMAIL;TYPE=INTERNET,WORK:{_escape(site.support_email)}",
        f"URL:{_escape(settings.SITE_URL)}",
        f"X-SOCIALPROFILE;TYPE=instagram:{_escape(site.instagram_link)}",
        "NOTE:AD Smart Business Cards · digital and NFC business cards by AD Graphics.",
    ]
    photo = _logo_photo_line()
    if photo:
        lines.append(photo)
    lines.append("END:VCARD")
    return CRLF.join(_fold(line) for line in lines) + CRLF
