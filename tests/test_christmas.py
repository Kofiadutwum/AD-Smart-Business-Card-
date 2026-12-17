from datetime import date
from unittest import mock

from django.test import SimpleTestCase

from apps.core.context_processors import christmas_on
from tests.helpers import BaseTest


class ChristmasWindowTests(SimpleTestCase):
    def test_on_only_from_1_to_31_december_2026(self):
        self.assertFalse(christmas_on(date(2026, 11, 30)))
        self.assertTrue(christmas_on(date(2026, 12, 1)))
        self.assertTrue(christmas_on(date(2026, 12, 31)))
        self.assertFalse(christmas_on(date(2027, 1, 1)))  # back to normal on 1 January
        self.assertFalse(christmas_on(date(2027, 12, 25)))  # and it does not come back by itself next year


class ChristmasPagesTests(BaseTest):
    def get_with_date(self, path, today):
        with mock.patch("apps.core.context_processors.timezone.localdate", return_value=today):
            return self.client.get(path)

    def test_own_pages_decorated_in_december_and_plain_after(self):
        on = self.get_with_date("/", date(2026, 12, 20))
        self.assertContains(on, "css/xmas.css")
        self.assertContains(on, "xmas-garland")
        self.assertContains(on, "js/xmas.js")
        self.assertContains(on, "Merry Christmas from AD Smart")
        pricing = self.get_with_date("/pricing", date(2026, 12, 20))
        self.assertContains(pricing, "xmas-pine")
        self.assertNotContains(pricing, "xmas-garland")  # garland, snowman and tree are the landing page only

        off = self.get_with_date("/", date(2027, 1, 1))
        for page in (off, self.get_with_date("/pricing", date(2027, 1, 1))):
            self.assertNotContains(page, "xmas")

    def test_customer_card_page_is_never_decorated(self):
        user = self.make_user()
        self.subscribe(user)
        card = self.make_card(user)
        page = self.get_with_date(f"/c/{card.slug}", date(2026, 12, 20))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "xmas")
