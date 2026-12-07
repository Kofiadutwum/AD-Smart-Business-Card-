"""End-to-end flows: sign-up, recovery, payments, webhooks, NFC orders, staff access, daily jobs."""

import hashlib
import hmac
import json
import re
from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from apps.accounts.forms import AccountForm
from apps.accounts.models import OneTimeCode, User
from apps.billing import services as billing
from apps.billing.models import Payment, Subscription
from apps.core.models import AuditLog, EmailLog
from apps.nfc import services as nfc
from apps.nfc.models import DeliveryZone, NFCOrder

from .helpers import BaseTest


class AccountFlowTests(BaseTest):
    def test_register_then_build(self):
        """AC-01 / Figure 2A: no confirmation email; the new customer goes straight to building the card."""
        response = self.client.post("/auth/register", {
            "full_name": "Efua Owusu", "email": "efua@example.com", "phone": "024 412 3456",
            "password": "Card-maker-2026", "accept_terms": "on",
        })
        self.assertRedirects(response, "/dashboard/card/", fetch_redirect_response=False)
        user = User.objects.get(email="efua@example.com")
        self.assertEqual(user.phone, "+233244123456")
        self.assertEqual(user.cards.get().slug, "efua-owusu")
        self.assertEqual(self.client.get("/dashboard/").status_code, 200)
        self.assertEqual([m.subject for m in mail.outbox], ["Welcome to AD Smart Business Cards"])

    def test_one_mobile_number_serves_five_accounts_and_no_more(self):
        for n in range(4):
            self.make_user(email=f"family{n}@example.com", phone="+233244123456")

        def register(email):
            self.client.logout()
            return self.client.post("/auth/register", {
                "full_name": "Efua Owusu", "email": email, "phone": "024 412 3456",
                "password": "Card-maker-2026", "accept_terms": "on",
            })

        self.assertEqual(register("fifth@example.com").status_code, 302)
        self.assertContains(register("sixth@example.com"), "already on 5 accounts")
        self.assertEqual(User.objects.filter(phone="+233244123456").count(), 5)
        # One of the five may still save their own details with that number.
        fifth = User.objects.get(email="fifth@example.com")
        self.assertTrue(AccountForm({"full_name": "Efua", "phone": "0244123456"}, instance=fifth).is_valid())

    def test_password_boxes_have_a_show_password_button(self):
        for url in ("/auth/login", "/auth/register", "/staff/login"):
            self.assertContains(self.client.get(url), 'aria-label="Show password"')

    def test_old_confirmation_links_land_on_the_dashboard(self):
        for path in ("/auth/verify", "/auth/verify/some-old-token"):
            self.assertRedirects(self.client.get(path), "/dashboard/", fetch_redirect_response=False)

    @override_settings(GOOGLE_CLIENT_ID="test-client", GOOGLE_CLIENT_SECRET="test-secret")
    def test_register_page_offers_google(self):
        response = self.client.get("/auth/register")
        self.assertContains(response, "Sign up with Google")
        self.assertContains(response, 'href="/auth/google"')

    def test_register_page_hides_google_without_keys(self):
        self.assertNotContains(self.client.get("/auth/register"), "Sign up with Google")

    @override_settings(GOOGLE_CLIENT_ID="test-client", GOOGLE_CLIENT_SECRET="test-secret")
    def test_sign_up_with_google(self):
        """A new Google user gets an account, a card and a welcome email, then adds a phone."""
        start = self.client.get("/auth/google")
        self.assertIn("accounts.google.com", start["Location"])
        state = self.client.session["google_state"]
        profile = {"sub": "google-123", "email": "abena@example.com", "name": "Abena Mensah"}
        with mock.patch("apps.accounts.services.google_user_from_code", return_value=(profile, None)):
            response = self.client.get(f"/auth/google/callback?state={state}&code=abc")
        self.assertRedirects(response, "/dashboard/settings/", fetch_redirect_response=False)
        user = User.objects.get(email="abena@example.com")
        self.assertEqual(user.google_sub, "google-123")
        self.assertIsNotNone(user.accepted_terms_at)
        self.assertEqual(user.cards.get().slug, "abena-mensah")
        self.assertTrue(any("Welcome" in m.subject for m in mail.outbox))
        # Signing in with Google again finds the same account.
        self.client.logout()
        self.client.get("/auth/google")
        state = self.client.session["google_state"]
        with mock.patch("apps.accounts.services.google_user_from_code", return_value=(profile, None)):
            self.client.get(f"/auth/google/callback?state={state}&code=def")
        self.assertEqual(User.objects.filter(email="abena@example.com").count(), 1)

    def test_login_rate_limit(self):
        """SEC-04."""
        self.make_user()
        for _ in range(5):
            self.client.post("/auth/login", {"email": "kwame@example.com", "password": "wrong"})
        response = self.client.post("/auth/login", {"email": "kwame@example.com", "password": "Str0ng-pass-123"})
        self.assertEqual(response.status_code, 429)

    def test_password_reset_code(self):
        """REG-06, REG-07, REG-08, Figure 3B."""
        self.make_user()
        self.client.post("/auth/forgot-password", {"email": "kwame@example.com"})
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        otp = OneTimeCode.objects.get()
        self.assertLess(otp.expires_at, timezone.now() + timedelta(minutes=16))
        # Four wrong tries, then the right one still works.
        for _ in range(4):
            self.client.post("/auth/forgot-password/verify", {"code": "000000", "password": "Another-pass-99", "password_confirm": "Another-pass-99"})
        response = self.client.post("/auth/forgot-password/verify", {"code": code, "password": "Another-pass-99", "password_confirm": "Another-pass-99"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.get().check_password("Another-pass-99"))
        self.assertTrue(any("password was changed" in m.subject for m in mail.outbox))

    def test_code_blocked_after_five_attempts(self):
        self.make_user()
        self.client.post("/auth/forgot-password", {"email": "kwame@example.com"})
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        for _ in range(5):
            self.client.post("/auth/forgot-password/verify", {"code": "000000", "password": "Another-pass-99", "password_confirm": "Another-pass-99"})
        self.client.post("/auth/forgot-password/verify", {"code": code, "password": "Another-pass-99", "password_confirm": "Another-pass-99"})
        self.assertFalse(User.objects.get().check_password("Another-pass-99"))


class PaymentFlowTests(BaseTest):
    def setUp(self):
        self.user = self.make_user()
        self.card = self.make_card(self.user)
        self.client.force_login(self.user)

    def test_checkout_activates_card_once(self):
        """AC-07, AC-08 in sandbox mode."""
        response = self.client.post("/billing/", {"plan": "professional", "action": "pay", "accept_policy": "1"})
        self.assertEqual(response.status_code, 302)
        payment = Payment.objects.get()
        self.assertIn(f"reference={payment.reference}", response["Location"])
        with self.captureOnCommitCallbacks(execute=True):
            self.client.get(f"/billing/callback?reference={payment.reference}")
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.SUCCESS)
        self.assertTrue(payment.receipt_number.startswith("ADR-"))
        sub = Subscription.objects.get(user=self.user)
        first_expiry = sub.expires_at
        self.card.refresh_from_db()
        self.assertTrue(self.card.is_live)
        # Replaying the same reference must not add another year.
        self.client.get(f"/billing/callback?reference={payment.reference}")
        billing.verify_and_fulfil(payment, "replay")
        sub.refresh_from_db()
        self.assertEqual(sub.expires_at, first_expiry)
        self.assertTrue(any(m.attachments for m in mail.outbox))  # PDF receipt
        pdf = self.client.get(f"/billing/receipts/{payment.reference}.pdf")
        self.assertEqual(pdf["Content-Type"], "application/pdf")

    def test_a_paid_card_goes_live_when_its_owner_returns_even_with_no_callback(self):
        """Paystack recorded the payment but neither its redirect nor its webhook reached us."""
        self.client.post("/billing/", {"plan": "professional", "action": "pay", "accept_policy": "1"})
        payment = Payment.objects.get()
        self.assertEqual(payment.status, Payment.PENDING)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.get("/dashboard/").status_code, 200)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.SUCCESS)
        self.card.refresh_from_db()
        self.assertTrue(self.card.is_live)

    def test_an_open_payment_is_left_pending_when_paystack_has_not_seen_it_paid(self):
        """The customer may still be on Paystack's page in another tab, so only a success changes anything."""
        self.client.post("/billing/", {"plan": "professional", "action": "pay", "accept_policy": "1"})
        unpaid = {"status": "abandoned", "reference": Payment.objects.get().reference}
        with mock.patch("apps.billing.paystack.verify", return_value=unpaid) as verify:
            self.client.get("/dashboard/")
            self.client.get("/dashboard/")  # within 15 seconds: Paystack is not asked again
        self.assertEqual(verify.call_count, 1)
        self.assertEqual(Payment.objects.get().status, Payment.PENDING)
        self.card.refresh_from_db()
        self.assertFalse(self.card.is_live)

    def test_refund_policy_must_be_accepted(self):
        self.client.post("/billing/", {"plan": "basic", "action": "pay"})
        self.assertFalse(Payment.objects.exists())

    def test_amount_mismatch_is_flagged_not_fulfilled(self):
        payment = billing.create_payment(
            user=self.user, purpose=Payment.PURPOSE_SUBSCRIPTION, quote=billing.subscription_quote(self.user, self.basic),
            plan=self.basic, months=12,
        )
        with mock.patch("apps.billing.paystack.verify", return_value={
            "status": "success", "reference": payment.reference, "amount": 1, "currency": "GHS"}):
            billing.verify_and_fulfil(payment, "test")
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PENDING)
        self.assertIn("amount", payment.flag)
        self.assertFalse(Subscription.objects.filter(user=self.user).exists())

    def test_promo_code(self):
        from apps.billing.models import PromoCode

        PromoCode.objects.create(code="LAUNCH50", kind="percent", value=50, applies_to="subscription")
        self.client.post("/billing/", {"plan": "basic", "promo": "launch50", "action": "pay", "accept_policy": "1"})
        payment = Payment.objects.get()
        self.assertEqual(payment.amount_minor, 10000 + billing.processing_fee(10000))  # half of Basic's GHS 200, plus the fee
        self.client.get(f"/billing/callback?reference={payment.reference}")
        self.assertEqual(PromoCode.objects.get().used_count, 1)


