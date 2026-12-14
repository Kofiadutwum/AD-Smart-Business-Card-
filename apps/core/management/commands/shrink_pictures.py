"""Squeeze pictures saved before the size limit. Only reports what it would do, unless given --apply.

The old files are kept, and each change is printed as "old -> new", so a picture can be pointed back.
"""

import os

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand

from apps.cards.models import BusinessPage, BusinessPicture, BusinessProduct, BusinessTeamMember, Card, ProductPhoto
from apps.core.utils import PICTURE_BYTES, process_image
from apps.marketing.models import GalleryImage

PICTURES = [
    (Card, ("avatar", "logo", "background")),
    (BusinessPage, ("cover", "leader_photo")),
    (BusinessProduct, ("image",)),
    (ProductPhoto, ("image",)),
    (BusinessPicture, ("image",)),
    (BusinessTeamMember, ("photo",)),
    (GalleryImage, ("image",)),
]


class Command(BaseCommand):
    help = "Squeeze saved pictures that are over the size limit. A dry run unless --apply is given."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="save the smaller pictures")

    def handle(self, *args, apply=False, **options):
        found = saved = skipped = 0
        for model, fields in PICTURES:
            for item in model.objects.all().iterator():
                for field_name in fields:
                    field = getattr(item, field_name)
                    if not field:
                        continue
                    old = field.name
                    try:
                        with field.storage.open(old) as file:
                            data = file.read()
                        if len(data) <= PICTURE_BYTES:
                            continue
                        new = process_image(
                            SimpleUploadedFile("old", data), folder=os.path.dirname(old) or "pictures", max_px=1600, max_bytes=len(data)
                        )
                    except Exception as error:  # one bad or missing file must not stop the rest
                        skipped += 1
                        self.stderr.write(f"skipped {old}: {error}")
                        continue
                    found += 1
                    saved += len(data) - new.size
                    change = old
                    if apply:
                        stored = field.storage.save(new.name, new)
                        model.objects.filter(pk=item.pk).update(**{field_name: stored})
                        change = f"{old} -> {stored}"
                    self.stdout.write(f"{model.__name__} {item.pk} {field_name}: {len(data) // 1024} KB to {new.size // 1024} KB, {change}")
        done = "shrunk" if apply else "would shrink (nothing changed)"
        self.stdout.write(f"{found} pictures {done}, {saved // 1024} KB saved, {skipped} skipped")
