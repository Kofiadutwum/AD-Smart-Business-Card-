"""The business page: every picture squeezed to 35 KB, up to five per product, plan limits, the card button, enquiries."""

import io
import os
import tempfile
from urllib.parse import quote

from django.core import mail
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from apps.cards.models import (
    MAX_PICTURES, MAX_REVIEWS, MAX_SERVICES, MAX_TEAM, BusinessPage, BusinessPicture, BusinessProduct,
    BusinessReview, BusinessService, BusinessTeamMember, Lead, ProductPhoto,
)
from apps.billing.models import Plan
from apps.core.models import SiteSettings
from apps.core.utils import PICTURE_BYTES, process_image, small_picture
from apps.marketing.models import GalleryImage

from .helpers import BaseTest

LOCAL_FILES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def picture(size=(900, 700), name="photo.png"):
    """A picture of pure noise: the worst case for compression."""
    out = io.BytesIO()
    Image.effect_noise(size, 90).convert("RGB").save(out, format="PNG")
    return SimpleUploadedFile(name, out.getvalue(), content_type="image/png")


def picture_as(fmt, name, content_type, size=(300, 200)):
    """A noisy picture saved as ``fmt`` (HEIF is an iPhone's HEIC)."""
    out = io.BytesIO()
    Image.effect_noise(size, 60).convert("RGB").save(out, format=fmt)
    return SimpleUploadedFile(name, out.getvalue(), content_type=content_type)


def raw_bmp(width, height, name="big.bmp"):
    """An uncompressed picture of known size: width * height * 3 bytes."""
    out = io.BytesIO()
    Image.frombytes("RGB", (width, height), os.urandom(width * height * 3)).save(out, format="BMP")
    return SimpleUploadedFile(name, out.getvalue(), content_type="image/bmp")


PICTURE_TYPES = [
    ("HEIF", "IMG_0001.HEIC", "image/heic"), ("AVIF", "a.avif", "image/avif"), ("GIF", "a.gif", "image/gif"),
    ("BMP", "a.bmp", "image/bmp"), ("TIFF", "a.tif", "image/tiff"), ("JPEG", "a.jpeg", "image/jpeg"),
    ("PNG", "a.png", "image/png"), ("WEBP", "a.webp", "image/webp"),
]


class BusinessBase(BaseTest):
    """Files go to a throwaway folder, never the real media folder or Cloudinary."""

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.media = folder.name
        override = override_settings(MEDIA_ROOT=folder.name, STORAGES=LOCAL_FILES)
        override.enable()
        self.addCleanup(override.disable)

    def owner(self, plan=None, on=True, **page):
        user = self.make_user()
        self.card = self.make_card(user, business_name="Ama Fabrics")
        self.subscribe(user, plan or self.pro)
        self.card.refresh_from_db()  # subscribing activated it; saving the stale copy would put it back to draft
        self.page = BusinessPage.objects.create(owner=user, is_on=on, **page)
        return user

    def add_products(self, count, prefix="Item"):
        BusinessProduct.objects.bulk_create(
            BusinessProduct(page=self.page, image=f"products/{prefix}{n}.webp", title=f"{prefix} {n}", position=n)
            for n in range(count)
        )


class ImageSquashTests(BusinessBase):
    def test_a_big_noisy_picture_ends_up_at_35_kb_or_less(self):
        upload = picture((1400, 1000))
        self.assertGreater(upload.size, 500_000)
        result = process_image(upload, folder="products", max_px=1000)
        self.assertEqual(PICTURE_BYTES, 35 * 1024)
        self.assertLessEqual(result.size, PICTURE_BYTES)
        image = Image.open(io.BytesIO(result.read()))
        self.assertEqual(image.format, "WEBP")
        self.assertLessEqual(max(image.size), 1000)

    def test_a_small_plain_picture_is_left_sharp(self):
        out = io.BytesIO()
        Image.new("RGB", (400, 300), "#0048A9").save(out, format="PNG")
        result = process_image(SimpleUploadedFile("p.png", out.getvalue(), "image/png"), folder="products", max_px=1000)
        self.assertLessEqual(result.size, PICTURE_BYTES)
        self.assertEqual(Image.open(io.BytesIO(result.read())).size, (400, 300))

    def test_every_kind_of_upload_is_squeezed(self):
        for folder, max_px in (("avatars", 640), ("gallery", 1600), ("covers", 1600)):
            with self.subTest(folder):
                self.assertLessEqual(process_image(picture((1600, 900)), folder=folder, max_px=max_px).size, PICTURE_BYTES)

    def test_small_copies_are_asked_of_cloudinary_only(self):
        url = "https://res.cloudinary.com/x/image/upload/v1/products/a.webp"
        self.assertEqual(small_picture(url, 400), "https://res.cloudinary.com/x/image/upload/c_limit,w_400,q_auto/v1/products/a.webp")
        for other in ("", "/media/products/a.webp", "https://example.com/image/upload/a.webp"):
            self.assertEqual(small_picture(other, 400), other)

    def test_old_big_pictures_are_reported_and_only_shrunk_when_asked(self):
        item = GalleryImage(title="Old")
        item.image.save("gallery/old.png", picture((900, 700)))
        old = item.image.name
        call_command("shrink_pictures", stdout=io.StringIO())
        item.refresh_from_db()
        self.assertEqual(item.image.name, old)
        call_command("shrink_pictures", apply=True, stdout=io.StringIO())
        item.refresh_from_db()
        self.assertNotEqual(item.image.name, old)
        self.assertLessEqual(item.image.size, PICTURE_BYTES)
        self.assertTrue(item.image.storage.exists(old))  # the old file is kept

    def test_something_that_is_not_a_picture_is_refused(self):
        from django.core.exceptions import ValidationError

        fake = SimpleUploadedFile("evil.png", b"<script>alert(1)</script>", "image/png")
        with self.assertRaises(ValidationError):
            process_image(fake, folder="products")

    def test_every_common_picture_type_is_accepted_and_saved_as_webp_within_the_limit(self):
        for fmt, name, content_type in PICTURE_TYPES:
            with self.subTest(fmt):
                result = process_image(picture_as(fmt, name, content_type), folder="products", max_px=1000)
                self.assertLessEqual(result.size, PICTURE_BYTES)
                self.assertEqual(Image.open(io.BytesIO(result.read())).format, "WEBP")

    def test_a_picture_is_judged_by_what_is_in_it_not_by_its_name(self):
        result = process_image(picture_as("HEIF", "holiday.jpg", "image/jpeg"), folder="products")
        self.assertEqual(Image.open(io.BytesIO(result.read())).format, "WEBP")

    def test_the_picture_field_takes_heic_and_the_file_picker_offers_it(self):
        from apps.core.fields import PictureField

        field = PictureField()
        field.clean(picture_as("HEIF", "IMG_0001.HEIC", "image/heic"))
        self.assertEqual(field.widget.attrs["accept"], "image/*,.heic,.heif,.avif")