@override_settings(PAYMENT_SANDBOX=False, PAYSTACK_SECRET_KEY="sk_test_secret")
class WebhookTests(BaseTest):
    def setUp(self):
        self.user = self.make_user()
        self.make_card(self.user)
        self.payment = billing.create_payment(
            user=self.user, purpose=Payment.PURPOSE_SUBSCRIPTION, quote=billing.subscription_quote(self.user, self.pro),
            plan=self.pro, months=12,
        )

    def post(self, body, signature):
        return self.client.post("/billing/webhook", data=body, content_type="application/json",
                                HTTP_X_PAYSTACK_SIGNATURE=signature)

    def test_bad_signature_rejected(self):
        """PAY-06."""
        body = json.dumps({"event": "charge.success", "data": {"reference": self.payment.reference}})
        self.assertEqual(self.post(body, "nope").status_code, 401)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.PENDING)

    def test_signed_webhook_is_reverified(self):
        """PAY-05: trust only after the Verify API agrees."""
        body = json.dumps({"event": "charge.success", "data": {"reference": self.payment.reference, "amount": 1}})
        signature = hmac.new(b"sk_test_secret", body.encode(), hashlib.sha512).hexdigest()
        verified = {"status": "success", "reference": self.payment.reference, "amount": self.payment.amount_minor,
                    "currency": "GHS", "channel": "mobile_money", "fees": 225}
        with mock.patch("apps.billing.paystack.verify", return_value=verified) as verify:
            self.assertEqual(self.post(body, signature).status_code, 200)
            self.assertEqual(self.post(body, signature).status_code, 200)  # Paystack retries
        verify.assert_called()
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, Payment.SUCCESS)
        self.assertEqual(self.payment.gateway_fee_minor, 225)
        self.assertEqual(AuditLog.objects.filter(action="payment_verified").count(), 1)


