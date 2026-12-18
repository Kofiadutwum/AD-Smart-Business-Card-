import re

from django.test import SimpleTestCase

from apps.cards.services import qr_svg


class QrScalesTests(SimpleTestCase):
    def test_svg_carries_a_viewbox_so_css_scales_it_instead_of_cropping(self):
        for scale in (4, 5, 8, 10):  # the sizes the pages ask for
            tag = qr_svg("https://adsmarttech.com/c/sefa-william-motors?src=qr", scale=scale).split(">", 1)[0]
            width, height = re.search(r' width="(\d+)" height="(\d+)"', tag).groups()  # kept for the download
            self.assertIn(f'viewBox="0 0 {width} {height}"', tag)