class PlanAllowanceTests(BusinessBase):
    def test_professional_gets_fifty_products_business_unlimited_basic_none(self):
        self.assertEqual((self.pro.allow_business_page, self.pro.max_products), (True, 50))
        self.assertEqual((self.business.allow_business_page, self.business.max_products), (True, None))
        self.assertFalse(self.basic.allow_business_page)

    def test_pricing_lists_the_business_page(self):
        rows = dict((text, on) for on, text in self.pro.feature_rows())
        self.assertTrue(rows["Business page with up to 50 products"])
        self.assertIn("Business page with unlimited products", [t for _, t in self.business.feature_rows()])
        self.assertFalse(dict((text, on) for on, text in self.basic.feature_rows())["Business page for your products"])

    def test_basic_sees_an_upgrade_message_and_cannot_add_anything(self):
        user = self.make_user()
        self.make_card(user)
        self.subscribe(user, self.basic)
        self.client.force_login(user)
        page = self.client.get("/dashboard/business/")
        self.assertContains(page, "Business pages come with Professional and Business")
        self.assertEqual(self.client.get("/dashboard/business/products/add/").status_code, 404)
        self.assertFalse(BusinessPage.objects.exists())

    def test_basic_can_add_any_number_of_social_links(self):
        user = self.make_user()
        card = self.make_card(user)
        self.subscribe(user, self.basic)
        card.refresh_from_db()
        self.client.force_login(user)
        for n in range(8):  # Basic used to stop at five
            self.client.post("/dashboard/links/", {"platform": "instagram", "url": f"https://instagram.com/ama{n}"})
        self.assertEqual(card.social_links.count(), 8)
        self.assertNotContains(self.client.get("/dashboard/links/"), "Upgrade for unlimited")

    def test_the_menu_has_a_business_page_link(self):
        self.client.force_login(self.owner())
        self.assertContains(self.client.get("/dashboard/"), 'href="/dashboard/business/"')


