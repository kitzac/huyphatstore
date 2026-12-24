from django.db import migrations


def reset_completed_recommendation_views(apps, schema_editor):
    Order = apps.get_model("store", "Order")
    ProductView = apps.get_model("store", "ProductView")

    completed_items = Order.objects.filter(status="completed").values_list(
        "user_id",
        "items__product_id",
    )
    for user_id, product_id in completed_items:
        if product_id:
            ProductView.objects.filter(
                user_id=user_id,
                product_id=product_id,
            ).update(
                view_count=0,
                recommendation_view_count=0,
            )


def restore_counts(apps, schema_editor):
    return


class Migration(migrations.Migration):
    dependencies = [
        ("store", "0036_productview_recommendation_view_count"),
    ]

    operations = [
        migrations.RunPython(reset_completed_recommendation_views, restore_counts),
    ]
