"""Phone numbers: Ghana as before, and any other country (Jamaica, the US, the UK...) on a card."""

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.core.utils import display_phone, normalise_phone


class PhoneNumberTests(SimpleTestCase):
    def test_a_jamaican_number_is_accepted_however_it_is_typed(self):
        for text in ("+1 876 555 1234", "+1 (876) 555-1234", "1 876 555 1234", "876 555 1234", "(876) 555-1234",
                     "876-555-1234", "001 876 555 1234"):
            self.assertEqual(normalise_phone(text), "+18765551234", text)

    def test_other_countries_are_accepted_with_their_plus_or_00(self):
        self.assertEqual(normalise_phone("+44 7911 123456"), "+447911123456")
        self.assertEqual(normalise_phone("0044 7911 123456"), "+447911123456")
        self.assertEqual(normalise_phone("+683 4002"), "+6834002")

    def test_ghanaian_numbers_work_as_before_and_a_short_one_is_still_refused(self):
        for text in ("024 412 3456", "233244123456", "+233 24 412 3456"):
            self.assertEqual(normalise_phone(text), "+233244123456", text)
        for text in ("2332441234", "07911 123456", "12345", ""):
            with self.assertRaises(ValidationError, msg=text):
                normalise_phone(text)

    def test_the_card_phone_and_whatsapp_boxes_ask_for_the_country_list(self):
        from apps.dashboard.forms import CardForm, PhoneForm
        from apps.staff.views.mycard import StaffCardForm

        for field in (PhoneForm()["number"], CardForm.base_fields["whatsapp"].widget.render("whatsapp", ""),
                      StaffCardForm.base_fields["whatsapp"].widget.render("whatsapp", "")):
            self.assertIn("data-phone-country", str(field))
        self.assertIn('inputmode="tel"', str(PhoneForm()["number"]))  # still a plain phone box without the script

    def test_sign_up_and_checkout_phone_boxes_ask_for_the_country_list(self):
        from apps.accounts.forms import AccountForm, RegisterForm
        from apps.nfc.forms import NFCOrderForm

        for field in (RegisterForm.base_fields["phone"], AccountForm.base_fields["phone"],
                      NFCOrderForm.base_fields["phone"], NFCOrderForm.base_fields["recipient_phone"]):
            self.assertIn("data-phone-country", field.widget.render("phone", ""))
        self.assertIn('autocomplete="tel"', RegisterForm.base_fields["phone"].widget.render("phone", ""))

    def test_a_north_american_number_is_shown_in_groups_like_a_ghanaian_one(self):
        self.assertEqual(display_phone("+18765551234"), "+1 876 555 1234")
        self.assertEqual(display_phone("+233244123456"), "+233 24 412 3456")
        self.assertEqual(display_phone("+447911123456"), "+447911123456")