class DashboardTests(BusinessBase):
    def setUp(self):
        super().setUp()
        self.user = self.owner(on=False)
        self.client.force_login(self.user)

    def add_product(self, **data):
        fields = {"title": "Kente stole", "price": "GHS 120", "description": "Handwoven.", "image": picture()}
        fields.update(data)
        return self.client.post("/dashboard/business/products/add/", fields)

    def test_a_product_picture_is_saved_at_35_kb_or_less(self):
        response = self.add_product()
        self.assertRedirects(response, "/dashboard/business/", fetch_redirect_response=False)
        product = BusinessProduct.objects.get()
        self.assertEqual((product.title, product.price), ("Kente stole", "GHS 120"))
        self.assertLessEqual(product.image.size, PICTURE_BYTES)
        self.assertTrue(product.image.name.endswith(".webp"))

    def test_an_iphone_photo_and_other_types_are_accepted_for_the_cover_and_the_extra_pictures(self):
        self.add_product(
            image=picture_as("HEIF", "IMG_0001.HEIC", "image/heic"),
            more=[picture_as("GIF", "a.gif", "image/gif"), picture_as("AVIF", "a.avif", "image/avif")],
        )
        product = BusinessProduct.objects.get()
        self.assertTrue(product.image.name.endswith(".webp"))
        self.assertLessEqual(product.image.size, PICTURE_BYTES)
        self.assertEqual(product.photos.count(), 2)

    def test_a_phone_sized_photo_over_5_mb_is_accepted_and_one_over_10_mb_is_refused(self):
        big = raw_bmp(1500, 1300)
        self.assertGreater(big.size, 5 * 1024 * 1024)
        self.assertRedirects(self.add_product(image=big), "/dashboard/business/", fetch_redirect_response=False)
        huge = raw_bmp(1900, 1900)
        self.assertGreater(huge.size, 10 * 1024 * 1024)
        self.assertContains(self.add_product(title="Too big", image=huge), "That image is larger than 10 MB.")
        self.assertEqual(BusinessProduct.objects.count(), 1)

    def test_the_30_kb_sentence_is_gone_and_the_picker_offers_every_picture(self):
        for url in ("/dashboard/business/", "/dashboard/business/products/add/"):
            page = self.client.get(url)
            self.assertNotContains(page, "30 KB")
        self.assertContains(self.client.get("/dashboard/business/"), "Each product can have up to 5 pictures.")
        add = self.client.get("/dashboard/business/products/add/")
        self.assertContains(add, 'accept="image/*,.heic,.heif,.avif"', count=2)  # the cover and the extra pictures

    def test_a_picture_is_needed_for_a_new_product(self):
        response = self.add_product(image="")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(BusinessProduct.objects.exists())

    def test_a_file_that_is_not_a_picture_is_refused(self):
        response = self.add_product(image=SimpleUploadedFile("x.png", b"not an image", "image/png"))
        self.assertContains(response, "Upload a valid image.")
        self.assertFalse(BusinessProduct.objects.exists())

    def test_price_and_description_are_optional(self):
        self.add_product(price="", description="")
        self.assertEqual(BusinessProduct.objects.get().price, "")

    def test_professional_stops_at_fifty_products(self):
        self.add_products(50)
        response = self.add_product(title="One too many")
        self.assertRedirects(response, "/dashboard/business/", fetch_redirect_response=False)
        self.assertEqual(BusinessProduct.objects.count(), 50)
        self.assertContains(self.client.get("/dashboard/business/"), "You have used all 50 places here.")

    def test_business_has_no_limit_on_products(self):
        subscription = self.user.subscription
        subscription.plan = self.business
        subscription.save()
        self.add_products(60)  # more than Professional allows
        response = self.add_product(title="Number sixty-one")
        self.assertRedirects(response, "/dashboard/business/", fetch_redirect_response=False)
        self.assertEqual(BusinessProduct.objects.count(), 61)
        page = self.client.get("/dashboard/business/")
        self.assertContains(page, "61 added, no limit")
        self.assertNotContains(page, "You have used all")
        self.assertEqual(len(self.client.get(f"/b/{self.card.slug}").context["products"]), 61)

    def test_editing_without_a_new_picture_keeps_the_old_one_and_a_new_one_replaces_it(self):
        self.add_product()
        product = BusinessProduct.objects.get()
        old = product.image.name
        url = f"/dashboard/business/products/{product.pk}/edit/"
        self.client.post(url, {"title": "Kente scarf", "price": "GHS 90", "description": ""})
        product.refresh_from_db()
        self.assertEqual((product.title, product.image.name), ("Kente scarf", old))
        self.client.post(url, {"title": "Kente scarf", "price": "GHS 90", "description": "", "image": picture((600, 600))})
        product.refresh_from_db()
        self.assertNotEqual(product.image.name, old)
        self.assertFalse(product.image.storage.exists(old))
        self.assertLessEqual(product.image.size, PICTURE_BYTES)

    def test_removing_a_product_deletes_all_its_pictures(self):
        self.add_product(more=[picture((300, 300))])
        product = BusinessProduct.objects.get()
        names = [product.image.name, product.photos.get().image.name]
        self.client.post(f"/dashboard/business/products/{product.pk}/delete/")
        self.assertFalse(BusinessProduct.objects.exists())
        self.assertFalse(ProductPhoto.objects.exists())
        for name in names:
            self.assertFalse(product.image.storage.exists(name))

    def test_a_product_takes_more_pictures_each_at_35_kb_or_less(self):
        self.add_product(more=[picture((400, 400)), picture((400, 400)), picture((400, 400))])
        product = BusinessProduct.objects.get()
        self.assertEqual(product.photos.count(), 3)
        for photo in product.photos.all():
            self.assertLessEqual(photo.image.size, PICTURE_BYTES)
            self.assertTrue(photo.image.name.endswith(".webp"))

    def test_five_pictures_is_the_most_a_product_can_have(self):
        response = self.add_product(more=[picture((200, 200)) for _ in range(5)])
        self.assertContains(response, "A product can have 5 pictures. You can add 4 more here.")
        self.assertFalse(BusinessProduct.objects.exists())
        self.add_product(more=[picture((200, 200)) for _ in range(4)])
        product = BusinessProduct.objects.get()
        self.assertEqual(product.photos.count(), 4)
        url = f"/dashboard/business/products/{product.pk}/edit/"
        response = self.client.post(url, {"title": "Kente stole", "price": "", "description": "", "more": [picture((200, 200))]})
        self.assertContains(response, "You can add 0 more here.")
        self.assertEqual(product.photos.count(), 4)

    def test_make_cover_swaps_the_pictures_and_removing_the_cover_promotes_the_next(self):
        self.add_product(more=[picture((200, 200)), picture((200, 200))])
        product = BusinessProduct.objects.get()
        first, second = product.photos.all()
        cover, first_name, second_name = product.image.name, first.image.name, second.image.name
        base = f"/dashboard/business/products/{product.pk}/pictures"
        self.client.post(f"{base}/{first.pk}/cover/")
        product.refresh_from_db()
        first.refresh_from_db()
        self.assertEqual((product.image.name, first.image.name), (first_name, cover))
        self.client.post(f"{base}/cover/remove/")  # the first extra picture, now holding the old cover, steps up
        product.refresh_from_db()
        self.assertEqual(product.image.name, cover)
        self.assertFalse(product.image.storage.exists(first_name))
        self.assertEqual([p.image.name for p in product.photos.all()], [second_name])
        self.client.post(f"{base}/{second.pk}/remove/")
        self.assertFalse(product.photos.exists())
        self.assertFalse(product.image.storage.exists(second_name))
        self.assertEqual(self.client.post(f"{base}/cover/remove/").status_code, 404)  # the only picture cannot go

    def test_another_owners_product_pictures_cannot_be_touched(self):
        self.add_product(more=[picture((200, 200))])
        product = BusinessProduct.objects.get()
        photo = product.photos.get()
        self.client.force_login(self.make_user(email="other@example.com"))
        self.assertEqual(self.client.post(f"/dashboard/business/products/{product.pk}/pictures/{photo.pk}/remove/").status_code, 404)
        self.assertTrue(ProductPhoto.objects.filter(pk=photo.pk).exists())

    def test_services_and_reviews(self):
        self.client.post("/dashboard/business/services/add/", {"title": "Tailoring", "description": "Made to measure."})
        self.client.post("/dashboard/business/reviews/add/", {"author": "Efua", "text": "Lovely cloth.", "rating": "5"})
        self.client.post("/dashboard/business/reviews/add/", {"author": "Kojo", "text": "Quick delivery.", "rating": ""})
        self.assertEqual(BusinessService.objects.get().title, "Tailoring")
        self.assertEqual(list(BusinessReview.objects.values_list("author", "rating")), [("Efua", 5), ("Kojo", None)])
        self.assertEqual(BusinessReview.objects.first().stars, "★★★★★")
        self.assertEqual(BusinessReview.objects.last().stars, "☆☆☆☆☆")

    def test_services_and_reviews_have_a_ceiling_too(self):
        BusinessService.objects.bulk_create(BusinessService(page=self.page, title=f"S{n}") for n in range(MAX_SERVICES))
        BusinessReview.objects.bulk_create(BusinessReview(page=self.page, author="A", text="T") for _ in range(MAX_REVIEWS))
        self.client.post("/dashboard/business/services/add/", {"title": "One more"})
        self.client.post("/dashboard/business/reviews/add/", {"author": "B", "text": "One more"})
        self.assertEqual(BusinessService.objects.count(), MAX_SERVICES)
        self.assertEqual(BusinessReview.objects.count(), MAX_REVIEWS)

    def test_the_page_details_save_and_the_switch_works(self):
        response = self.client.post("/dashboard/business/", {
            "is_on": "on", "tagline": "Cloth from Cape Coast", "about": "We weave.", "hours": "Mon–Fri 8am–6pm",
        })
        self.assertRedirects(response, "/dashboard/business/", fetch_redirect_response=False)
        self.page.refresh_from_db()
        self.assertTrue(self.page.is_on)
        self.assertEqual(self.page.tagline, "Cloth from Cape Coast")

    def test_nobody_can_touch_another_customers_items(self):
        self.add_product()
        product = BusinessProduct.objects.get()
        other = self.make_user("other@example.com")
        self.make_card(other)
        self.subscribe(other, self.pro)
        self.client.force_login(other)
        self.assertEqual(self.client.get(f"/dashboard/business/products/{product.pk}/edit/").status_code, 404)
        self.assertEqual(self.client.post(f"/dashboard/business/products/{product.pk}/delete/").status_code, 404)
        self.assertEqual(self.client.get("/dashboard/business/nonsense/add/").status_code, 404)
        self.assertTrue(BusinessProduct.objects.filter(pk=product.pk).exists())


