from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("store", "0024_useraddress"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="useraddress",
            options={
                "ordering": ["-is_default", "created_at", "id"],
                "verbose_name": "Địa chỉ giao hàng của khách",
                "verbose_name_plural": "Địa chỉ giao hàng của khách",
            },
        ),
    ]
