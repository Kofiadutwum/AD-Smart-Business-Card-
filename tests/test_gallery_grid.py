"""The landing page's 'More designs' grid: ten published gallery pictures, picked at random."""

from apps.marketing.models import GalleryImage

from .helpers import BaseTest


class GalleryGridTests(BaseTest):
    def _add(self, count, **extra):
        for n in range(count):
            GalleryImage.objects.create(title=f"Design {n}", image=f"gallery/d{n}.webp", display_order=n, **extra)

    def test_grid_shows_ten_published_pictures_and_never_a_hidden_one(self):
        self._add(14)
        GalleryImage.objects.create(title="Hidden", image="gallery/hidden.webp", is_published=False)
        response = self.client.get("/")
        grid = response.context["gallery_grid"]
        self.assertEqual(len(grid), 10)
        self.assertEqual(len({image.pk for image in grid}), 10)
        self.assertTrue(all(image.is_published for image in grid))
        self.assertContains(response, 'id="more-designs"')
        self.assertContains(response, 'class="gg__btn"', count=10)
        self.assertContains(response, "gg--mixed")  # ten tiles get the large-and-small layout

    def test_a_small_gallery_shows_everything_it_has_in_one_size(self):
        self._add(3)
        response = self.client.get("/")
        self.assertEqual(len(response.context["gallery_grid"]), 3)
        self.assertNotContains(response, "gg--mixed")

    def test_slider_shows_no_title_or_description_under_the_pictures(self):
        self._add(2, description="A grey sentence nobody should see")
        self.assertNotContains(self.client.get("/"), "A grey sentence nobody should see")

    def test_no_gallery_means_no_grid_section(self):
        response = self.client.get("/")
        self.assertEqual(response.context["gallery_grid"], [])
        self.assertNotContains(response, 'id="more-designs"')