class PublicPageTests(BusinessBase):
    def test_a_shop_page_keeps_its_blue_while_the_contact_card_starts_gold(self):
        self.owner()
        self.assertEqual(self.client.get(f"/c/{self.card.slug}").context["pal"]["accent"], "#9C7A35")
        self.assertEqual(self.client.get(f"/b/{self.card.slug}").context["pal"]["accent"], "#0048A9")
        self.card.accent = "#8805A9"  # a colour the owner picked shows on both
        self.card.save()
        self.assertEqual(self.client.get(f"/b/{self.card.slug}").context["pal"]["accent"], "#8805A9")

    def test_each_size_carries_its_own_price_and_order_message(self):
        self.owner()
        self.card.whatsapp = "+233542930933"
        self.card.save()
        product = BusinessProduct.objects.create(
            page=self.page, image="products/a.webp", title="Wrap dress", price="GHS 140", sizes="M, L\n2XL = GHS 160",
        )
        self.assertEqual(product.size_options(), [("M", "GHS 140"), ("L", "GHS 140"), ("2XL", "GHS 160")])
        response = self.client.get(f"/b/{self.card.slug}")
        self.assertContains(response, 'value="2XL"')
        bigger = response.context["products"][0].options[2]
        self.assertIn(quote("Wrap dress, size 2XL (GHS 160)", safe=""), bigger["buy_url"])

    def test_a_colour_name_stays_with_its_picture_and_the_shop_page_offers_it(self):
        user = self.owner()
        product = BusinessProduct.objects.create(page=self.page, image="products/a.webp", title="Wrap dress")
        ProductPhoto.objects.create(product=product, image="products/b.webp")
        self.client.force_login(user)
        self.client.post(f"/dashboard/business/products/{product.pk}/edit/", {"title": "Wrap dress", "colours": "Pink, Red"})
        product.refresh_from_db()
        self.assertEqual(
            [(c["name"], c["url"]) for c in product.colour_choices()],
            [("Pink", "/media/products/a.webp"), ("Red", "/media/products/b.webp")],
        )
        page = self.client.get(f"/b/{self.card.slug}")
        self.assertContains(page, 'value="Red"')
        self.assertContains(page, 'data-note="Colour: Red"')
        self.client.post(f"/dashboard/business/products/{product.pk}/pictures/{product.photos.get().pk}/cover/")
        product.refresh_from_db()
        self.assertEqual((product.image.name, product.colour), ("products/b.webp", "Red"))
        self.assertEqual(product.photos.get().colour, "Pink")

    def test_a_page_that_is_off_is_not_found_for_visitors_but_the_owner_can_preview_it(self):
        user = self.owner(on=False, tagline="Cloth from Cape Coast")
        self.assertEqual(self.client.get(f"/b/{self.card.slug}").status_code, 404)
        self.client.force_login(user)
        page = self.client.get(f"/b/{self.card.slug}")
        self.assertContains(page, "Only you can see this page.")
        self.assertContains(page, "Cloth from Cape Coast")

    def test_everything_the_owner_wrote_shows_up(self):
        self.owner(tagline="Cloth from Cape Coast", about="We weave kente.", hours="Mon–Fri 8am–6pm")
        BusinessProduct.objects.create(page=self.page, image="products/a.webp", title="Kente stole", price="GHS 120", description="Handwoven.")
        BusinessService.objects.create(page=self.page, title="Tailoring", description="Made to measure.")
        BusinessReview.objects.create(page=self.page, author="Efua", text="Lovely cloth.", rating=4)
        page = self.client.get(f"/b/{self.card.slug}")
        for text in ("Ama Fabrics", "Cloth from Cape Coast", "We weave kente.", "Mon–Fri 8am–6pm", "Kente stole", "GHS 120",
                     "Handwoven.", "Tailoring", "Made to measure.", "Lovely cloth.", "Efua", "★★★★☆", "4 out of 5 stars"):
            self.assertContains(page, text)
        self.assertContains(page, "/media/products/a.webp")
        self.assertContains(page, "Send an enquiry")

    def test_a_product_with_more_pictures_lists_them_for_the_arrows_and_a_one_picture_product_does_not(self):
        self.owner()
        many = BusinessProduct.objects.create(page=self.page, image="products/a.webp", title="Kente stole")
        ProductPhoto.objects.create(product=many, image="products/b.webp", position=0)
        ProductPhoto.objects.create(product=many, image="products/c.webp", position=1)
        BusinessProduct.objects.create(page=self.page, image="products/d.webp", title="Plain cloth")
        page = self.client.get(f"/b/{self.card.slug}")
        self.assertContains(page, "data-more=", count=1)
        self.assertContains(page, "&quot;/media/products/b.webp&quot;,")
        self.assertContains(page, "&quot;/media/products/c.webp&quot;")
        self.assertContains(page, "data-d-prev")

    def test_empty_sections_are_left_out(self):
        self.owner()
        page = self.client.get(f"/b/{self.card.slug}")
        for heading in ("About us", "Products", "Services", "What customers say", "Opening hours"):
            self.assertNotContains(page, f">{heading}<")

    def test_only_as_many_products_as_the_plan_allows_are_shown(self):
        self.owner()
        Plan.objects.filter(pk=self.pro.pk).update(max_products=10)  # staff can set any number
        self.add_products(12)
        page = self.client.get(f"/b/{self.card.slug}")
        self.assertContains(page, "Item 9<")
        self.assertNotContains(page, "Item 10<")

    def test_a_plan_with_no_product_limit_shows_every_product(self):
        self.owner(plan=self.business)
        self.add_products(12)
        page = self.client.get(f"/b/{self.card.slug}")
        self.assertContains(page, "Item 11<")

    def test_the_logo_comes_from_the_card_and_falls_back_to_the_photo(self):
        self.owner()
        self.card.avatar = "avatars/me.webp"
        self.card.save()
        self.assertContains(self.client.get(f"/b/{self.card.slug}"), "/media/avatars/me.webp")
        self.card.logo = "logos/ama.webp"
        self.card.save()
        page = self.client.get(f"/b/{self.card.slug}")
        self.assertContains(page, "/media/logos/ama.webp")
        self.assertNotContains(page, "/media/avatars/me.webp")

    def test_a_plan_without_business_pages_shows_nothing(self):
        self.owner()
        sub = self.card.owner.subscription
        sub.plan = self.basic
        sub.save()
        self.assertEqual(self.client.get(f"/b/{self.card.slug}").status_code, 404)

    def test_an_expired_plan_shows_the_inactive_notice(self):
        from datetime import timedelta

        from django.utils import timezone

        self.owner()
        sub = self.card.owner.subscription
        sub.expires_at = timezone.now() - timedelta(days=90)  # well past the grace period
        sub.save()
        self.assertContains(self.client.get(f"/b/{self.card.slug}"), "currently inactive")

    def test_an_old_link_redirects_to_the_new_one(self):
        from apps.cards.services import change_slug

        self.owner()
        old = self.card.slug
        change_slug(self.card, "ama-fabrics")
        response = self.client.get(f"/b/{old}")
        self.assertRedirects(response, "/b/ama-fabrics", status_code=301, fetch_redirect_response=False)

    def test_a_card_nobody_has_set_up_has_no_business_page(self):
        from apps.cards.models import Card

        card = Card.objects.create(owner=None, slug="zz9plural", full_name="")
        self.assertEqual(self.client.get(f"/b/{card.slug}").status_code, 404)


