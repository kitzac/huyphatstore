from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("store", "0038_ordercoupon"),
    ]

    operations = [
        migrations.CreateModel(
            name="CustomerAIChatConversation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("conversation_date", models.DateField(db_index=True, default=django.utils.timezone.localdate, verbose_name="Ngày trò chuyện")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Bắt đầu lúc")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Cập nhật lúc")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="customer_ai_chat_conversations", to="store.user", verbose_name="Người dùng")),
            ],
            options={
                "verbose_name": "Cuộc trò chuyện AI khách hàng",
                "verbose_name_plural": "Cuộc trò chuyện AI khách hàng",
                "ordering": ["-conversation_date", "-updated_at", "-id"],
            },
        ),
        migrations.CreateModel(
            name="CustomerAIChatTurn",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("question", models.TextField(verbose_name="Câu hỏi")),
                ("answer", models.TextField(verbose_name="Câu trả lời")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Thời gian")),
                ("conversation", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="turns", to="store.customeraichatconversation", verbose_name="Cuộc trò chuyện")),
            ],
            options={
                "verbose_name": "Lượt trao đổi AI khách hàng",
                "verbose_name_plural": "Lượt trao đổi AI khách hàng",
                "ordering": ["created_at", "id"],
            },
        ),
        migrations.AddConstraint(
            model_name="customeraichatconversation",
            constraint=models.UniqueConstraint(fields=("user", "conversation_date"), name="customer_ai_user_day_uniq"),
        ),
    ]
