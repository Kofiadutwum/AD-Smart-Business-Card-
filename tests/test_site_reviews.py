"""Landing-page customer reviews: card owners write their own (staff publish them), staff type customers' words."""

from django.urls import reverse

from apps.accounts.models import User
from apps.marketing.models import SiteReview

from .helpers import BaseTest


class SiteReviewTests(BaseTest):
    def setUp(self):
        self.owner = self.make_user("ama@example.com", full_name="Ama Boateng")
        self.staff = User.objects.create_user(email="support@example.com", password="x", is_staff=True, staff_role="support")

    def _post(self, text="Fast and easy. My card looks great.", rating="5"):
        return self.client.post(reverse("marketing:review"), {"text": text, "rating": rating}, follow=True)

    def test_a_card_owners_review_waits_for_staff(self):
        self.client.force_login(self.owner)
        response = self._post()
        review = SiteReview.objects.get()
        self.assertEqual((review.author, review.user, review.rating, review.is_published), ("Ama Boateng", self.owner, 5, False))
        self.assertContains(response, "once our team has read it")
        self.assertNotContains(response, 'class="rv__card"')  # nothing shows until staff publish it

    def test_writing_again_edits_the_same_review_and_hides_it_until_it_is_read_again(self):
        self.client.force_login(self.owner)
        self._post()
        SiteReview.objects.update(is_published=True)
        self._post("Changed my mind, I love it even more.", "4")
        review = SiteReview.objects.get()
        self.assertEqual((review.text, review.rating, review.is_published), ("Changed my mind, I love it even more.", 4, False))

    def test_an_owner_without_a_name_never_shows_an_email_address(self):
        nameless = User.objects.create_user(email="nameless@example.com", password="x")
        self.client.force_login(nameless)
        self._post()
        self.assertEqual(SiteReview.objects.get().author, "A customer")

    def test_empty_or_too_long_reviews_are_refused(self):
        self.client.force_login(self.owner)
        self._post("")
        self._post("x" * 401)
        self.assertEqual(SiteReview.objects.count(), 0)

    def test_visitors_and_staff_cannot_post(self):
        self.assertEqual(self.client.post(reverse("marketing:review"), {"text": "Hi"}).status_code, 302)
        self.client.force_login(self.staff)
        self.client.post(reverse("marketing:review"), {"text": "Hi"})
        self.assertEqual(SiteReview.objects.count(), 0)

    def test_the_landing_page_shows_only_published_reviews_and_who_may_write(self):
        SiteReview.objects.create(author="Kojo Asare", text="Great service.", rating=5, is_published=True)
        SiteReview.objects.create(author="Waiting Person", text="Not yet.", is_published=False)
        page = self.client.get("/")
        self.assertContains(page, 'id="reviews"')
        self.assertContains(page, "Great service.")
        self.assertNotContains(page, "Not yet.")
        self.assertContains(page, "Sign in</a> to write a review")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get("/"), "Write your review")

    def test_no_reviews_and_no_owner_means_no_section(self):
        self.assertNotContains(self.client.get("/"), 'id="reviews"')

    def test_staff_type_a_review_and_it_shows_straight_away(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("staff:reviews"), {"author": "Efua Mensah", "text": "They answered at once.", "rating": "5"}, follow=True
        )
        self.assertContains(response, "now on the homepage")
        review = SiteReview.objects.get()
        self.assertTrue(review.is_published)
        self.assertIsNone(review.user)
        self.client.logout()
        self.assertContains(self.client.get("/"), "They answered at once.")

    def test_staff_publish_hide_and_delete(self):
        review = SiteReview.objects.create(author="Ama", text="Nice.", user=self.owner)
        self.client.force_login(self.staff)
        url = reverse("staff:review_action", args=[review.pk])
        self.client.post(url, {"action": "toggle"})
        review.refresh_from_db()
        self.assertTrue(review.is_published)
        self.client.post(url, {"action": "toggle"})
        review.refresh_from_db()
        self.assertFalse(review.is_published)
        self.client.post(url, {"action": "delete"})
        self.assertEqual(SiteReview.objects.count(), 0)

    def test_the_staff_page_is_for_staff_only(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("staff:reviews")).status_code, 404)