class WebhookSandboxGuardTests(BaseTest):
    def test_unsigned_webhook_is_rejected_even_in_sandbox_when_a_key_is_set(self):
        user = self.make_user()
        self.make_card(user)
        payment = billing.create_payment(
            user=user, purpose=Payment.PURPOSE_SUBSCRIPTION, quote=billing.subscription_quote(user, self.pro),
            plan=self.pro, months=12,
        )
        body = json.dumps({"event": "charge.success", "data": {"reference": payment.reference}})
        with override_settings(PAYMENT_SANDBOX=True, PAYSTACK_SECRET_KEY="sk_test_secret"):
            response = self.client.post("/billing/webhook", data=body, content_type="application/json")
        self.assertEqual(response.status_code, 401)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.PENDING)

    def test_a_live_key_can_never_run_the_sandbox(self):
        from config.settings import payment_sandbox_on

        for wanted in (True, False):
            self.assertFalse(payment_sandbox_on("sk_live_abc", wanted), wanted)
        self.assertFalse(payment_sandbox_on("  SK_LIVE_abc ", True))  # stray spaces or capitals do not get around it
        self.assertTrue(payment_sandbox_on("sk_test_abc", True))
        self.assertFalse(payment_sandbox_on("sk_test_abc", False))
        self.assertTrue(payment_sandbox_on("", False))  # no key: always sandbox, as before
        self.assertTrue(payment_sandbox_on(None, True))


