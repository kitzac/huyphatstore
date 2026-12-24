from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse

from .models import Coupon, CustomerCoupon, LoyaltyPointTransaction, Order, User


class LoyaltyProgramTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create(
            name="Loyalty Customer",
            email="loyalty@example.com",
            password="not-used",
            phone="0123456789",
        )
        session = self.client.session
        session["user_id"] = self.customer.pk
        session["user_name"] = self.customer.name
        session.save()

    def create_order(self, *, status, total_amount):
        return Order.objects.create(
            user=self.customer,
            customer_name=self.customer.name,
            customer_email=self.customer.email,
            customer_phone=self.customer.phone,
            customer_address="123 Loyalty Street",
            total_amount=total_amount,
            status=status,
        )

    def test_points_are_awarded_once_when_order_is_completed(self):
        order = self.create_order(status="processing", total_amount=1_259_999)
        self.assertFalse(LoyaltyPointTransaction.objects.filter(order=order).exists())

        order.status = "completed"
        order.save(update_fields=["status", "updated_at"])
        order.save(update_fields=["status", "updated_at"])

        transaction = LoyaltyPointTransaction.objects.get(order=order)
        self.assertEqual(transaction.user, self.customer)
        self.assertEqual(transaction.points, 125)
        self.assertEqual(transaction.qualifying_amount, 1_259_999)
        self.assertEqual(LoyaltyPointTransaction.objects.filter(user=self.customer).count(), 1)

    def test_profile_shows_balance_rank_and_next_rank_progress(self):
        self.create_order(status="completed", total_amount=1_250_000)

        response = self.client.get(reverse("info"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "125")
        self.assertContains(response, "Thành viên")
        self.assertContains(response, "Còn")
        self.assertContains(response, "Đơn hàng #")
        self.assertContains(response, "1.250.000")
        self.assertContains(response, 'href="/logout/"')
        self.assertContains(response, "Đăng xuất")

    def test_completed_spend_moves_customer_to_next_rank(self):
        self.create_order(status="completed", total_amount=6_000_000)

        response = self.client.get(reverse("info"))

        self.assertContains(response, "Bạc")
        self.assertContains(response, "14.000.000")

    def test_customer_can_exchange_points_from_account_page(self):
        LoyaltyPointTransaction.objects.create(
            user=self.customer,
            transaction_type="earn",
            points=250,
            qualifying_amount=0,
        )
        coupon = Coupon.objects.create(
            code="ACCOUNT100",
            title="Voucher tài khoản",
            discount_type="fixed",
            discount_value=10_000,
            points_cost=100,
        )

        response = self.client.get(reverse("info"))
        self.assertContains(response, "Voucher tài khoản")
        self.assertContains(response, "Đổi 100 điểm")

        response = self.client.post(
            reverse("exchange_reward_coupon", args=[coupon.pk]),
        )

        self.assertRedirects(
            response,
            reverse("info"),
            fetch_redirect_response=False,
        )
        self.assertTrue(
            CustomerCoupon.objects.filter(
                user=self.customer,
                coupon=coupon,
                status="available",
            ).exists()
        )
        self.assertEqual(
            LoyaltyPointTransaction.objects.filter(user=self.customer).aggregate(
                total=Sum("points"),
            )["total"],
            150,
        )

    def test_order_completion_confirmation_awards_points(self):
        order = self.create_order(
            status="delivered_received_payment",
            total_amount=2_000_000,
        )

        response = self.client.post(reverse("confirm_order_received", args=[order.pk]))
        order.refresh_from_db()

        self.assertRedirects(
            response,
            reverse("order_status", args=[order.pk]),
            fetch_redirect_response=False,
        )
        self.assertTrue(order.customer_confirmed)
        self.assertEqual(order.status, "completed")
        self.assertEqual(
            LoyaltyPointTransaction.objects.get(order=order).points,
            200,
        )
