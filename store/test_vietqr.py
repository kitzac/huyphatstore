from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Order, PaymentTransaction, Product, User
from .services.order_payments import (
    confirm_reported_payment,
    expire_order_if_due,
    expire_unpaid_online_orders,
)
from .services.vietqr import (
    ACCOUNT_NAME,
    ACCOUNT_NUMBER,
    BANK_CODE,
    get_transfer_description,
    get_vietqr_image_url,
)


class VietQRPaymentTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            name="Nguyen Van A",
            email="a@example.com",
            password="test-password",
            phone="0123456789",
        )
        self.order = Order.objects.create(
            user=self.user,
            customer_name=self.user.name,
            customer_email=self.user.email,
            customer_phone=self.user.phone,
            customer_address="Test address",
            total_amount=540000,
            payment_method="vietqr",
        )
        session = self.client.session
        session["user_id"] = self.user.id
        session.save()

    def test_vietqr_contains_ocb_account_amount_and_required_transfer_prefix(self):
        image_url = get_vietqr_image_url(self.order)
        parsed_url = urlsplit(image_url)
        parameters = parse_qs(parsed_url.query)

        self.assertEqual(parsed_url.netloc, "img.vietqr.io")
        self.assertEqual(
            parsed_url.path,
            f"/image/{BANK_CODE}-{ACCOUNT_NUMBER}-qr_only.png",
        )
        self.assertEqual(parameters["amount"], ["540000"])
        self.assertEqual(parameters["accountName"], [ACCOUNT_NAME])
        self.assertEqual(parameters["addInfo"], [f"HUYPHATSTORE {self.order.id}"])
        self.assertTrue(get_transfer_description(self.order.id).startswith("HUYPHATSTORE"))

    def test_checkout_offers_vietqr_by_default(self):
        product = Product.objects.create(name="Test Phone", price=540000)

        response = self.client.get(reverse("checkout", args=[product.id]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="vietqr" selected')
        self.assertContains(response, "HUYPHATSTORE")
        self.assertNotContains(response, "VNPay")
        self.assertNotContains(response, "MoMo")

    def test_checkout_creates_vietqr_order_and_shows_transfer_qr(self):
        product = Product.objects.create(name="Test Phone", price=540000)

        response = self.client.post(
            reverse("checkout", args=[product.id]),
            {
                "name": self.user.name,
                "email": self.user.email,
                "phone": self.user.phone,
                "address": "123 Test Street",
                "payment_method": "vietqr",
            },
        )

        order = Order.objects.filter(user=self.user).latest("created_at")
        self.assertRedirects(
            response,
            reverse("order_payment", args=[order.id]),
            fetch_redirect_response=False,
        )
        payment_page = self.client.get(reverse("order_payment", args=[order.id]))
        self.assertContains(payment_page, "0016100024418008")
        self.assertContains(payment_page, "HUYNH GIA HUY")
        self.assertContains(payment_page, f"HUYPHATSTORE {order.id}")
        self.assertContains(payment_page, "img.vietqr.io")

    def test_cart_checkout_creates_vietqr_order(self):
        product = Product.objects.create(name="Cart Phone", price=540000)
        session = self.client.session
        session["cart"] = {
            str(product.id): {
                "name": product.name,
                "price": 540000,
                "quantity": 1,
                "image": "",
            }
        }
        session.save()

        response = self.client.post(
            reverse("checkout_cart"),
            {
                "name": self.user.name,
                "email": self.user.email,
                "phone": self.user.phone,
                "address": "123 Test Street",
                "payment_method": "vietqr",
            },
        )

        order = Order.objects.filter(user=self.user).latest("created_at")
        self.assertRedirects(
            response,
            reverse("order_payment", args=[order.id]),
            fetch_redirect_response=False,
        )
        self.assertEqual(order.payment_method, "vietqr")
        self.assertEqual(self.client.session["cart"], {})

    def test_customer_transfer_report_does_not_mark_order_paid(self):
        reported_at = timezone.now()
        response = self.client.post(
            reverse("vietqr_report", args=[self.order.id]),
            {
                "transaction_reference": "OCB123456",
                "customer_transaction_at": reported_at.strftime("%Y-%m-%dT%H:%M"),
            },
        )

        self.assertRedirects(
            response,
            reverse("order_payment", args=[self.order.id]),
            fetch_redirect_response=False,
        )
        self.order.refresh_from_db()
        payment = self.order.payment_transactions.get()
        self.assertEqual(self.order.payment_status, "unpaid")
        self.assertEqual(payment.status, "reported")
        self.assertEqual(payment.customer_reference, "OCB123456")
        self.assertIsNotNone(payment.created_at)
        self.assertIsNotNone(payment.reported_at)
        self.assertIsNotNone(payment.customer_transaction_at)

    def test_reported_payment_auto_fails_after_five_minutes(self):
        now = timezone.now()
        payment = PaymentTransaction.objects.create(
            order=self.order,
            request_id="reported-timeout",
            order_reference="VQ1-TIMEOUT",
            amount=self.order.total_amount,
            status="reported",
            reported_at=now - timedelta(minutes=5, seconds=1),
        )

        expire_unpaid_online_orders(now=now)

        payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(payment.status, "failed")
        self.assertEqual(payment.result_code, "REVIEW_TIMEOUT")
        self.assertEqual(payment.completed_at, now)
        self.assertEqual(self.order.status, "processing")
        self.assertEqual(self.order.payment_status, "unpaid")

    def test_admin_confirmation_marks_reported_payment_paid(self):
        now = timezone.now()
        payment = PaymentTransaction.objects.create(
            order=self.order,
            request_id="reported-confirm",
            order_reference="VQ1-CONFIRM",
            customer_reference="OCB123456",
            amount=self.order.total_amount,
            status="reported",
            reported_at=now,
        )

        self.assertTrue(confirm_reported_payment(payment.id, now=now))

        payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(payment.status, "successful")
        self.assertEqual(payment.completed_at, now)
        self.assertEqual(self.order.payment_status, "paid")
        self.assertEqual(self.order.paid_at, now)
        self.assertEqual(self.order.transaction_id, "OCB123456")

    def test_admin_queue_shows_pending_transaction_and_timestamps(self):
        payment = PaymentTransaction.objects.create(
            order=self.order,
            request_id="reported-admin",
            order_reference="VQ1-ADMIN",
            customer_reference="OCB123456",
            amount=self.order.total_amount,
            status="reported",
            reported_at=timezone.now(),
        )
        admin_user = get_user_model().objects.create_superuser(
            username="payment-admin",
            email="payment-admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_paymenttransaction_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "OCB123456")
        self.assertContains(response, self.order.customer_phone)
        self.assertContains(response, self.order.customer_email)
        self.assertContains(response, self.order.customer_address)
        self.assertContains(response, payment.reported_at.strftime("%Y"))
        self.assertContains(response, "Giao dịch mới nhất")
        self.assertNotContains(response, "Bất kỳ ngày nào")
        self.assertNotContains(response, "Any date")
        self.assertContains(response, "Xác nhận giao dịch đã nhận tiền")

        action_response = self.client.post(
            reverse("admin:store_paymenttransaction_changelist"),
            {
                "action": "confirm_reported_payments",
                "_selected_action": [payment.pk],
                "index": "0",
            },
        )

        self.assertEqual(action_response.status_code, 302)
        payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(payment.status, "successful")
        self.assertEqual(self.order.payment_status, "paid")

    def test_customer_can_retry_failed_payment_within_fifteen_minutes(self):
        now = timezone.now()
        PaymentTransaction.objects.create(
            order=self.order,
            request_id="reported-failed",
            order_reference="VQ1-FAILED",
            amount=self.order.total_amount,
            status="failed",
            completed_at=now - timedelta(minutes=1),
        )

        response = self.client.post(
            reverse("retry_vietqr_payment", args=[self.order.id])
        )

        self.assertRedirects(
            response,
            reverse("order_payment", args=[self.order.id]),
            fetch_redirect_response=False,
        )
        retry = self.order.payment_transactions.latest("created_at")
        self.assertEqual(retry.status, "pending")
        payment_page = self.client.get(reverse("order_payment", args=[self.order.id]))
        self.assertContains(payment_page, "Tôi đã chuyển khoản")

    def test_order_history_shows_retry_button_for_failed_payment(self):
        PaymentTransaction.objects.create(
            order=self.order,
            request_id="reported-history-retry",
            order_reference="VQ1-HISTORY-RETRY",
            amount=self.order.total_amount,
            status="failed",
            completed_at=timezone.now() - timedelta(minutes=1),
        )

        response = self.client.get(reverse("order_list"))

        self.assertContains(response, "Thanh toán lại")
        self.assertContains(
            response,
            reverse("retry_vietqr_payment", args=[self.order.id]),
        )

    def test_failed_payment_cancels_order_after_fifteen_minute_retry_window(self):
        now = timezone.now()
        PaymentTransaction.objects.create(
            order=self.order,
            request_id="reported-retry-expired",
            order_reference="VQ1-RETRY-EXPIRED",
            amount=self.order.total_amount,
            status="failed",
            completed_at=now - timedelta(minutes=15, seconds=1),
        )

        order = expire_order_if_due(self.order.id, now=now)

        self.assertEqual(order.status, "cancelled")
        self.assertIn("15 phút", order.cancel_reason)

    def test_duplicate_transfer_report_does_not_create_duplicate_record(self):
        PaymentTransaction.objects.create(
            order=self.order,
            request_id="reported-1",
            order_reference="VQ1-REPORT1",
            amount=self.order.total_amount,
            status="reported",
        )

        self.client.post(reverse("vietqr_report", args=[self.order.id]))

        self.assertEqual(self.order.payment_transactions.count(), 1)

    def test_transfer_report_requires_order_owner(self):
        another_user = User.objects.create(
            name="Nguyen Van B",
            email="b@example.com",
            password="test-password",
            phone="0987654321",
        )
        session = self.client.session
        session["user_id"] = another_user.id
        session.save()

        response = self.client.post(reverse("vietqr_report", args=[self.order.id]))

        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.order.payment_transactions.exists())

    def test_vietqr_order_does_not_expire_before_manual_reconciliation(self):
        now = timezone.now()
        Order.objects.filter(pk=self.order.pk).update(
            created_at=now - timedelta(days=2)
        )

        order = expire_order_if_due(self.order.pk, now=now)

        self.assertEqual(order.status, "processing")
        self.assertEqual(order.payment_status, "unpaid")