class NFCFlowTests(BaseTest):
    def setUp(self):
        self.user = self.make_user()
        self.card = self.make_card(self.user)
        self.client.force_login(self.user)
        self.zone = DeliveryZone.objects.filter(is_pickup=False).first()

    def order_payload(self, **extra):
        payload = {
            f"qty_{self.card.pk}": "4", "full_name": "Kwame Mensah", "email": "k@example.com", "phone": "0244000000",
            "design_description": "Navy front, logo left", "delivery_zone": self.zone.pk,
            "recipient_name": "Kwame", "recipient_phone": "0244000000", "delivery_address": "12 Castle Rd, Cape Coast",
            "plan": self.basic.pk, "accept_policy": "on",
        }
        payload.update(extra)
        return payload

    def test_order_with_bundled_plan_through_delivery(self):
        """NFL-03, AC-13. Emails are sent after commit, so run the flow inside
        captureOnCommitCallbacks and check them afterwards."""
        with self.captureOnCommitCallbacks(execute=True):
            order = self._order_through_delivery()
        self.assertEqual(order.status, NFCOrder.DELIVERED)
        self.assertIn("?src=nfc", order.items.get().encode_url)
        statuses = [e.kind for e in EmailLog.objects.filter(user=self.user)]
        self.assertIn("nfc:nfc_status_update", statuses)
        self.assertIn("nfc:nfc_proof_ready", statuses)

    def _order_through_delivery(self):
        response = self.client.post("/nfc/order", self.order_payload())
        self.assertEqual(response.status_code, 302, getattr(response, "context", {}) and response.context["form"].errors)
        order = NFCOrder.objects.get()
        self.assertEqual(order.cards_minor, 80000)
        self.assertEqual(order.total_minor, 80000 + self.zone.fee_minor + self.basic.price_minor)
        payment = order.payments.get()
        self.client.get(f"/nfc/callback?reference={payment.reference}")
        order.refresh_from_db()
        self.assertEqual(order.status, NFCOrder.PAYMENT_CONFIRMED)
        self.assertTrue(Subscription.objects.filter(user=self.user, plan=self.basic).exists())
        self.card.refresh_from_db()
        self.assertTrue(self.card.is_live)

        staff = User.objects.create_user(email="design@example.com", password="x", is_staff=True, staff_role="design")
        nfc.change_status(order, NFCOrder.DESIGN_IN_PROGRESS, staff)
        from django.core.files.base import ContentFile

        proof = nfc.add_proof(order, ContentFile(b"%PDF-1.4 test", name="nfc/proofs/p1.pdf"), staff)
        nfc.request_changes(order, proof, self.user, "Bigger logo")
        nfc.change_status(order, NFCOrder.DESIGN_IN_PROGRESS, staff)
        proof2 = nfc.add_proof(order, ContentFile(b"%PDF-1.4 test2", name="nfc/proofs/p2.pdf"), staff)
        response = self.client.post(f"/nfc/orders/{order.order_number}/proofs/{proof2.version}/approve")
        order.refresh_from_db()
        self.assertEqual(order.status, NFCOrder.APPROVED)
        nfc.change_status(order, NFCOrder.PRINTING, staff)
        nfc.change_status(order, NFCOrder.ENCODING_QC, staff)
        # QC must be recorded before the order can move on (NFC-05, NFC-06).
        with self.assertRaises(nfc.TransitionError):
            nfc.change_status(order, NFCOrder.READY_FOR_DELIVERY, staff)
        NFCOrder.objects.filter(pk=order.pk).update(qc_android_ok=True, qc_iphone_ok=True, tags_locked=True)
        nfc.change_status(order, NFCOrder.READY_FOR_DELIVERY, staff)
        with self.assertRaises(nfc.TransitionError):
            nfc.change_status(order, NFCOrder.DISPATCHED, staff)  # courier missing
        NFCOrder.objects.filter(pk=order.pk).update(courier_name="VIP Bus parcel")
        nfc.change_status(order, NFCOrder.DISPATCHED, staff)
        nfc.change_status(order, NFCOrder.DELIVERED, staff)
        order.refresh_from_db()
        return order

    def test_international_order(self):
        """Shipping outside Ghana: the customer pays the region's shipping fee."""
        self.subscribe(self.user)
        abroad = DeliveryZone.objects.filter(is_international=True, name="UK and Europe").get()
        payload = self.order_payload(plan="", delivery_zone=abroad.pk, delivery_address="221B Baker Street",
                                     recipient_phone="+44 7700 900123")
        # Country and city are required for shipping abroad.
        response = self.client.post("/nfc/order", payload)
        self.assertEqual(response.status_code, 200)
        self.assertIn("delivery_country", response.context["form"].errors)
        self.assertIn("delivery_city", response.context["form"].errors)
        response = self.client.post("/nfc/order", dict(payload, delivery_country="GB", delivery_city="London", delivery_postcode="NW1 6XE"))
        self.assertEqual(response.status_code, 302)
        order = NFCOrder.objects.get()
        self.assertTrue(order.is_international)
        self.assertEqual(order.delivery_fee_minor, abroad.fee_minor)
        self.assertEqual(order.total_minor, 80000 + abroad.fee_minor)
        self.assertEqual(order.recipient_phone, "+447700900123")
        self.assertEqual(order.shipping_address_lines[-1], "United Kingdom")
        self.assertIn("Shipping and delivery", order.payments.get().line_items[1]["label"])

    def test_ghana_delivery_ignores_foreign_country(self):
        self.subscribe(self.user)
        self.client.post("/nfc/order", self.order_payload(plan="", delivery_country="GB", delivery_postcode="X1"))
        order = NFCOrder.objects.get()
        self.assertEqual(order.delivery_country.code, "GH")
        self.assertEqual(order.delivery_postcode, "")

    def test_cancellation_refund_rules(self):
        """RFD-01..03."""
        self.subscribe(self.user)
        self.client.post("/nfc/order", self.order_payload(plan=""))
        order = NFCOrder.objects.get()
        self.client.get(f"/nfc/callback?reference={order.payments.get().reference}")
        order.refresh_from_db()
        self.assertEqual(order.refundable_minor, order.total_minor)  # before design starts
        order.status = NFCOrder.DESIGN_IN_PROGRESS
        order.save()
        self.assertEqual(order.refundable_minor, order.cards_minor // 2)
        order.status = NFCOrder.PRINTING
        order.save()
        self.assertEqual(order.refundable_minor, 0)
        self.assertFalse(order.customer_can_cancel)


class StaffAccessTests(BaseTest):
    def login_staff(self, role):
        user = User.objects.create_user(email=f"{role}@example.com", password="Staff-pass-2026", is_staff=True, staff_role=role)
        self.client.post("/staff/login", {"email": user.email, "password": "Staff-pass-2026"})
        return user

    def test_customers_get_404(self):
        self.client.force_login(self.make_user())
        self.assertEqual(self.client.get("/staff/").status_code, 404)
        self.assertEqual(self.client.get("/staff/db/").status_code, 404)

    # ------------------------------------------------------------------ email and password only (the default)
    def test_staff_get_in_with_email_and_password_alone(self):
        user = User.objects.create_user(email="ops@example.com", password="Staff-pass-2026", is_staff=True, staff_role="ops")
        response = self.client.post("/staff/login", {"email": user.email, "password": "Staff-pass-2026"})
        self.assertRedirects(response, "/staff/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/staff/subscribers/").status_code, 200)
        self.assertTrue(AuditLog.objects.filter(action="staff_login", actor=user).exists())

    def test_sign_in_goes_back_to_the_page_that_was_asked_for(self):
        User.objects.create_user(email="ops@example.com", password="Staff-pass-2026", is_staff=True, staff_role="ops")
        response = self.client.post(
            "/staff/login?next=/staff/subscribers/", {"email": "ops@example.com", "password": "Staff-pass-2026"}
        )
        self.assertRedirects(response, "/staff/subscribers/", fetch_redirect_response=False)

    def test_wrong_password_gets_nowhere(self):
        User.objects.create_user(email="ops@example.com", password="Staff-pass-2026", is_staff=True, staff_role="ops")
        response = self.client.post("/staff/login", {"email": "ops@example.com", "password": "not-the-password"})
        self.assertContains(response, "do not match a staff account")
        self.assertTrue(self.client.get("/staff/").url.startswith("/staff/login"))

    def test_a_customer_cannot_use_the_staff_form(self):
        self.make_user()
        response = self.client.post("/staff/login", {"email": "kwame@example.com", "password": "Str0ng-pass-123"})
        self.assertContains(response, "do not match a staff account")
        self.assertEqual(self.client.get("/staff/").status_code, 302)

    def test_staff_who_use_the_ordinary_sign_in_form_are_not_asked_for_a_code(self):
        User.objects.create_user(
            email="ops@example.com", password="Staff-pass-2026", is_staff=True, staff_role="ops", email_verified_at=timezone.now(),
        )
        response = self.client.post("/auth/login", {"email": "ops@example.com", "password": "Staff-pass-2026"})
        self.assertRedirects(response, "/staff/2fa", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/staff/2fa"), "/staff/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/staff/").status_code, 200)

    def test_the_sign_in_page_no_longer_mentions_an_authenticator_app(self):
        page = self.client.get("/staff/login")
        self.assertNotContains(page, "authenticator")
        self.assertContains(page, '<span class="ihb__label">Sign in</span>')

    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_the_sign_in_page_explains_the_next_step_when_the_code_is_switched_on(self):
        page = self.client.get("/staff/login")
        self.assertContains(page, "The first time on a device, we email you a code to confirm it is you.")
        self.assertContains(page, '<span class="ihb__label">Continue</span>')

    def test_administrators_page_has_no_two_factor_column_while_it_is_off(self):
        self.login_staff("super")
        page = self.client.get("/staff/admins/")
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Reset 2FA")
        self.assertNotContains(page, "authenticator")

    def test_invite_email_has_no_authenticator_step_while_it_is_off(self):
        self.login_staff("super")
        self.client.post("/staff/admins/", {"full_name": "New Person", "email": "new@example.com", "role": "support"})
        body = [m for m in mail.outbox if m.to == ["new@example.com"]][-1].body
        self.assertIn("Sign in at", body)
        self.assertNotIn("authenticator", body)

    def test_main_admin_makes_an_existing_customer_staff_and_can_remove_them_again(self):
        customer = self.make_user()
        card = self.make_card(customer)
        self.login_staff("super")
        response = self.client.post("/staff/admins/", {"full_name": "", "email": "Kwame@Example.com", "role": "support"})
        self.assertRedirects(response, "/staff/admins/", fetch_redirect_response=False)
        customer.refresh_from_db()
        card.refresh_from_db()
        self.assertTrue(customer.is_staff)
        self.assertEqual(customer.staff_role, "support")
        self.assertTrue(customer.check_password("Str0ng-pass-123"))  # keeps their own password
        self.assertEqual(card.website, settings.SITE_URL)  # their card became their staff card
        body = [m for m in mail.outbox if m.to == ["kwame@example.com"]][-1].body
        self.assertIn("password you already have", body)
        self.assertNotIn("forgot-password", body)
        self.assertTrue(AuditLog.objects.filter(action="admin_promoted", target_id=str(customer.pk)).exists())

        self.client.post(f"/staff/admins/{customer.pk}/", {"action": "remove"})
        customer.refresh_from_db()
        self.assertFalse(customer.is_staff)
        self.assertEqual(customer.staff_role, "")
        self.assertTrue(AuditLog.objects.filter(action="admin_removed", target_id=str(customer.pk)).exists())
        self.client.force_login(customer)
        self.assertEqual(self.client.get("/dashboard/").status_code, 200)

    def test_staff_cannot_be_added_twice_and_a_new_person_needs_a_name(self):
        self.login_staff("super")
        User.objects.create_user(email="ops@example.com", password="Staff-pass-2026", is_staff=True, staff_role="ops")
        page = self.client.post("/staff/admins/", {"full_name": "", "email": "ops@example.com", "role": "support"})
        self.assertContains(page, "That person is already an administrator.")
        page = self.client.post("/staff/admins/", {"full_name": "", "email": "new@example.com", "role": "support"})
        self.assertContains(page, "Enter their name.")
        self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_a_superuser_cannot_be_removed_from_staff(self):
        self.login_staff("super")
        boss = User.objects.create_superuser(email="boss@example.com", password="Staff-pass-2026")
        self.client.post(f"/staff/admins/{boss.pk}/", {"action": "remove"})
        boss.refresh_from_db()
        self.assertTrue(boss.is_staff)

    def test_idle_staff_are_still_signed_out_without_a_code_step(self):
        """SEC-05 holds with the check off."""
        self.login_staff("super")
        session = self.client.session
        session["staff_seen"] = session["staff_seen"] - (24 * 60 + 1) * 60
        session.save()
        self.assertTrue(self.client.get("/staff/subscribers/")["Location"].startswith("/staff/login"))

    # ------------------------------------------------------------------ the authenticator code, when it is switched on
    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_two_factor_required_when_switched_on(self):
        """SEC-03."""
        user = User.objects.create_user(email="ops@example.com", password="Staff-pass-2026", is_staff=True, staff_role="ops")
        response = self.client.post("/staff/login", {"email": user.email, "password": "Staff-pass-2026"})
        self.assertRedirects(response, "/staff/2fa?next=", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/staff/subscribers/"), "/staff/2fa?next=/staff/subscribers/", fetch_redirect_response=False)

    # ------------------------------------------------------------------ the emailed code
    def sign_in_up_to_the_code(self, email="ops@example.com"):
        user = User.objects.create_user(email=email, password="Staff-pass-2026", is_staff=True, staff_role="ops")
        self.client.post("/staff/login", {"email": user.email, "password": "Staff-pass-2026"})
        self.client.get("/staff/2fa")  # the page the sign-in sends them to: this is where the code is emailed
        return user

    def emailed_code(self, to="ops@example.com"):
        sent = [m for m in mail.outbox if m.to == [to] and m.subject.startswith("Your staff sign-in code")]
        return re.search(r"\b(\d{6})\b", sent[-1].body).group(1)

    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_a_code_is_emailed_to_the_staff_member_and_unlocks_the_staff_area(self):
        self.sign_in_up_to_the_code()
        self.assertEqual(len([m for m in mail.outbox if m.subject.startswith("Your staff sign-in code")]), 1)
        self.assertEqual(self.client.get("/staff/").status_code, 302)  # the password alone is not enough
        response = self.client.post("/staff/2fa", {"code": self.emailed_code()})
        self.assertRedirects(response, "/staff/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/staff/").status_code, 200)

    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_the_page_shows_where_the_code_went_without_giving_the_address_away(self):
        self.sign_in_up_to_the_code()
        page = self.client.get("/staff/2fa")
        self.assertContains(page, "o***@example.com")
        self.assertNotContains(page, "ops@example.com")

    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_a_wrong_code_does_not_unlock_and_five_wrong_tries_spend_the_code(self):
        self.sign_in_up_to_the_code()
        real = self.emailed_code()
        wrong = "000000" if real != "000000" else "111111"
        for _ in range(5):
            self.client.post("/staff/2fa", {"code": wrong})
        self.assertEqual(self.client.get("/staff/").status_code, 302)
        self.client.post("/staff/2fa", {"code": real})  # too late: the code is spent
        self.assertEqual(self.client.get("/staff/").status_code, 302)

    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_a_code_works_once_and_stops_after_ten_minutes(self):
        user = self.sign_in_up_to_the_code()
        code = self.emailed_code()
        otp = user.one_time_codes.get()
        otp.expires_at = timezone.now() - timedelta(seconds=1)
        otp.save()
        self.client.post("/staff/2fa", {"code": code})
        self.assertEqual(self.client.get("/staff/").status_code, 302)  # expired
        self.client.post("/staff/logout")
        self.client.post("/staff/login", {"email": user.email, "password": "Staff-pass-2026"})
        self.client.get("/staff/2fa")
        self.client.post("/staff/2fa", {"code": code})  # the old one never works again
        self.assertEqual(self.client.get("/staff/").status_code, 302)

    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_refreshing_does_not_email_again_but_asking_for_a_new_code_does_once_the_minute_is_up(self):
        user = self.sign_in_up_to_the_code()
        first = self.emailed_code()
        self.client.get("/staff/2fa")
        self.client.post("/staff/2fa", {"action": "resend"})
        self.assertEqual(len([m for m in mail.outbox if m.subject.startswith("Your staff sign-in code")]), 1)
        user.one_time_codes.update(created_at=timezone.now() - timedelta(minutes=2))
        self.client.post("/staff/2fa", {"action": "resend"})
        self.assertEqual(len([m for m in mail.outbox if m.subject.startswith("Your staff sign-in code")]), 2)
        second = self.emailed_code()
        self.client.post("/staff/2fa", {"code": first})  # the newest code is the only one that works
        self.assertEqual(self.client.get("/staff/").status_code, 302)
        self.client.post("/staff/2fa", {"code": second})
        self.assertEqual(self.client.get("/staff/").status_code, 200)

    def sign_in_to_staff(self, email, password="Staff-pass-2026"):
        """Password sign-in, then the page it sends to: the code page (200) or straight in (302)."""
        self.client.post("/staff/logout")
        self.client.post("/staff/login", {"email": email, "password": password})
        return self.client.get("/staff/2fa")

    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_a_device_that_passed_the_code_is_not_asked_again_until_the_password_changes(self):
        user = self.sign_in_up_to_the_code()
        self.client.post("/staff/2fa", {"code": self.emailed_code(), "remember": "on"})
        mail.outbox.clear()
        self.assertRedirects(self.sign_in_to_staff(user.email), "/staff/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/staff/").status_code, 200)
        self.assertEqual(mail.outbox, [])

        User.objects.create_user(email="two@example.com", password="Staff-pass-2026", is_staff=True, staff_role="ops")
        self.assertEqual(self.sign_in_to_staff("two@example.com").status_code, 200)  # trust is per person

        user.set_password("Another-pass-2026")
        user.save()
        self.assertEqual(self.sign_in_to_staff(user.email, "Another-pass-2026").status_code, 200)
        self.assertEqual(self.client.get("/staff/").status_code, 302)

    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_unticking_remember_keeps_asking_on_that_device(self):
        user = self.sign_in_up_to_the_code()
        self.client.post("/staff/2fa", {"code": self.emailed_code()})
        self.assertEqual(self.sign_in_to_staff(user.email).status_code, 200)

    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_staff_who_sign_in_through_the_ordinary_form_get_the_code_too(self):
        User.objects.create_user(email="ops@example.com", password="Staff-pass-2026", is_staff=True, staff_role="ops")
        response = self.client.post("/auth/login", {"email": "ops@example.com", "password": "Staff-pass-2026"})
        self.assertRedirects(response, "/staff/2fa", fetch_redirect_response=False)
        self.client.get("/staff/2fa")
        self.client.post("/staff/2fa", {"code": self.emailed_code()})
        self.assertEqual(self.client.get("/staff/").status_code, 200)

    @override_settings(STAFF_TWO_FACTOR_REQUIRED=True)
    def test_a_customer_code_cannot_be_used_as_a_staff_code(self):
        user = self.sign_in_up_to_the_code()
        from apps.accounts.services import issue_reset_code

        issue_reset_code(user)
        reset = re.search(r"\b(\d{6})\b", [m for m in mail.outbox if "password reset" in m.subject][-1].body).group(1)
        self.client.post("/staff/2fa", {"code": reset})
        self.assertEqual(self.client.get("/staff/").status_code, 302)

    def test_switching_it_on_later_asks_people_already_signed_in_for_their_code(self):
        self.login_staff("super")
        self.assertEqual(self.client.get("/staff/").status_code, 200)
        with override_settings(STAFF_TWO_FACTOR_REQUIRED=True):
            response = self.client.get("/staff/")
        self.assertRedirects(response, "/staff/2fa?next=/staff/", fetch_redirect_response=False)

    def test_role_matrix(self):
        """AC-14."""
        self.login_staff("design")
        self.assertEqual(self.client.get("/staff/nfc/").status_code, 200)
        self.assertEqual(self.client.get("/staff/payments/").status_code, 403)
        self.assertEqual(self.client.get("/staff/settings/").status_code, 403)
        self.client.post("/staff/logout")
        self.login_staff("finance")
        self.assertEqual(self.client.get("/staff/payments/").status_code, 200)
        self.assertEqual(self.client.get("/staff/payments/export.xlsx").status_code, 200)
        self.assertEqual(self.client.get("/staff/audit/").status_code, 403)

    def test_idle_timeout(self):
        """SEC-05: still signed in after 23 hours idle, signed out after 24."""
        self.login_staff("super")
        session = self.client.session
        session["staff_seen"] = session["staff_seen"] - 23 * 60 * 60
        session.save()
        self.assertEqual(self.client.get("/staff/subscribers/").status_code, 200)
        session = self.client.session
        session["staff_seen"] = session["staff_seen"] - (24 * 60 + 1) * 60
        session.save()
        response = self.client.get("/staff/subscribers/")
        self.assertTrue(response["Location"].startswith("/staff/login"))

    def test_manual_activation_is_audited(self):
        """ADM-01."""
        self.login_staff("support")
        customer = self.make_user("c@example.com")
        self.make_card(customer)
        self.client.post(f"/staff/subscribers/{customer.pk}/activate/", {
            "plan": self.pro.pk, "months": 12, "amount": "150.00", "reason": "Paid cash at the office",
        })
        self.assertTrue(Subscription.objects.filter(user=customer, plan=self.pro).exists())
        self.assertTrue(AuditLog.objects.filter(action="manual_activation", reason="Paid cash at the office").exists())


