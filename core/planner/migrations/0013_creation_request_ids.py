from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("planner", "0012_review_integrity")]

    operations = [
        migrations.AddField(
            model_name="plot",
            name="request_id",
            field=models.UUIDField(blank=True, editable=False, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="zone",
            name="request_id",
            field=models.UUIDField(blank=True, editable=False, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="stockstore",
            name="request_id",
            field=models.UUIDField(blank=True, editable=False, null=True, unique=True),
        ),
    ]
