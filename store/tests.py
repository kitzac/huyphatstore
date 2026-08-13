from django.test import TestCase

from .models import Order, User


class OrderDisplayNameTests(TestCase):
    def test_payment_status_and_method_display_names_are_vietnamese(self):
        user = User.objects.create(
            name="Test User",
            email="test@example.com",
            password="testpass123",
            phone="0123456789",
        )
        order = Order.objects.create(
            user=user,
            customer_name="Nguyễn Văn A",
            customer_email="a@example.com",
            customer_phone="0123456789",
            customer_address="123 Test Street",
            total_amount=1000000,
            payment_method="transfer",
            payment_status="paid",
            status="processing",
        )

        self.assertEqual(order.get_payment_status_display_name(), "Đã thanh toán")
        self.assertEqual(order.get_payment_method_display_name(), "Chuyển khoản")
