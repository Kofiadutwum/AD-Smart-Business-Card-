from django.db import migrations, models


def blue_default_to_gold(apps, schema_editor):
    """Cards still on the old default turn gold. One with its own card colour was styled on purpose, so it stays."""
    Card = apps.get_model("cards", "Card")
    Card.objects.filter(accent__iexact="#0048A9", card_colour="").update(accent="#9C7A35")


class Migration(migrations.Migration):

    dependencies = [
        ("cards", "0012_business_page_redesign"),
    ]

    operations = [
        migrations.AlterField(
            model_name="card",
            name="accent",
            field=models.CharField(default="#9C7A35", max_length=7),
        ),
        # Not reversible card by card: nobody recorded which gold cards used to be blue.
        migrations.RunPython(blue_default_to_gold, migrations.RunPython.noop),
    ]
