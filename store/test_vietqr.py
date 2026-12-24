from io import BytesIO
import tempfile
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import Order, PaymentTransaction, Product, User, UserAddress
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


def payment_receipt_upload():
    image_buffer = BytesIO()
    Image.new("RGB", (4, 4), color="white").save(image_buffer, format="PNG")
    return SimpleUploadedFile(
        "transfer-receipt.png",
        image_buffer.getvalue(),
        content_type="image/png",
    )


class VietQRPaymentTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)
        self.settings(MEDIA_ROOT=self.media_dir.name)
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
        product = Product.objects.create(name="Test Phone", price=540000, stock_quantity=10)

        response = self.client.get(reverse("checkout", args=[product.id]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="vietqr" selected')
        self.assertContains(response, "HUYPHATSTORE")
        self.assertNotContains(response, "VNPay")
        self.assertNotContains(response, "MoMo")

    def test_checkout_creates_vietqr_order_and_shows_transfer_qr(self):
        product = Product.objects.create(name="Test Phone", price=540000, stock_quantity=10)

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
        self.assertContains(payment_page, 'name="proof_image"')
        self.assertContains(payment_page, "bắt buộc")

    def test_single_product_checkout_uses_saved_address(self):
        product = Product.objects.create(name="Saved Address Phone", price=540000, stock_quantity=10)
        saved_address = UserAddress.objects.create(
            user=self.user,
            label="Nhà riêng",
            address="123 Saved Street",
            is_default=True,
        )

        response = self.client.post(
            reverse("checkout", args=[product.id]),
            {
                "name": self.user.name,
                "email": self.user.email,
                "phone": self.user.phone,
                "saved_address": str(saved_address.id),
                "payment_method": "COD",
            },
        )

        order = Order.objects.filter(user=self.user).latest("created_at")
        self.assertRedirects(
            response,
            reverse("order_payment", args=[order.id]),
            fetch_redirect_response=False,
        )
        self.assertEqual(order.customer_address, "123 Saved Street")
        self.assertEqual(self.user.saved_addresses.count(), 1)

    def test_single_product_checkout_saves_a_new_address(self):
        product = Product.objects.create(name="New Address Phone", price=540000, stock_quantity=10)

        response = self.client.post(
            reverse("checkout", args=[product.id]),
            {
                "name": self.user.name,
                "email": self.user.email,
                "phone": self.user.phone,
                "saved_address": "__new__",
                "address": "456 New Street",
                "payment_method": "COD",
            },
        )

        order = Order.objects.filter(user=self.user).latest("created_at")
        self.assertRedirects(
            response,
            reverse("order_payment", args=[order.id]),
            fetch_redirect_response=False,
        )
        self.assertEqual(order.customer_address, "456 New Street")
        self.assertTrue(
            self.user.saved_addresses.filter(
                address="456 New Street",
                is_default=True,
            ).exists()
        )

    def test_cart_checkout_creates_vietqr_order(self):
        product = Product.objects.create(name="Cart Phone", price=540000, stock_quantity=10)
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
        self.assertTrue(
            self.user.saved_addresses.filter(
                address="123 Test Street",
                is_default=True,
            ).exists()
        )

    def test_cart_checkout_uses_an_existing_saved_address(self):
        product = Product.objects.create(name="Saved Cart Phone", price=540000, stock_quantity=10)
        saved_address = UserAddress.objects.create(
            user=self.user,
            label="Công ty",
            address="789 Work Street",
            is_default=True,
        )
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
                "saved_address": str(saved_address.id),
                "payment_method": "COD",
            },
        )

        order = Order.objects.filter(user=self.user).latest("created_at")
        self.assertRedirects(
            response,
            reverse("order_payment", args=[order.id]),
            fetch_redirect_response=False,
        )
        self.assertEqual(order.customer_address, "789 Work Street")
        self.assertEqual(self.user.saved_addresses.count(), 1)

    def test_checkout_does_not_accept_another_users_saved_address(self):
        product = Product.objects.create(name="Private Address Phone", price=540000, stock_quantity=10)
        another_user = User.objects.create(
            name="Another Customer",
            email="another@example.com",
            password="test-password",
            phone="0987654321",
        )
        private_address = UserAddress.objects.create(
            user=another_user,
            address="Private Street",
        )

        response = self.client.post(
            reverse("checkout", args=[product.id]),
            {
                "name": self.user.name,
                "email": self.user.email,
                "phone": self.user.phone,
                "saved_address": str(private_address.id),
                "payment_method": "COD",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            Order.objects.filter(user=self.user).exclude(pk=self.order.pk).count(),
            0,
        )
        self.assertFalse(self.user.saved_addresses.exists())

    def test_customer_transfer_report_does_not_mark_order_paid(self):
        response = self.client.post(
            reverse("vietqr_report", args=[self.order.id]),
            {
                "proof_image": payment_receipt_upload(),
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
        self.assertTrue(payment.proof_image.name.startswith("payment_proofs/"))
        self.assertTrue(payment.proof_image.storage.exists(payment.proof_image.name))
        with payment.proof_image.open("rb") as stored_image:
            self.assertTrue(stored_image.read())
        self.assertIsNotNone(payment.created_at)
        self.assertIsNotNone(payment.reported_at)

    def test_customer_transfer_report_requires_a_valid_image(self):
        for upload in (
            None,
            SimpleUploadedFile("not-an-image.txt", b"not an image", content_type="text/plain"),
        ):
            data = {}
            if upload:
                data["proof_image"] = upload
            response = self.client.post(reverse("vietqr_report", args=[self.order.id]), data)
            self.assertRedirects(
                response,
                reverse("order_payment", args=[self.order.id]),
                fetch_redirect_response=False,
            )

        self.assertFalse(self.order.payment_transactions.exists())
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, "unpaid")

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
        self.assertIsNone(self.order.transaction_id)

    def test_admin_queue_shows_payment_receipt_without_removed_fields(self):
        payment = PaymentTransaction.objects.create(
            order=self.order,
            request_id="reported-admin",
            order_reference="VQ1-ADMIN",
            amount=self.order.total_amount,
            status="reported",
            reported_at=timezone.now(),
            proof_image=payment_receipt_upload(),
        )
        admin_user = get_user_model().objects.create_superuser(
            username="payment-admin",
            email="payment-admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_paymenttransaction_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "QUẢN LÝ THANH TOÁN")
        self.assertContains(response, "Chờ xác nhận thanh toán")
        self.assertContains(response, "1")
        self.assertContains(response, self.order.customer_phone)
        self.assertContains(response, self.order.customer_email)
        self.assertContains(response, self.order.customer_address)
        self.assertContains(response, "Ảnh chứng từ giao dịch")
        self.assertNotContains(response, "Mã giao dịch khách cung cấp")
        self.assertNotContains(response, "Thời gian giao dịch ngân hàng")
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

    def test_admin_can_view_saved_delivery_addresses(self):
        saved_address = UserAddress.objects.create(
            user=self.user,
            label="Nhà riêng",
            address="123 Nguyễn Trãi, Quận 1",
            is_default=True,
        )
        admin_user = get_user_model().objects.create_superuser(
            username="address-admin",
            email="address-admin@example.com",
            password="admin-password",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_useraddress_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "SỔ ĐỊA CHỈ KHÁCH HÀNG")
        self.assertContains(response, "Địa chỉ giao hàng của khách")
        self.assertContains(response, "Nhà riêng")
        self.assertContains(response, "123 Nguyễn Trãi, Quận 1")
        self.assertContains(response, "saved-address-status--default")
        self.assertContains(response, "Mặc định")
        self.assertContains(response, self.user.email)
        self.assertContains(
            response,
            reverse("admin:store_useraddress_change", args=[saved_address.pk]),
        )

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