class DailyJobTests(BaseTest):
    def test_reminders_sent_once(self):
        """EXP-01, AC-11."""
        user = self.make_user()
        self.make_card(user)
        self.subscribe(user, days=6)
        call_command("run_daily_jobs", "--only", "reminders", verbosity=0)
        call_command("run_daily_jobs", "--only", "reminders", verbosity=0)
        self.assertEqual(EmailLog.objects.filter(kind="renewal_7").count(), 1)

    def test_deletion_after_30_days(self):
        """PRV-04."""
        user = self.make_user()
        card = self.make_card(user)
        user.deletion_requested_at = timezone.now() - timedelta(days=31)
        user.save()
        call_command("run_daily_jobs", "--only", "deletions", verbosity=0)
        user.refresh_from_db()
        card.refresh_from_db()
        self.assertIsNotNone(user.anonymised_at)
        self.assertTrue(user.email.endswith("@deleted.invalid"))
        self.assertEqual(self.client.get(f"/c/{card.slug}").status_code, 410)

    def test_daily_jobs_url_for_free_plan_scheduler(self):
        url = "/internal/daily-jobs"
        with override_settings(CRON_SECRET=""):
            self.assertEqual(self.client.post(url).status_code, 404)
        with override_settings(CRON_SECRET="s3cret-value"):
            self.assertEqual(self.client.get(url, HTTP_AUTHORIZATION="Bearer s3cret-value").status_code, 405)
            self.assertEqual(self.client.post(url, HTTP_AUTHORIZATION="Bearer wrong").status_code, 403)
            user = self.make_user()
            self.make_card(user)
            self.subscribe(user, days=6)
            with mock.patch("apps.billing.fx.refresh_rate", return_value=None):
                response = self.client.post(url, HTTP_AUTHORIZATION="Bearer s3cret-value")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"reminders: 1 reminder(s)", response.content)


