from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("posts", "0041_original_editorial_workflow")]

    operations = [
        migrations.AddField(
            model_name="sitepostpublication",
            name="retains_legacy_catalog_scope",
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AddConstraint(
            model_name="sitepostpublication",
            constraint=models.UniqueConstraint(
                fields=("site", "post"),
                condition=models.Q(retains_legacy_catalog_scope=True),
                name="posts_legacy_catalog_scope_unique",
            ),
        ),
        migrations.AddConstraint(
            model_name="sitepostpublication",
            constraint=models.CheckConstraint(
                condition=models.Q(retains_legacy_catalog_scope=False)
                | (models.Q(translation__isnull=True) & ~models.Q(content_locale="und")),
                name="posts_legacy_catalog_scope_original",
            ),
        ),
    ]
