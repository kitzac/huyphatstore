import json
from datetime import timedelta

from django.db.models import Sum
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Coupon, CustomerCoupon, LoyaltyPointTransaction, Order, Product, User
from .services.loyalty import exchange_points_for_coupon
from .services.inventory import create_order_with_stock


class LoyaltyCheckoutTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create(
            name="Rewards Customer",
            email="rewards@example.com",
            password="not-used",
            phone="0123456789",
        )
        self.product = Product.objects.create(
            name="Rewards Phone",
            price=1_000_000,
            stock_quantity=20,
        )

    def create_completed_order(self, total_amount):
        return Order.objects.create(
            user=self.customer,
            customer_name=self.customer.name,
            customer_email=self.customer.email,
            customer_phone=self.customer.phone,
            customer_address="123 Rewards Street",
            total_amount=total_amount,
            status="completed",
        )

    def create_checkout_order(self, **kwargs):
        return create_order_with_stock(
            user=self.customer,
            customer_name=self.customer.name,
            customer_email=self.customer.email,
            customer_phone=self.customer.phone,
            customer_address="123 Rewards Street",
            payment_method="COD",
            items=[(self.product.pk, 1)],
            **kwargs,
        )

    def create_point_balance(self, points):
        return LoyaltyPointTransaction.objects.create(
            user=self.customer,
            transaction_type="earn",
            points=points,
            qualifying_amount=0,
        )

    def test_percentage_coupon_allows_100_percent_but_rejects_more(self):
        coupon = Coupon(
            code="FULL100",
            discount_type="percent",
            discount_value=100,
        )
        coupon.full_clean()

        coupon.discount_value = 101
        with self.assertRaisesMessage(
            ValidationError,
            "Mức giảm phần trăm không được vượt quá 100%.",
        ):
            coupon.full_clean()

    def test_silver_rank_and_redeemed_points_are_applied_server_side(self):
        self.create_completed_order(6_000_000)

        order = self.create_checkout_order(points_to_redeem="100")

        self.assertEqual(order.rank_discount_percent, 1)
        self.assertEqual(order.rank_discount_amount, 10_000)
        self.assertEqual(order.points_discount_amount, 10_000)
        self.assertEqual(order.total_amount, 980_000)
        self.assertEqual(order.points_redeemed, 100)
        self.assertEqual(
            LoyaltyPointTransaction.objects.get(
                order=order,
                transaction_type="redeem",
            ).points,
            -100,
        )

    def test_coupon_applies_after_rank_discount_and_is_case_insensitive(self):
        self.create_completed_order(6_000_000)
        coupon = Coupon.objects.create(
            code="save10",
            discount_type="percent",
            discount_value=10,
            usage_limit=1,
        )

        order = self.create_checkout_order(coupon_code=" save10 ")

        self.assertEqual(order.coupon, coupon)
        self.assertEqual(order.rank_discount_amount, 10_000)
        self.assertEqual(order.coupon_discount_amount, 99_000)
        self.assertEqual(order.total_amount, 891_000)
        coupon.refresh_from_db()
        self.assertEqual(coupon.uses_count, 1)

    def test_manual_coupon_can_be_used_only_once_per_customer(self):
        coupon = Coupon.objects.create(
            code="CUSTOMERONCE",
            discount_type="fixed",
            discount_value=50_000,
            max_exchange_per_user=1,
        )

        self.create_checkout_order(coupon_code=coupon.code)

        with self.assertRaisesMessage(
            ValueError,
            "đạt giới hạn sử dụng mã giảm giá",
        ):
            self.create_checkout_order(coupon_code=coupon.code)

    def test_coupon_preview_returns_discount_after_rank_without_consuming_coupon(self):
        self.create_completed_order(6_000_000)
        coupon = Coupon.objects.create(
            code="PREVIEW10",
            discount_type="percent",
            discount_value=10,
            usage_limit=1,
        )
        session = self.client.session
        session["user_id"] = self.customer.pk
        session.save()

        response = self.client.post(
            reverse("checkout_benefit_preview"),
            {
                "coupon_code": " preview10 ",
                "subtotal_amount": "1000000",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["discount_amount"], 99_000)
        coupon.refresh_from_db()
        self.assertEqual(coupon.uses_count, 0)

    def test_category_coupon_only_discounts_matching_products(self):
        laptop = Product.objects.create(
            name="Rewards Laptop",
            category="laptop",
            price=2_000_000,
            stock_quantity=10,
        )
        coupon = Coupon.objects.create(
            code="PHONE10",
            discount_type="percent",
            discount_value=10,
            applicable_category="smartphone",
        )

        order = create_order_with_stock(
            user=self.customer,
            customer_name=self.customer.name,
            customer_email=self.customer.email,
            customer_phone=self.customer.phone,
            customer_address="123 Rewards Street",
            payment_method="COD",
            items=[(self.product.pk, 1), (laptop.pk, 1)],
            coupon_code=coupon.code,
        )

        self.assertEqual(order.subtotal_amount, 3_000_000)
        self.assertEqual(order.coupon_discount_amount, 100_000)
        self.assertEqual(order.total_amount, 2_900_000)
        coupon.refresh_from_db()
        self.assertEqual(coupon.uses_count, 1)

    def test_category_coupon_rejects_order_without_eligible_products(self):
        coupon = Coupon.objects.create(
            code="LAPTOP10",
            discount_type="percent",
            discount_value=10,
            applicable_category="laptop",
        )

        with self.assertRaisesMessage(ValueError, "chỉ áp dụng cho sản phẩm thuộc danh mục Laptop"):
            self.create_checkout_order(coupon_code=coupon.code)

        self.assertEqual(self.product.stock_quantity, 20)
        self.assertFalse(Order.objects.exists())

    def test_category_coupon_minimum_uses_only_matching_product_subtotal(self):
        laptop = Product.objects.create(
            name="Threshold Laptop",
            category="laptop",
            price=2_000_000,
            stock_quantity=10,
        )
        coupon = Coupon.objects.create(
            code="PHONE1500",
            discount_type="fixed",
            discount_value=50_000,
            minimum_order_amount=1_500_000,
            applicable_category="smartphone",
        )

        with self.assertRaisesMessage(ValueError, "cần đạt tối thiểu 1,500,000đ"):
            create_order_with_stock(
                user=self.customer,
                customer_name=self.customer.name,
                customer_email=self.customer.email,
                customer_phone=self.customer.phone,
                customer_address="123 Rewards Street",
                payment_method="COD",
                items=[(self.product.pk, 1), (laptop.pk, 1)],
                coupon_code=coupon.code,
            )

        self.assertFalse(Order.objects.exists())

    def test_category_coupon_preview_uses_server_product_prices_and_category(self):
        laptop = Product.objects.create(
            name="Preview Laptop",
            category="laptop",
            price=2_000_000,
            stock_quantity=10,
        )
        self.create_completed_order(6_000_000)
        coupon = Coupon.objects.create(
            code="PREVIEWPHONE10",
            discount_type="percent",
            discount_value=10,
            applicable_category="smartphone",
        )
        session = self.client.session
        session["user_id"] = self.customer.pk
        session.save()

        response = self.client.post(
            reverse("checkout_benefit_preview"),
            {
                "coupon_code": coupon.code,
                "subtotal_amount": "1",
                "items": json.dumps([[self.product.pk, 1], [laptop.pk, 1]]),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["discount_amount"], 99_000)

    def test_checkout_voucher_picker_shows_available_owned_vouchers_and_marks_eligible_defaults(self):
        owned_coupon = Coupon.objects.create(
            code="OWNEDPICKER",
            title="Voucher của khách",
            discount_type="percent",
            discount_value=10,
            points_cost=100,
            minimum_order_amount=500_000,
        )
        CustomerCoupon.objects.create(user=self.customer, coupon=owned_coupon)
        inactive_coupon = Coupon.objects.create(
            code="INACTIVEPICKER",
            discount_type="fixed",
            discount_value=10_000,
            points_cost=100,
            is_active=False,
        )
        CustomerCoupon.objects.create(user=self.customer, coupon=inactive_coupon)
        wrong_category_coupon = Coupon.objects.create(
            code="LAPTOPPICKER",
            discount_type="fixed",
            discount_value=10_000,
            points_cost=100,
            applicable_category="laptop",
        )
        CustomerCoupon.objects.create(user=self.customer, coupon=wrong_category_coupon)
        other_customer = User.objects.create(
            name="Other Customer",
            email="other@example.com",
            password="not-used",
            phone="0123456788",
        )
        other_coupon = Coupon.objects.create(
            code="OTHERPICKER",
            discount_type="fixed",
            discount_value=10_000,
            points_cost=100,
        )
        CustomerCoupon.objects.create(user=other_customer, coupon=other_coupon)
        session = self.client.session
        session["user_id"] = self.customer.pk
        session.save()

        response = self.client.get(reverse("checkout", args=[self.product.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "OWNEDPICKER")
        self.assertContains(response, "LAPTOPPICKER")
        self.assertNotContains(response, "INACTIVEPICKER")
        self.assertNotContains(response, "OTHERPICKER")
        available_vouchers = response.context["available_checkout_vouchers"]
        owned_claim = CustomerCoupon.objects.get(
            user=self.customer,
            coupon=owned_coupon,
        )
        category_claim = CustomerCoupon.objects.get(
            user=self.customer,
            coupon=wrong_category_coupon,
        )
        self.assertTrue(
            next(
                voucher.is_checkout_eligible
                for voucher in available_vouchers
                if voucher.pk == owned_claim.pk
            )
        )
        self.assertFalse(
            next(
                voucher.is_checkout_eligible
                for voucher in available_vouchers
                if voucher.pk == category_claim.pk
            )
        )

    def test_cart_checkout_renders_picker_with_eligible_vouchers_preselected(self):
        coupon = Coupon.objects.create(
            code="CARTPICKER",
            title="Voucher giỏ hàng",
            discount_type="fixed",
            discount_value=20_000,
        )
        claim = CustomerCoupon.objects.create(
            user=self.customer,
            coupon=coupon,
        )
        session = self.client.session
        session["user_id"] = self.customer.pk
        session["cart"] = {
            str(self.product.pk): {
                "name": self.product.name,
                "price": str(self.product.price),
                "quantity": 1,
                "image": "",
            }
        }
        session.save()

        response = self.client.get(reverse("checkout_cart"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="selected_customer_coupon_ids"')
        self.assertContains(response, 'data-customer-coupon-id="{}"'.format(claim.pk))
        self.assertContains(response, "Chọn voucher")
        self.assertContains(response, "Áp dụng voucher đã chọn")
        self.assertContains(response, 'id="checkout-coupon-apply"')
        self.assertContains(response, 'id="checkout-coupon-message"')
        self.assertContains(response, 'id="applied_coupon_code" name="coupon_code"')
        self.assertEqual(response.context["default_checkout_voucher_ids"], [claim.pk])

    def test_explicit_voucher_selection_applies_only_selected_claim(self):
        first_coupon = Coupon.objects.create(
            code="FIRSTPICK",
            discount_type="fixed",
            discount_value=10_000,
        )
        selected_coupon = Coupon.objects.create(
            code="SELECTEDPICK",
            discount_type="fixed",
            discount_value=25_000,
        )
        first_claim = CustomerCoupon.objects.create(
            user=self.customer,
            coupon=first_coupon,
        )
        selected_claim = CustomerCoupon.objects.create(
            user=self.customer,
            coupon=selected_coupon,
        )

        order = self.create_checkout_order(
            customer_coupon_ids=[selected_claim.pk],
        )

        self.assertEqual(order.coupon_discount_amount, 25_000)
        self.assertEqual(
            set(order.applied_coupons.values_list("coupon__code", flat=True)),
            {"SELECTEDPICK"},
        )
        first_claim.refresh_from_db()
        selected_claim.refresh_from_db()
        self.assertEqual(first_claim.status, "available")
        self.assertEqual(selected_claim.status, "redeemed")

    def test_explicit_empty_voucher_selection_applies_no_saved_vouchers(self):
        coupon = Coupon.objects.create(
            code="UNSELECTEDPICK",
            discount_type="fixed",
            discount_value=25_000,
        )
        claim = CustomerCoupon.objects.create(
            user=self.customer,
            coupon=coupon,
        )

        order = self.create_checkout_order(customer_coupon_ids=[])

        self.assertEqual(order.coupon_discount_amount, 0)
        self.assertFalse(order.applied_coupons.exists())
        claim.refresh_from_db()
        self.assertEqual(claim.status, "available")

    def test_checkout_preview_honors_selected_vouchers_and_rejects_another_users_claim(self):
        selected_coupon = Coupon.objects.create(
            code="PREVIEWSELECTED",
            discount_type="fixed",
            discount_value=10_000,
        )
        unselected_coupon = Coupon.objects.create(
            code="PREVIEWUNSELECTED",
            discount_type="fixed",
            discount_value=20_000,
        )
        selected_claim = CustomerCoupon.objects.create(
            user=self.customer,
            coupon=selected_coupon,
        )
        CustomerCoupon.objects.create(
            user=self.customer,
            coupon=unselected_coupon,
        )
        other_customer = User.objects.create(
            name="Other Picker Customer",
            email="other-picker@example.com",
            password="not-used",
            phone="0123456787",
        )
        other_claim = CustomerCoupon.objects.create(
            user=other_customer,
            coupon=Coupon.objects.create(
                code="PREVIEWOTHER",
                discount_type="fixed",
                discount_value=50_000,
            ),
        )
        session = self.client.session
        session["user_id"] = self.customer.pk
        session.save()
        preview_url = reverse("checkout_benefit_preview")
        preview_data = {
            "subtotal_amount": "1",
            "items": json.dumps([[self.product.pk, 1]]),
        }

        selected_response = self.client.post(
            preview_url,
            {
                **preview_data,
                "selected_customer_coupon_ids": str(selected_claim.pk),
            },
        )
        empty_response = self.client.post(
            preview_url,
            {
                **preview_data,
                "selected_customer_coupon_ids": "",
            },
        )
        unauthorized_response = self.client.post(
            preview_url,
            {
                **preview_data,
                "selected_customer_coupon_ids": str(other_claim.pk),
            },
        )

        self.assertEqual(selected_response.status_code, 200)
        self.assertEqual(selected_response.json()["coupon_discount_amount"], 10_000)
        self.assertEqual(empty_response.status_code, 200)
        self.assertEqual(empty_response.json()["coupon_discount_amount"], 0)
        self.assertEqual(unauthorized_response.status_code, 400)

    def test_redeemed_points_and_coupon_can_be_stacked(self):
        self.create_completed_order(6_000_000)
        self.create_point_balance(100)
        Coupon.objects.create(code="SAVE10", discount_type="percent", discount_value=10)

        order = self.create_checkout_order(
            coupon_code="SAVE10",
            points_to_redeem="1",
        )

        self.assertEqual(order.coupon_discount_amount, 99_000)
        self.assertEqual(order.points_discount_amount, 100)
        self.assertEqual(order.total_amount, 890_900)

    def test_checkout_auto_applies_saved_vouchers_and_stacks_typed_code_and_points(self):
        self.create_point_balance(500)
        wallet_coupon = Coupon.objects.create(
            code="WALLET10",
            discount_type="percent",
            discount_value=10,
            points_cost=100,
        )
        recommendation_coupon = Coupon.objects.create(
            code="PHONE50",
            discount_type="fixed",
            discount_value=50_000,
            is_recommendation_voucher=True,
            recommendation_product=self.product,
        )
        manual_coupon = Coupon.objects.create(
            code="MANUAL20",
            discount_type="fixed",
            discount_value=20_000,
        )
        wallet_claim = CustomerCoupon.objects.create(
            user=self.customer,
            coupon=wallet_coupon,
        )
        recommendation_claim = CustomerCoupon.objects.create(
            user=self.customer,
            coupon=recommendation_coupon,
            recommendation_product=self.product,
            expires_at=timezone.now() + timedelta(hours=24),
        )

        order = self.create_checkout_order(
            coupon_code=manual_coupon.code,
            points_to_redeem="100",
        )

        self.assertEqual(order.coupon_discount_amount, 165_000)
        self.assertEqual(order.points_discount_amount, 10_000)
        self.assertEqual(order.total_amount, 825_000)
        self.assertEqual(order.applied_coupons.count(), 3)
        self.assertEqual(
            set(order.applied_coupons.values_list("coupon__code", flat=True)),
            {"WALLET10", "PHONE50", "MANUAL20"},
        )
        wallet_claim.refresh_from_db()
        recommendation_claim.refresh_from_db()
        self.assertEqual(wallet_claim.status, "redeemed")
        self.assertEqual(recommendation_claim.status, "redeemed")

    def test_checkout_preview_includes_saved_vouchers_typed_code_and_points(self):
        self.create_point_balance(100)
        saved_coupon = Coupon.objects.create(
            code="PREVIEWWALLET",
            discount_type="fixed",
            discount_value=10_000,
            points_cost=100,
        )
        CustomerCoupon.objects.create(
            user=self.customer,
            coupon=saved_coupon,
        )
        Coupon.objects.create(
            code="PREVIEWMANUAL",
            discount_type="fixed",
            discount_value=20_000,
        )
        session = self.client.session
        session["user_id"] = self.customer.pk
        session.save()

        response = self.client.post(
            reverse("checkout_benefit_preview"),
            {
                "coupon_code": "PREVIEWMANUAL",
                "points_to_redeem": "50",
                "subtotal_amount": "1",
                "items": json.dumps([[self.product.pk, 1]]),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["coupon_discount_amount"], 30_000)
        self.assertEqual(response.json()["points_discount_amount"], 5_000)
        self.assertEqual(response.json()["total_amount"], 965_000)
        self.assertEqual(
            {coupon["code"] for coupon in response.json()["applied_coupons"]},
            {"PREVIEWWALLET", "PREVIEWMANUAL"},
        )

    def test_cancelling_stacked_vouchers_restores_each_claim_and_usage_count(self):
        self.create_point_balance(500)
        wallet_coupon = Coupon.objects.create(
            code="CANCELWALLET",
            discount_type="fixed",
            discount_value=10_000,
            points_cost=100,
        )
        recommendation_coupon = Coupon.objects.create(
            code="CANCELPHONE",
            discount_type="fixed",
            discount_value=10_000,
            is_recommendation_voucher=True,
            recommendation_product=self.product,
        )
        wallet_claim = CustomerCoupon.objects.create(
            user=self.customer,
            coupon=wallet_coupon,
        )
        recommendation_claim = CustomerCoupon.objects.create(
            user=self.customer,
            coupon=recommendation_coupon,
            recommendation_product=self.product,
            expires_at=timezone.now() + timedelta(hours=24),
        )
        manual_coupon = Coupon.objects.create(
            code="CANCELMANUAL",
            discount_type="fixed",
            discount_value=10_000,
        )
        order = self.create_checkout_order(
            coupon_code=manual_coupon.code,
            points_to_redeem="50",
        )

        order.status = "cancelled"
        order.save(update_fields=["status", "updated_at"])

        wallet_claim.refresh_from_db()
        recommendation_claim.refresh_from_db()
        wallet_coupon.refresh_from_db()
        recommendation_coupon.refresh_from_db()
        manual_coupon.refresh_from_db()
        self.assertEqual(wallet_claim.status, "available")
        self.assertEqual(recommendation_claim.status, "available")
        self.assertEqual(wallet_coupon.uses_count, 0)
        self.assertEqual(recommendation_coupon.uses_count, 0)
        self.assertEqual(manual_coupon.uses_count, 0)
        self.assertEqual(
            LoyaltyPointTransaction.objects.get(
                order=order,
                transaction_type="refund",
            ).points,
            50,
        )

    def test_invalid_coupon_is_rejected(self):
        with self.assertRaisesMessage(ValueError, "Mã giảm giá không hợp lệ"):
            self.create_checkout_order(coupon_code="DOES-NOT-EXIST")

        self.assertFalse(Order.objects.filter(status="processing").exists())

    def test_customer_can_redeem_all_available_points_at_one_hundred_dong_each(self):
        self.create_point_balance(1_000)
        self.product.price = 200_000
        self.product.save(update_fields=["price"])

        order = self.create_checkout_order(points_to_redeem="1000")

        self.assertEqual(order.points_discount_amount, 100_000)
        self.assertEqual(order.total_amount, 100_000)

    def test_customer_can_redeem_more_than_two_thousand_points(self):
        self.create_point_balance(3_000)
        self.product.price = 3_000_000
        self.product.save(update_fields=["price"])

        order = self.create_checkout_order(points_to_redeem="3000")

        self.assertEqual(order.points_discount_amount, 300_000)
        self.assertEqual(order.total_amount, 2_700_000)

    def test_last_point_only_covers_the_remaining_amount_and_settles_order(self):
        self.create_point_balance(1)
        self.product.price = 138
        self.product.save(update_fields=["price"])
        Coupon.objects.create(
            code="LESS100",
            discount_type="fixed",
            discount_value=100,
        )

        order = self.create_checkout_order(
            coupon_code="LESS100",
            points_to_redeem="1",
        )

        self.assertEqual(order.points_redeemed, 1)
        self.assertEqual(order.points_discount_amount, 38)
        self.assertEqual(order.total_amount, 0)
        self.assertEqual(order.payment_status, "paid")
        self.assertIsNotNone(order.paid_at)

        session = self.client.session
        session["user_id"] = self.customer.pk
        session.save()
        response = self.client.get(reverse("order_payment", args=[order.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Bạn không cần thanh toán thêm.")
        self.assertNotContains(response, '<img class="payment-qr-image"')

    def test_customer_cannot_redeem_more_points_than_their_balance(self):
        self.create_point_balance(1_000)
        self.product.price = 3_000_000
        self.product.save(update_fields=["price"])

        with self.assertRaisesMessage(ValueError, "Bạn có thể dùng tối đa 1,000 điểm"):
            self.create_checkout_order(points_to_redeem="1001")

        self.assertFalse(Order.objects.filter(status="processing").exists())

    def test_customer_can_exchange_points_and_use_owned_voucher(self):
        self.create_point_balance(500)
        coupon = Coupon.objects.create(
            code="PHONE50",
            title="Giảm 50.000đ",
            discount_type="fixed",
            discount_value=50_000,
            points_cost=200,
            usage_limit=1,
        )

        customer_coupon = exchange_points_for_coupon(self.customer.pk, coupon.pk)
        order = self.create_checkout_order(coupon_code="PHONE50")

        customer_coupon.refresh_from_db()
        coupon.refresh_from_db()
        self.assertEqual(customer_coupon.status, "redeemed")
        self.assertEqual(order.customer_coupon, customer_coupon)
        self.assertEqual(order.coupon_discount_amount, 50_000)
        self.assertEqual(coupon.exchanged_count, 1)
        self.assertEqual(coupon.uses_count, 1)
        self.assertEqual(
            LoyaltyPointTransaction.objects.filter(user=self.customer).aggregate(
                total=Sum("points"),
            )["total"],
            300,
        )

    def test_exchange_fails_without_points_or_after_per_customer_limit(self):
        coupon = Coupon.objects.create(
            code="LIMITED",
            discount_type="fixed",
            discount_value=10_000,
            points_cost=100,
        )
        with self.assertRaisesMessage(ValueError, "không có đủ điểm"):
            exchange_points_for_coupon(self.customer.pk, coupon.pk)

        self.create_point_balance(200)
        exchange_points_for_coupon(self.customer.pk, coupon.pk)
        with self.assertRaisesMessage(ValueError, "đã đạt giới hạn"):
            exchange_points_for_coupon(self.customer.pk, coupon.pk)

    def test_exchange_limit_is_enforced_across_customers(self):
        self.create_point_balance(100)
        coupon = Coupon.objects.create(
            code="ONEONLY",
            discount_type="fixed",
            discount_value=10_000,
            points_cost=100,
            exchange_limit=1,
        )
        exchange_points_for_coupon(self.customer.pk, coupon.pk)
        other_customer = User.objects.create(
            name="Other Customer",
            email="other@example.com",
            password="not-used",
            phone="0987654321",
        )
        LoyaltyPointTransaction.objects.create(
            user=other_customer,
            transaction_type="earn",
            points=100,
            qualifying_amount=0,
        )

        with self.assertRaisesMessage(ValueError, "hết lượt đổi"):
            exchange_points_for_coupon(other_customer.pk, coupon.pk)

    def test_another_customer_cannot_use_an_exchanged_voucher(self):
        self.create_point_balance(200)
        coupon = Coupon.objects.create(
            code="OWNED",
            discount_type="fixed",
            discount_value=10_000,
            points_cost=100,
        )
        exchange_points_for_coupon(self.customer.pk, coupon.pk)
        other_customer = User.objects.create(
            name="Other Customer",
            email="other@example.com",
            password="not-used",
            phone="0987654321",
        )

        with self.assertRaisesMessage(ValueError, "chưa đổi hoặc đã sử dụng"):
            create_order_with_stock(
                user=other_customer,
                customer_name=other_customer.name,
                customer_email=other_customer.email,
                customer_phone=other_customer.phone,
                customer_address="456 Rewards Street",
                payment_method="COD",
                items=[(self.product.pk, 1)],
                coupon_code="OWNED",
            )

    def test_cancelling_order_returns_voucher_but_not_exchanged_points(self):
        self.create_point_balance(500)
        coupon = Coupon.objects.create(
            code="RETURN",
            discount_type="fixed",
            discount_value=10_000,
            points_cost=200,
            usage_limit=1,
        )
        customer_coupon = exchange_points_for_coupon(self.customer.pk, coupon.pk)
        order = self.create_checkout_order(coupon_code="RETURN")

        order.status = "cancelled"
        order.save(update_fields=["status", "updated_at"])
        customer_coupon.refresh_from_db()
        coupon.refresh_from_db()

        self.assertEqual(customer_coupon.status, "available")
        self.assertEqual(coupon.uses_count, 0)
        self.assertEqual(
            LoyaltyPointTransaction.objects.filter(user=self.customer).aggregate(
                total=Sum("points"),
            )["total"],
            300,
        )
        self.assertFalse(
            LoyaltyPointTransaction.objects.filter(
                order=order,
                transaction_type="refund",
            ).exists()
        )
        self.create_checkout_order(coupon_code="RETURN")
        customer_coupon.refresh_from_db()
        coupon.refresh_from_db()
        self.assertEqual(customer_coupon.status, "redeemed")
        self.assertEqual(coupon.uses_count, 1)

    def test_checkout_shows_the_available_point_balance_and_conversion(self):
        self.create_point_balance(3_000)
        self.product.price = 3_000_000
        self.product.save(update_fields=["price"])
        session = self.client.session
        session["user_id"] = self.customer.pk
        session.save()

        response = self.client.get(reverse("checkout", args=[self.product.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "1 điểm = 100đ")
        self.assertContains(response, "Voucher của bạn")
        self.assertContains(response, 'max="3000"')
        self.assertContains(response, "checkout-layout")
        self.assertContains(response, "checkout-steps")
        self.assertContains(response, "Rewards Phone")
        self.assertContains(response, "Quay lại sản phẩm")
        self.assertContains(response, "Chi tiết sản phẩm")
        self.assertContains(response, "Sản phẩm</span>")
        self.assertTemplateUsed(response, "checkout.html")
        self.assertTemplateUsed(response, "checkout_cart.html")

    def test_cancelling_order_restores_coupon_usage_once(self):
        self.create_completed_order(6_000_000)
        coupon = Coupon.objects.create(
            code="ONCE",
            discount_type="fixed",
            discount_value=50_000,
            usage_limit=1,
        )
        order = self.create_checkout_order(coupon_code="ONCE")
        with self.assertRaisesMessage(ValueError, "đã hết lượt sử dụng"):
            self.create_checkout_order(coupon_code="ONCE")

        order.status = "cancelled"
        order.save(update_fields=["status", "updated_at"])
        order.save(update_fields=["status", "updated_at"])

        coupon.refresh_from_db()
        self.assertEqual(coupon.uses_count, 0)
        self.assertEqual(
            LoyaltyPointTransaction.objects.filter(
                order=order,
                transaction_type="refund",
            ).count(),
            0,
        )
        self.create_checkout_order(coupon_code="ONCE")
        coupon.refresh_from_db()
        self.assertEqual(coupon.uses_count, 1)

    def test_cancelling_order_refunds_redeemed_points_once(self):
        self.create_completed_order(6_000_000)
        order = self.create_checkout_order(points_to_redeem="100")

        order.status = "cancelled"
        order.save(update_fields=["status", "updated_at"])
        order.save(update_fields=["status", "updated_at"])

        self.assertTrue(
            LoyaltyPointTransaction.objects.filter(
                order=order,
                transaction_type="refund",
                points=100,
            ).exists()
        )
        self.assertEqual(
            LoyaltyPointTransaction.objects.filter(user=self.customer).aggregate(
                total=Sum("points"),
            )["total"],
            600,
        )

    def test_completed_order_earns_points_after_redeeming_points(self):
        self.create_completed_order(6_000_000)
        order = self.create_checkout_order(points_to_redeem="100")

        order.status = "completed"
        order.save(update_fields=["status", "updated_at"])

        self.assertTrue(
            LoyaltyPointTransaction.objects.filter(
                order=order,
                transaction_type="earn",
                points=98,
            ).exists()
        )
