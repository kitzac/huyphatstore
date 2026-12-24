import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("store", "0025_alter_useraddress_options"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="stock_quantity",
            field=models.PositiveIntegerField(default=0, verbose_name="Số lượng tồn"),
        ),
        migrations.AddField(
            model_name="product",
            name="low_stock_threshold",
            field=models.PositiveIntegerField(default=5, verbose_name="Ngưỡng sắp hết"),
        ),
        migrations.AddField(
            model_name="order",
            name="stock_reserved",
            field=models.BooleanField(default=False, verbose_name="Đã giữ tồn kho"),
        ),
        migrations.CreateModel(
            name="InventoryMovement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "movement_type",
                    models.CharField(
                        choices=[
                            ("reservation", "Giữ hàng cho đơn"),
                            ("release", "Hoàn tồn do hủy đơn"),
                            ("adjustment", "Điều chỉnh tồn kho"),
                        ],
                        max_length=20,
                        verbose_name="Loại biến động",
                    ),
                ),
                ("quantity_change", models.IntegerField(verbose_name="Thay đổi số lượng")),
                ("stock_after", models.PositiveIntegerField(verbose_name="Tồn sau giao dịch")),
                ("reason", models.CharField(max_length=255, verbose_name="Lý do")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Thời gian")),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="inventory_movements",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Người thực hiện",
                    ),
                ),
                (
                    "order",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="inventory_movements",
                        to="store.order",
                        verbose_name="Đơn hàng",
                    ),
                ),
                (
                    "product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="inventory_movements",
                        to="store.product",
                        verbose_name="Sản phẩm",
                    ),
                ),
            ],
            options={
                "verbose_name": "Lịch sử tồn kho",
                "verbose_name_plural": "Lịch sử tồn kho",
                "ordering": ["-created_at", "-id"],
            },
        ),
    ]