class EmailRetryTests(BaseTest):
    """Emails refused by the provider (e.g. Resend's 100-a-day free limit)."""

    def failed(self, kind, subject="Hello", **extra):
        return EmailLog.objects.create(kind=kind, to="ama@example.com", subject=subject, body="Body\n",
                                       status=EmailLog.STATUS_FAILED, error="daily_quota_exceeded", **extra)

    def test_failed_receipt_is_resent_next_day_with_its_pdf(self):
        user = self.make_user()
        self.make_card(user)
        self.client.force_login(user)
        with mock.patch("apps.core.emails.EmailMultiAlternatives.send", side_effect=Exception("daily_quota_exceeded")), \
                self.assertLogs("apps.core.emails", level="ERROR"):
            self.client.post("/billing/", {"plan": "basic", "action": "pay", "accept_policy": "1"})
            payment = Payment.objects.get()
            with self.captureOnCommitCallbacks(execute=True):
                self.client.get(f"/billing/callback?reference={payment.reference}")
        log = EmailLog.objects.get(kind="payment_receipt")
        self.assertEqual(log.status, EmailLog.STATUS_FAILED)
        self.assertEqual(log.failed_key, f"receipt:{payment.reference}")
        mail.outbox.clear()

        call_command("run_daily_jobs", "--only", "email_retries", verbosity=0)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        log.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(log.status, EmailLog.STATUS_SENT)
        self.assertEqual(log.dedupe_key, f"receipt:{payment.reference}")
        self.assertIsNotNone(payment.receipt_emailed_at)
        call_command("run_daily_jobs", "--only", "email_retries", verbosity=0)
        self.assertEqual(len(mail.outbox), 1)  # never twice

    def test_codes_and_self_retrying_emails_are_left_alone(self):
        self.failed("password_reset_code", "Your password reset code: 123456")
        self.failed("renewal_7")
        self.failed("admin:admin_nfc_order")
        self.failed("support_reply", "Re: your question")
        call_command("run_daily_jobs", "--only", "email_retries", verbosity=0)
        self.assertEqual([m.subject for m in mail.outbox], ["Re: your question"])

    def test_gives_up_after_three_tries_or_three_days(self):
        stuck = self.failed("new_lead")
        old = self.failed("new_lead")
        EmailLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=4))
        with mock.patch("apps.core.emails.EmailMultiAlternatives.send", side_effect=Exception("still over")) as send:
            for _ in range(5):
                call_command("run_daily_jobs", "--only", "email_retries", verbosity=0)
        self.assertEqual(send.call_count, 3)
        stuck.refresh_from_db()
        self.assertEqual(stuck.retries, 3)
        self.assertEqual(stuck.status, EmailLog.STATUS_FAILED)