class CardButtonTests(BusinessBase):
    def test_explore_business_appears_on_the_card_when_the_page_is_on(self):
        self.owner()
        page = self.client.get(f"/c/{self.card.slug}")
        self.assertContains(page, "Explore Business")
        self.assertContains(page, f'href="/b/{self.card.slug}"')

    def test_no_button_while_the_page_is_off_or_the_plan_has_none(self):
        self.owner(on=False)
        self.assertNotContains(self.client.get(f"/c/{self.card.slug}"), "Explore Business")
        self.page.is_on = True
        self.page.save()
        sub = self.card.owner.subscription
        sub.plan = self.basic
        sub.save()
        self.assertNotContains(self.client.get(f"/c/{self.card.slug}"), "Explore Business")

    def test_every_card_on_a_team_plan_points_to_the_one_company_page(self):
        from apps.cards.services import create_card

        user = self.owner(plan=self.business)
        second = create_card(user, "Kofi Boateng")
        for card in (self.card, second):
            self.assertContains(self.client.get(f"/c/{card.slug}"), f'href="/b/{self.card.slug}"')
        self.assertEqual(self.client.get(f"/b/{second.slug}").status_code, 200)

    def test_the_shared_card_still_carries_its_contact_details_after_the_split(self):
        self.owner()
        self.card.email = "ama@example.com"
        self.card.whatsapp = "+233244123456"
        self.card.save()
        for url in (f"/c/{self.card.slug}", f"/b/{self.card.slug}"):
            page = self.client.get(url)
            self.assertContains(page, "mailto:ama@example.com")
            self.assertContains(page, "https://wa.me/233244123456")


class EnquiryTests(BusinessBase):
    def setUp(self):
        super().setUp()
        self.owner()
        self.url = f"/b/{self.card.slug}/enquire"
        self.data = {"name": "Yaw", "phone": "0244123456", "email": "yaw@example.com", "note": "Do you ship to Kumasi?", "consent": "1"}

    def test_an_enquiry_reaches_the_owner_by_email_and_in_their_contacts(self):
        response = self.client.post(self.url, self.data)
        self.assertRedirects(response, f"/b/{self.card.slug}", fetch_redirect_response=False)
        lead = Lead.objects.get()
        self.assertEqual((lead.source, lead.card_id, lead.note), ("business", self.card.pk, "Do you ship to Kumasi?"))
        self.assertEqual(mail.outbox[-1].to, ["kwame@example.com"])
        self.assertEqual(mail.outbox[-1].subject, "New enquiry from Yaw")
        self.assertIn("Do you ship to Kumasi?", mail.outbox[-1].body)
        self.client.force_login(self.card.owner)
        contacts = self.client.get("/dashboard/contacts/")
        self.assertContains(contacts, "Yaw")
        self.assertContains(contacts, "BUSINESS")

    def test_the_visitor_is_thanked_by_business_name(self):
        page = self.client.post(self.url, self.data, follow=True)
        self.assertContains(page, "Thank you. Ama Fabrics has your enquiry.")

    def test_a_message_and_a_way_to_reply_are_needed(self):
        for bad in ({**self.data, "note": ""}, {**self.data, "phone": "", "email": ""}):
            response = self.client.post(self.url, bad)
            self.assertEqual(response.status_code, 400)
        self.assertFalse(Lead.objects.exists())

    def test_an_enquiry_needs_the_privacy_box_ticked(self):
        data = {key: value for key, value in self.data.items() if key != "consent"}
        response = self.client.post(self.url, data)
        self.assertContains(response, "Please tick the box to agree before sending your details.", status_code=400)
        self.assertFalse(Lead.objects.exists())

    def test_robots_get_a_thank_you_and_nothing_is_saved(self):
        response = self.client.post(self.url, {**self.data, "website_url": "http://spam.example"})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Lead.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_the_same_visitor_can_send_three_an_hour(self):
        for _ in range(5):
            self.client.post(self.url, self.data)
        self.assertEqual(Lead.objects.count(), 3)

    def test_enquiries_can_be_switched_off_for_the_whole_site(self):
        site = SiteSettings.load()
        site.leads_enabled = False
        site.save()
        self.assertNotContains(self.client.get(f"/b/{self.card.slug}"), "Send an enquiry")
        self.client.post(self.url, self.data)
        self.assertFalse(Lead.objects.exists())

    def test_the_form_is_not_open_while_the_page_is_off(self):
        self.page.is_on = False
        self.page.save()
        self.assertEqual(self.client.post(self.url, self.data).status_code, 404)
        self.assertFalse(Lead.objects.exists())

    def test_only_post_is_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)


