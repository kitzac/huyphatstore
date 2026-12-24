from django.db import migrations


def clear_vietqr_order_transaction_ids(apps, schema_editor):
    Order = apps.get_model("store", "Order")
    Order.objects.using(schema_editor.connection.alias).filter(
        payment_method="vietqr"
    ).update(transaction_id=None)


class Migration(migrations.Migration):

    dependencies = [
        ("store", "0022_paymenttransaction_proof_image"),
    ]

    operations = [
        migrations.RunPython(
            clear_vietqr_order_transaction_ids,
            migrations.RunPython.noop,
        ),
        migrations.RemoveField(
            model_name="paymenttransaction",
            name="customer_reference",
        ),
        migrations.RemoveField(
            model_name="paymenttransaction",
            name="customer_transaction_at",
        ),
    ]