class GmailBackendTests(BaseTest):
    @override_settings(
        EMAIL_BACKEND="apps.core.gmail.GmailAPIBackend", GMAIL_REFRESH_TOKEN="refresh",
        GOOGLE_CLIENT_ID="client", GOOGLE_CLIENT_SECRET="secret",
    )
    def test_sends_through_gmail_api(self):
        import base64

        from django.core.cache import cache

        from apps.core.emails import send_email

        cache.delete("gmail:access-token")
        token = mock.Mock(status_code=200, json=lambda: {"access_token": "access", "expires_in": 3599})
        sent = mock.Mock(status_code=200, text="{}")
        with mock.patch("apps.core.gmail.requests.post", side_effect=[token, sent]) as post:
            self.assertTrue(send_email(to="ama@example.com", subject="Hello", template="welcome",
                                       context={"user": self.make_user()}))
        self.assertEqual(post.call_args_list[0].kwargs["data"]["grant_type"], "refresh_token")
        send_call = post.call_args_list[1]
        self.assertEqual(send_call.kwargs["headers"]["Authorization"], "Bearer access")
        raw = base64.urlsafe_b64decode(send_call.kwargs["json"]["raw"]).decode()
        self.assertIn("To: ama@example.com", raw)
        self.assertIn("Subject: Hello", raw)

    @override_settings(
        EMAIL_BACKEND="apps.core.gmail.GmailAPIBackend", GMAIL_REFRESH_TOKEN="revoked",
        GOOGLE_CLIENT_ID="client", GOOGLE_CLIENT_SECRET="secret",
    )
    def test_gmail_failure_is_logged_not_raised(self):
        from django.core.cache import cache

        from apps.core.emails import send_email

        cache.delete("gmail:access-token")
        refused = mock.Mock(status_code=400, text='{"error": "invalid_grant"}')
        with mock.patch("apps.core.gmail.requests.post", return_value=refused), \
                self.assertLogs("apps.core.emails", level="ERROR"):
            self.assertFalse(send_email(to="ama@example.com", subject="Hello", template="welcome",
                                        context={"user": self.make_user()}))
        log = EmailLog.objects.get(to="ama@example.com")
        self.assertEqual(log.status, EmailLog.STATUS_FAILED)
        self.assertIn("invalid_grant", log.error)
