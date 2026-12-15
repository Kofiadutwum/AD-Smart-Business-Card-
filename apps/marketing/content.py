"""Marketing copy that is data rather than layout: FAQ and the steps.

Figures in answers (grace days, revision rounds, prices) are filled in from
the live settings at render time, so they never drift from what the system
actually does. Every sentence is translated into the visitor's language.
"""

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.billing.services import active_plans
from apps.core.utils import format_ghs

HOW_IT_WORKS = [
    {
        "icon": "user-plus",
        "title": gettext_lazy("Create your account"),
        "text": gettext_lazy("Sign up with your email."),
    },
    {
        "icon": "square-pen",
        "title": gettext_lazy("Build and preview your card"),
        "text": gettext_lazy("Add your details and watch the preview update."),
    },
    {
        "icon": "credit-card",
        "title": gettext_lazy("Choose a yearly plan"),
        "text": gettext_lazy("Pay by Mobile Money or card."),
        # Visitors in Ghana pay once, so no "yearly".
        "title_once": gettext_lazy("Choose your plan"),
        "text_once": gettext_lazy("Pay once by Mobile Money or card."),
    },
    {
        "icon": "store",
        "title": gettext_lazy("Open your shop page"),
        "text": gettext_lazy("If your plan has a business page, add products with pictures, prices, sizes and colours, then switch it on."),
    },
    {
        "icon": "share-2",
        "title": gettext_lazy("Share it everywhere"),
        "text": gettext_lazy("Link, QR code or NFC card. Update it any time."),
        # In Ghana later changes are paid after the first year, so no "any time".
        "text_once": gettext_lazy("Link, QR code or NFC card."),
    },
]

SHARING = [
    {"icon": "link", "title": gettext_lazy("A link that never changes"), "text": gettext_lazy("Paste it anywhere. It always shows your latest details.")},
    {"icon": "qr-code", "title": gettext_lazy("A QR code for print"), "text": gettext_lazy("Download it as PNG or SVG for print.")},
    {"icon": "nfc", "title": gettext_lazy("An NFC card that taps"), "text": gettext_lazy("Tap it on a phone. No app needed.")},
    {"icon": "contact", "title": gettext_lazy("Save contact in one tap"), "text": gettext_lazy("Saved straight to their phone's contacts.")},
]


def _ghana_changes_answer(plans):
    """What changing details costs on a plan paid once: free for a year, then a payment per card."""
    single = next((p for p in plans if not p.is_team), None)
    team = next((p for p in plans if p.is_team), None)
    answer = _("Your link, QR code and NFC card never change. They always open your latest details, so there "
               "is nothing to reprint when you change job, number or photo.")
    if single:
        # shortcut: assumes every single-card plan has the same change price; word it per plan if they ever differ.
        answer += " " + _("Changes to your details, links and web address are free for 12 months. After that, a payment "
                          "of %(price)s opens 12 more months of changes to that card, and the card stays live as you "
                          "last saved it until you pay. Your business page is always free.") % {
            "price": format_ghs(single.update_price_minor)}
    if team:
        answer += " " + _("On a Business team the price is %(price)s for each card.") % {
            "price": format_ghs(team.update_price_minor)}
    return answer


