from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("store", "0039_customer_ai_chat"),
    ]

    operations = [
        migrations.AlterField(
            model_name="coupon",
            name="max_exchange_per_user",
            field=models.PositiveIntegerField(
                default=1,
                help_text="Tổng số lần tài khoản này có thể sử dụng mã giảm giá trong các đơn chưa hủy.",
                verbose_name="Số lượt sử dụng tối đa mỗi khách",
            ),
        ),
    ]