class LandingPageTests(BusinessBase):
    """The home page keeps to short text and has no Business pages section; the sample page is linked from the plans."""

    def test_the_home_page_has_no_business_pages_section_or_menu_link(self):
        page = self.client.get("/")
        self.assertNotContains(page, 'id="business-pages"')
        self.assertNotContains(page, "Show what you sell")
        self.assertNotContains(page, 'src="/demo/business"')
        self.assertNotContains(page, "#business-pages")  # the menus and the plan cards no longer point at it
        self.assertContains(self.client.get("/pricing"), 'href="/demo/business">See a sample</a>', count=2)

    def test_the_home_page_text_is_short(self):
        page = self.client.get("/")
        for gone in ("Whatever they have in their hand", "You only pay when you are happy with how it looks",
                     "Every plan includes your permanent link", "Create your card in minutes. Preview it free"):
            self.assertNotContains(page, gone)
        self.assertContains(page, "Share by link, QR code or NFC tap. Update your details any time.")

    def test_the_home_page_tells_about_the_shop_page(self):
        page = self.client.get("/")
        self.assertContains(page, "Add a shop page and take orders on WhatsApp.")
        self.assertContains(page, 'id="services"')
        self.assertContains(page, "From sign-up to shared in five steps.")
        self.assertContains(page, 'class="step"', count=5)  # the shop page is the fourth step
        self.assertContains(page, "How do customers order from my shop page?")
        self.assertContains(self.client.get("/faq"), "Can shoppers find my shop without my card?")
        self.assertNotContains(self.client.get("/nfc-cards"), "How do customers order from my shop page?")
        self.assertContains(self.client.get("/", HTTP_ACCEPT_LANGUAGE="fr"), "Ajoutez une page boutique et recevez vos commandes sur WhatsApp.")

    def test_the_landing_gallery_drifts_on_its_own_one_design_every_six_seconds(self):
        GalleryImage.objects.create(image="gallery/flyer.jpg", title="Flyer design", description="A flyer", is_published=True)
        page = self.client.get("/")
        self.assertContains(page, 'data-drift="true" data-interval="6000"')

    def test_the_sample_page_is_the_real_template_with_no_made_up_prices_or_reviews(self):
        GalleryImage.objects.create(image="gallery/flyer.jpg", title="Flyer design", description="A flyer", is_published=True)
        page = self.client.get("/demo/business")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Logos and brand identity")
        self.assertContains(page, "Flyer design")
        self.assertNotContains(page, "What customers say")
        self.assertNotContains(page, "biz-price")
        self.assertNotContains(page, "Report this card")  # a sample cannot be reported
        self.assertContains(page, 'name="robots" content="noindex, nofollow"')

    def test_only_the_sample_page_may_be_shown_inside_another_page(self):
        self.assertEqual(self.client.get("/demo/business").headers["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(self.client.get("/").headers["X-Frame-Options"], "DENY")

    def test_the_shop_redesign_review_page_is_gone_and_the_phone_demo_keeps_the_old_template(self):
        self.assertEqual(self.client.get("/demo/shop-redesign").status_code, 404)
        self.assertNotContains(self.client.get("/demo/business"), "s2-cover")

    def test_the_faq_explains_business_pages_and_names_the_plans(self):
        page = self.client.get("/faq")
        self.assertContains(page, "What is a business page?")
        self.assertContains(page, "A business page comes with Professional (up to 50 products), Business (unlimited products).")
        self.assertNotContains(self.client.get("/nfc-cards"), "What is a business page?")

    def test_the_plan_cards_point_out_the_business_page_and_link_to_the_sample(self):
        page = self.client.get("/pricing")
        self.assertContains(page, 'class="is-highlight"', count=2)  # Professional and Business, not Basic
        self.assertContains(page, "See a sample", count=2)


def size_of(file):
    """(width, height) of a saved or freshly processed picture."""
    with file.open("rb") as handle:
        return Image.open(handle).size


class OwnerEditorTests(BusinessBase):
    """The cover, gallery, leader and team: saved, cut to shape, capped, and cleaned up after."""

    def setUp(self):
        super().setUp()
        self.user = self.owner(on=True)
        self.client.force_login(self.user)

    def save_page(self, **data):
        fields = {"is_on": "on", "in_marketplace": "on", "tagline": "Cloth from Cape Coast", "about": "We weave.", "hours": ""}
        fields.update(data)
        return self.client.post("/dashboard/business/", fields)

    def test_a_picture_is_cut_to_a_shape_from_the_middle_and_one_that_already_fits_is_left_alone(self):
        self.assertEqual(size_of(process_image(picture((800, 200)), folder="x", ratio=(1, 1))), (200, 200))
        self.assertEqual(size_of(process_image(picture((200, 800)), folder="x", ratio=(16, 9))), (200, 112))
        self.assertEqual(size_of(process_image(picture((320, 180)), folder="x", ratio=(16, 9))), (320, 180))
        self.assertEqual(size_of(process_image(picture((150, 350)), folder="x")), (150, 350))  # no shape asked: untouched

    def test_a_cover_is_cut_to_the_wide_shape_and_replacing_or_removing_it_deletes_the_old_file(self):
        self.assertRedirects(self.save_page(cover=picture((450, 900))), "/dashboard/business/", fetch_redirect_response=False)
        self.page.refresh_from_db()
        width, height = size_of(self.page.cover)
        self.assertAlmostEqual(width / height, 16 / 9, delta=0.03)
        self.assertLessEqual(self.page.cover.size, PICTURE_BYTES)
        first = self.page.cover.name
        self.save_page(tagline="Changed")  # no file posted: the cover stays
        self.page.refresh_from_db()
        self.assertEqual((self.page.cover.name, self.page.tagline), (first, "Changed"))
        self.save_page(cover=picture((800, 450)))
        self.page.refresh_from_db()
        second = self.page.cover.name
        self.assertNotEqual(second, first)
        self.assertFalse(self.page.cover.storage.exists(first))
        self.save_page(remove_cover="on")
        self.page.refresh_from_db()
        self.assertFalse(self.page.cover)
        self.assertFalse(self.page.cover.storage.exists(second))

    def test_the_leader_is_saved_with_a_portrait_cut_to_four_by_five(self):
        self.save_page(leader_name="Ama Mensah", leader_title="Founder", leader_bio="Thirty years of weaving.", leader_photo=picture((900, 450)))
        self.page.refresh_from_db()
        self.assertEqual((self.page.leader_name, self.page.leader_title), ("Ama Mensah", "Founder"))
        width, height = size_of(self.page.leader_photo)
        self.assertAlmostEqual(width / height, 4 / 5, delta=0.03)
        photo = self.page.leader_photo.name
        self.save_page(leader_name="Ama Mensah", remove_leader_photo="on")
        self.page.refresh_from_db()
        self.assertFalse(self.page.leader_photo)
        self.assertFalse(self.page.leader_photo.storage.exists(photo))

    def test_gallery_pictures_keep_their_own_shape_take_a_caption_and_kind_and_stop_at_thirty(self):
        self.client.post("/dashboard/business/gallery/add/", {"image": picture((900, 300)), "caption": "Opening day", "kind": "event"})
        item = BusinessPicture.objects.get()
        self.assertEqual((item.caption, item.kind), ("Opening day", "event"))
        width, height = size_of(item.image)
        self.assertAlmostEqual(width / height, 3, delta=0.05)  # the gallery is free-shaped: nothing is cut
        self.assertLessEqual(item.image.size, PICTURE_BYTES)
        self.client.post(f"/dashboard/business/gallery/{item.pk}/edit/", {"caption": "Renamed", "kind": "product"})
        item.refresh_from_db()
        self.assertEqual((item.caption, item.kind), ("Renamed", "product"))
        self.assertTrue(item.image.name.endswith(".webp"))
        BusinessPicture.objects.bulk_create(BusinessPicture(page=self.page, image=f"gallery/{n}.webp") for n in range(MAX_PICTURES - 1))
        self.client.post("/dashboard/business/gallery/add/", {"image": picture((300, 300)), "kind": "product"})
        self.assertEqual(BusinessPicture.objects.count(), MAX_PICTURES)
        self.assertContains(self.client.get("/dashboard/business/"), f"You have used all {MAX_PICTURES} places here.")

    def test_removing_a_gallery_picture_deletes_its_file(self):
        self.client.post("/dashboard/business/gallery/add/", {"image": picture((300, 300)), "kind": "product"})
        item = BusinessPicture.objects.get()
        storage, name = item.image.storage, item.image.name
        self.assertTrue(storage.exists(name))
        self.client.post(f"/dashboard/business/gallery/{item.pk}/delete/")
        self.assertFalse(BusinessPicture.objects.exists())
        self.assertFalse(storage.exists(name))

    def test_a_gallery_picture_needs_a_file_and_a_non_picture_is_refused(self):
        self.assertEqual(self.client.post("/dashboard/business/gallery/add/", {"kind": "product"}).status_code, 200)
        refused = self.client.post("/dashboard/business/gallery/add/", {"image": SimpleUploadedFile("x.png", b"nope", "image/png"), "kind": "product"})
        self.assertContains(refused, "Upload a valid image.")
        self.assertFalse(BusinessPicture.objects.exists())

    def test_team_members_need_only_a_name_the_photo_is_cut_to_four_by_five_and_there_are_eight_at_most(self):
        self.assertEqual(self.client.post("/dashboard/business/team/add/", {"role": "Weaver"}).status_code, 200)  # no name
        self.client.post("/dashboard/business/team/add/", {"name": "Kojo Asante", "role": "Weaver", "text": "Sixteen years at the loom."})
        self.client.post("/dashboard/business/team/add/", {"name": "Efua Boateng", "photo": picture((800, 400))})
        first, second = BusinessTeamMember.objects.all()
        self.assertEqual((first.initials, bool(first.photo), first.position), ("KA", False, 0))
        width, height = size_of(second.photo)
        self.assertAlmostEqual(width / height, 4 / 5, delta=0.03)
        photo = second.photo.name
        self.client.post(f"/dashboard/business/team/{second.pk}/edit/", {"name": "Efua B.", "remove_photo": "on"})
        second.refresh_from_db()
        self.assertEqual((second.name, bool(second.photo)), ("Efua B.", False))
        self.assertFalse(second.photo.storage.exists(photo))
        BusinessTeamMember.objects.bulk_create(BusinessTeamMember(page=self.page, name=f"P{n}") for n in range(MAX_TEAM - 2))
        self.client.post("/dashboard/business/team/add/", {"name": "One more"})
        self.assertEqual(BusinessTeamMember.objects.count(), MAX_TEAM)

    def test_the_editor_loads_the_crop_box_and_marks_each_picture_box_with_its_shape(self):
        page = self.client.get("/dashboard/business/")
        self.assertContains(page, "js/cropper.js")
        self.assertContains(page, 'data-crop="16:9"')  # the cover
        self.assertContains(page, 'data-crop="4:5"')  # the leader's photo
        for heading in ("Gallery", "Team"):
            self.assertContains(page, f">{heading}<")
        for kind, shape in (("gallery", "free"), ("team", "4:5")):
            add = self.client.get(f"/dashboard/business/{kind}/add/")
            self.assertContains(add, "js/cropper.js")
            self.assertContains(add, f'data-crop="{shape}"')
        self.assertContains(self.client.get("/dashboard/business/"), 'enctype="multipart/form-data"')

    def test_nobody_can_touch_another_owners_gallery_or_team(self):
        self.client.post("/dashboard/business/gallery/add/", {"image": picture((300, 300)), "kind": "product"})
        self.client.post("/dashboard/business/team/add/", {"name": "Kojo Asante"})
        picture_pk, member_pk = BusinessPicture.objects.get().pk, BusinessTeamMember.objects.get().pk
        other = self.make_user("other@example.com")
        self.make_card(other)
        self.subscribe(other, self.pro)
        self.client.force_login(other)
        for url in (f"/dashboard/business/gallery/{picture_pk}/edit/", f"/dashboard/business/team/{member_pk}/edit/"):
            self.assertEqual(self.client.get(url).status_code, 404)
        for url in (f"/dashboard/business/gallery/{picture_pk}/delete/", f"/dashboard/business/team/{member_pk}/delete/"):
            self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual((BusinessPicture.objects.count(), BusinessTeamMember.objects.count()), (1, 1))


class RedesignedPublicPageTests(BusinessBase):
    def test_the_live_page_shows_the_cover_gallery_leader_and_team(self):
        self.owner(leader_name="Ama Mensah", leader_title="Founder", leader_bio="Thirty years of weaving.", cover="covers/c.webp")
        BusinessPicture.objects.create(page=self.page, image="gallery/a.webp", caption="Kente rolls", kind="product")
        BusinessPicture.objects.create(page=self.page, image="gallery/b.webp", caption="Opening day", kind="event")
        BusinessTeamMember.objects.create(page=self.page, name="Kojo Asante", role="Weaver", text="Sixteen years at the loom.")
        page = self.client.get(f"/b/{self.card.slug}")
        for text in ("s2-cover", "/media/covers/c.webp", "s2-marquee", "/media/gallery/a.webp", "Kente rolls", "Opening day",
                     "Leadership", "Ama Mensah", "Founder", "Thirty years of weaving.", "Kojo Asante", "Weaver",
                     "Sixteen years at the loom.", "data-kinds", 'id="s2-grid"', "data-lb"):
            self.assertContains(page, text)

    def test_products_services_and_reviews_get_their_rows_carousel_and_two_running_lanes(self):
        self.owner()
        BusinessProduct.objects.create(page=self.page, image="products/a.webp", title="Kente stole", price="GHS 120")
        BusinessService.objects.create(page=self.page, title="Tailoring", description="Made to measure.")
        BusinessReview.objects.create(page=self.page, author="Efua", text="Lovely cloth.", rating=5)
        one = self.client.get(f"/b/{self.card.slug}")
        for marker in ("data-rows", "data-carousel", "data-lane"):
            self.assertContains(one, marker)
        self.assertNotContains(one, "s2-lane--back")  # one review fills only the first lane
        BusinessReview.objects.create(page=self.page, author="Kojo", text="Quick delivery.", rating=4)
        self.assertContains(self.client.get(f"/b/{self.card.slug}"), "s2-lane--back")

    def test_a_page_with_none_of_the_new_things_leaves_those_sections_out(self):
        self.owner()
        page = self.client.get(f"/b/{self.card.slug}")
        self.assertContains(page, "s2-cover")  # the header is always there, in the card colour
        for marker in ("s2-marquee", "s2-leader", "s2-crew", 'id="s2-grid"', "data-lb", "<img src=\"/media/covers"):
            self.assertNotContains(page, marker)

    def test_the_kind_chips_show_only_when_the_gallery_has_both_products_and_events(self):
        self.owner()
        BusinessPicture.objects.create(page=self.page, image="gallery/a.webp", kind="product")
        BusinessPicture.objects.create(page=self.page, image="gallery/b.webp", kind="product")
        self.assertNotContains(self.client.get(f"/b/{self.card.slug}"), "data-kinds")
        BusinessPicture.objects.create(page=self.page, image="gallery/c.webp", kind="event")
        self.assertContains(self.client.get(f"/b/{self.card.slug}"), "data-kinds")

    def test_a_team_with_no_leader_still_shows_and_a_leader_needs_a_name(self):
        self.owner(leader_title="Founder", leader_bio="Written but no name.")
        self.assertNotContains(self.client.get(f"/b/{self.card.slug}"), "s2-leader")
        BusinessTeamMember.objects.create(page=self.page, name="Kojo Asante")
        page = self.client.get(f"/b/{self.card.slug}")
        self.assertContains(page, "Our team")
        self.assertContains(page, "Kojo Asante")
        self.assertNotContains(page, "s2-leader")
        self.assertNotContains(page, "Written but no name.")

    def test_a_failed_enquiry_shows_the_same_page_with_the_form_open(self):
        self.owner()
        response = self.client.post(f"/b/{self.card.slug}/enquire", {"name": ""})
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "s2-cover", status_code=400)


class SearchEngineTests(BusinessBase):
    def test_robots_txt_keeps_crawlers_out_of_private_areas_and_names_the_sitemap(self):
        page = self.client.get("/robots.txt")
        self.assertEqual(page["Content-Type"], "text/plain; charset=utf-8")
        for path in ("/dashboard/", "/staff/", "/auth/", "/billing/"):
            self.assertContains(page, f"Disallow: {path}")
        self.assertNotContains(page, "Disallow: /\n")  # the public pages stay crawlable
        self.assertContains(page, "Sitemap: http://127.0.0.1:8000/sitemap.xml")

    def test_sitemap_lists_the_public_pages_and_nothing_private(self):
        page = self.client.get("/sitemap.xml")
        self.assertEqual(page["Content-Type"], "application/xml; charset=utf-8")
        for path in ("/", "/pricing", "/nfc-cards", "/faq", "/terms", "/privacy", "/refunds"):
            self.assertContains(page, f"<loc>http://127.0.0.1:8000{path}</loc>")
        self.assertNotContains(page, "/dashboard")
        self.assertNotContains(page, "/demo/")

    def test_marketing_pages_name_their_own_address_as_canonical(self):
        self.assertContains(self.client.get("/pricing"), '<link rel="canonical" href="http://127.0.0.1:8000/pricing">')