def faq(site, plans=None, tiers=None, ghana=False):
    grace = site.grace_period_days
    rounds = site.free_revision_rounds
    plans = list(plans) if plans is not None else list(active_plans())
    if ghana:
        # Plans paid once never end, and changes are paid for after the first year.
        changes = {"q": _("What happens when I change my details?"), "a": _ghana_changes_answer(plans)}
        renewal = [{"q": _("Do I have to renew?"), "a": _("No. You pay once and your plan never ends.")}]
    else:
        changes = {
            "q": _("What happens when I change my details?"),
            "a": _("Your link, QR code and NFC card never change. They always open your latest details, so there "
                   "is nothing to reprint when you change job, number or photo."),
        }
        renewal = [
            {
                "q": _("How does renewal work?"),
                "a": _("Plans are yearly. We email you 30 days, 7 days and 1 day before your plan ends. Renew early and "
                       "the new year is added to the end of your current one, so you lose nothing. "
                       "If you miss the date your card keeps working for a %(grace)d-day grace period.") % {"grace": grace},
            },
            {
                "q": _("Does my plan renew automatically?"),
                "a": _("If you pay by card, yes. Your card is charged the same yearly price on the day your plan ends, we email you "
                       "about a week before and send a receipt after, and you can turn it off at any time in your dashboard. "
                       "Your plan then stays active until the end of the year you paid for. Mobile Money payments never renew by "
                       "themselves; we send you reminders instead."),
            },
            {
                "q": _("What if my plan runs out?"),
                "a": _("After the grace period your card shows a short 'card inactive' page instead of your details. "
                       "Renew at any time and the same link, QR code and NFC cards work again straight away."),
            },
        ]
    items = [
        {
            "q": _("How does an NFC card work?"),
            "a": _("Each card has a small chip programmed with the permanent link to your digital card. "
                   "When someone holds their phone near it, the phone opens your card in its browser. "
                   "Nothing is installed, and the chip needs no battery."),
        },
        {
            "q": _("Does it work on both iPhone and Android?"),
            "a": _("Yes. iPhone XS and newer read NFC tags automatically with the screen on. Most Android phones "
                   "read them when NFC is switched on in settings. If a phone cannot tap, the QR code on the card "
                   "opens the same page."),
        },
        changes,
        *renewal,
        {
            "q": _("I bought a ready-made card in a shop. How do I start?"),
            "a": _("Tap the card on your phone, or scan its QR code. Enter the PIN printed on the back, add your "
                   "details and create your account. Your first year is already paid for, and the link on the card "
                   "stays the same for good."),
        },
        {
            "q": _("How long does an NFC order take?"),
            "a": _("You receive a first design proof within 3 working days of payment, and "
                   "%(rounds)d rounds of changes are free. Printing and encoding take up to 5 working "
                   "days after you approve, then delivery or pickup.") % {"rounds": rounds},
        },
        {
            "q": _("Do you deliver outside Ghana?"),
            "a": _("Yes. We deliver anywhere in Ghana by courier, you can pick up from our office for free, and we "
                   "ship abroad. For orders outside Ghana you pay the international shipping and delivery fee for "
                   "your region at checkout; any import duties or taxes in your country are paid by the recipient. "
                   "You see the fee and the estimated time before you pay."),
        },
        {
            "q": _("Can I cancel an NFC order?"),
            "a": _("Before design work starts you get a full refund. After design starts and before printing, 50% of "
                   "the card price is refundable. Once printing starts an order cannot be cancelled. A card with a "
                   "faulty chip reported within 30 days is replaced free."),
        },
        {
            "q": _("Why are prices shown in other currencies?"),
            "a": _("Prices are shown in US dollars unless you choose another currency at the top of the page. The "
                   "figure is a guide for international customers, worked out from today's exchange rate. You are "
                   "always charged in Ghana cedis, and your bank may use its own rate."),
        },
        {
            "q": _("Which payment methods can I use?"),
            "a": _("MTN MoMo, Telecel Cash and AirtelTigo Money, plus Visa and Mastercard cards. Payments go through "
                   "Paystack's secure checkout; we never see your card or wallet details."),
        },
        {
            "q": _("What is a business page?"),
            "a": _("A page of your own for your business, linked from your card. It is your shop page: it shows your "
                   "products with pictures, prices, sizes and colours, as well as your services, your opening hours and "
                   "what your customers say. Visitors can send you an enquiry. You switch it on or off from your "
                   "dashboard."),
        },
        {
            "q": _("How do customers order from my shop page?"),
            "a": _("Each product has a Buy button and an Add button. Buy opens WhatsApp with a message to you that "
                   "names the product, its price and the size or colour chosen. Add collects several products and "
                   "sends them as one message. Customers press Send themselves, and you agree payment and delivery "
                   "with them directly, because AD Smart does not take payment for your products. Add your WhatsApp "
                   "number to your card to turn the buttons on."),
            "home": True,  # also shown on the landing page, after its first four
        },
        {
            "q": _("Can shoppers find my shop without my card?"),
            "a": _("Yes, if you leave your shop listed. Listed shops appear on the shops page, where visitors search "
                   "and browse by category, and popular products show in the shop window on the home page. You can "
                   "switch the listing off from your dashboard."),
            "home": True,
        },
    ]
    with_page = ", ".join(
        _("%(name)s (unlimited products)") % {"name": plan.name}
        if plan.max_products is None
        else _("%(name)s (up to %(count)d products)") % {"name": plan.name, "count": plan.max_products}
        for plan in plans
        if plan.allow_business_page
    )
    if with_page:
        items.append({"q": _("Which plans include a business page?"),
                      "a": _("A business page comes with %(plans)s.") % {"plans": with_page}})
    items.append({"q": _("Do my customers need an app or an account to see my business page?"),
                  "a": _("No. It is an ordinary web page. It opens from the button on your card, or from its own link, "
                         "on any phone.")})
    return items
