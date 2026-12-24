from datetime import datetime, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from store.models import Coupon, CustomerCoupon, Order, Product, ProductView, User
from store.services.inventory import create_order_with_stock
from store.services.recommendations import recommendation_voucher_terms


class ProductRecommendationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            name="Recommendation User",
            email="recommendations@example.com",
            password="password",
            phone="0900000000",
        )
        self.products = [
            Product.objects.create(
                name=f"Recommendation Phone {index}",
                brand="Samsung" if index < 4 else "Xiaomi",
                category="smartphone",
                price=4_000_000 + index * 100_000,
                stock_quantity=10,
            )
            for index in range(7)
        ]
        self._login(self.client, self.user)

    @staticmethod
    def _login(client, user):
        session = client.session
        session["user_id"] = user.pk
        session["user_name"] = user.name
        session.save()

    def _view_product(self, client, product, count=3):
        for _ in range(count):
            response = client.get(reverse("product_detail", args=[product.pk]))
            self.assertEqual(response.status_code, 200)

    def test_homepage_hides_recommendations_from_guests_and_shows_new_views(self):
        guest_response = self.client_class().get(reverse("index"))
        self.assertNotContains(guest_response, 'class="recommendations-section"')
        self.assertContains(guest_response, 'class="slider"')
        self.assertNotContains(guest_response, 'class="hero-banner"')

        self._view_product(self.client, self.products[0], count=1)
        response = self.client.get(reverse("index"))

        recommendations = response.context["recommendation_products"]
        self.assertEqual(len(recommendations), 5)
        self.assertEqual(
            recommendations[0]["product"].pk,
            self.products[0].pk,
        )
        self.assertEqual(len({item["product"].pk for item in recommendations}), 5)
        self.assertContains(response, 'class="recommendations-section"')
        self.assertContains(response, "Gợi ý sản phẩm phù hợp")
        self.assertNotContains(
            response,
            "Dựa trên sản phẩm bạn đã xem và những lựa chọn tương tự.",
        )
        self.assertContains(response, "/maps/embed?origin=mfe&amp;pb=")
        self.assertContains(response, 'title="Bản đồ cửa hàng Huy Phát Store"')
        self.assertContains(response, 'loading="eager"')
        self.assertNotContains(response, 'class="recommendations-count"')
        self.assertNotContains(response, 'class="recommendation-view-count"')

    def test_homepage_shows_phone_brands_in_alphabetical_order(self):
        Product.objects.create(
            name="Apple Recommendation Phone",
            brand="Apple",
            category="smartphone",
            price=5_000_000,
            stock_quantity=3,
        )
        Product.objects.create(
            name="Acer Recommendation Laptop",
            brand="Acer",
            category="laptop",
            price=10_000_000,
            stock_quantity=3,
        )

        response = self.client.get(reverse("index"))

        self.assertEqual(
            response.context["phone_brands"],
            ["Apple", "Samsung", "Xiaomi"],
        )
        self.assertContains(response, "Hãng điện thoại")
        self.assertNotContains(response, "Khám phá theo thương hiệu")
        self.assertNotContains(response, "Chọn hãng để xem sản phẩm")
        self.assertContains(response, 'id="home-phone-brands-toggle"')
        self.assertContains(response, 'href="/products/?category=smartphone"')
        self.assertContains(response, "brand=Apple")

    def test_homepage_shows_laptop_and_tablet_brands_by_category(self):
        for name, brand, category in (
            ("Lenovo Recommendation Laptop", "Lenovo", "laptop"),
            ("Asus Recommendation Laptop", "Asus", "laptop"),
            ("Xiaomi Recommendation Tablet", "Xiaomi", "tablet"),
            ("Apple Recommendation Tablet", "Apple", "tablet"),
        ):
            Product.objects.create(
                name=name,
                brand=brand,
                category=category,
                price=5_000_000,
                stock_quantity=3,
            )

        response = self.client.get(reverse("index"))

        self.assertEqual(response.context["laptop_brands"], ["Asus", "Lenovo"])
        self.assertEqual(response.context["tablet_brands"], ["Apple", "Xiaomi"])
        self.assertContains(response, "Hãng laptop")
        self.assertContains(response, "Hãng máy tính bảng")
        self.assertContains(
            response,
            'href="/products/?category=laptop&amp;brand=Asus"',
        )
        self.assertContains(
            response,
            'href="/products/?category=tablet&amp;brand=Apple"',
        )
        self.assertContains(response, 'href="/products/?category=laptop"')
        self.assertContains(response, 'href="/products/?category=tablet"')

    def test_third_product_view_creates_tiered_product_voucher(self):
        product = self.products[0]
        self._view_product(self.client, product)

        product_view = ProductView.objects.get(user=self.user, product=product)
        coupon = Coupon.objects.get(recommendation_product=product)

        self.assertEqual(product_view.view_count, 3)
        self.assertEqual(product_view.recommendation_view_count, 3)
        self.assertTrue(coupon.is_recommendation_voucher)
        self.assertEqual(coupon.title, "Voucher gợi ý sản phẩm")
        self.assertEqual(coupon.discount_type, "percent")
        self.assertEqual(coupon.discount_value, 5)
        self.assertEqual(coupon.maximum_discount_amount, 500_000)
        self.assertEqual(coupon.minimum_order_amount, product.price)
        homepage = self.client.get(reverse("index"))
        self.assertContains(homepage, "data-recommendation-voucher")

    def test_viewed_products_stay_ranked_until_ordered(self):
        self.products[0].category = "tablet"
        self.products[0].save(update_fields=["category"])
        self.products[1].category = "other"
        self.products[1].save(update_fields=["category"])

        for product, view_count in zip(self.products, (10, 9, 8, 7, 6, 5)):
            ProductView.objects.create(
                user=self.user,
                product=product,
                view_count=view_count,
                recommendation_view_count=view_count,
            )

        def recommended_product_ids():
            response = self.client.get(reverse("index"))
            return [
                item["product"].pk
                for item in response.context["recommendation_products"]
            ]

        recommendations = recommended_product_ids()
        self.assertEqual(recommendations[:2], [product.pk for product in self.products[:2]])
        self.assertEqual(len(recommendations), 5)
        self.assertEqual(len(set(recommendations)), 5)

        order = create_order_with_stock(
            user=self.user,
            customer_name=self.user.name,
            customer_email=self.user.email,
            customer_phone=self.user.phone,
            customer_address="Test address",
            payment_method="COD",
            items=[(self.products[0].pk, 1)],
        )
        order.status = "completed"
        order.save(update_fields=["status"])

        recommendations_after_purchase = recommended_product_ids()
        self.assertEqual(
            recommendations_after_purchase[:2],
            [product.pk for product in self.products[1:3]],
        )
        self.assertEqual(len(recommendations_after_purchase), 5)
        self.assertNotIn(self.products[0].pk, recommendations_after_purchase[:2])
        self.assertEqual(len(set(recommendations_after_purchase)), 5)

    def test_completed_purchase_resets_view_history_and_allows_re_recommendation(self):
        product = self.products[0]
        self._view_product(self.client, product, count=4)
        product_view = ProductView.objects.get(user=self.user, product=product)
        self.assertEqual(product_view.recommendation_view_count, 4)

        order = create_order_with_stock(
            user=self.user,
            customer_name=self.user.name,
            customer_email=self.user.email,
            customer_phone=self.user.phone,
            customer_address="Test address",
            payment_method="COD",
            items=[(product.pk, 1)],
        )
        order.status = "completed"
        order.save(update_fields=["status"])

        product_view.refresh_from_db()
        self.assertEqual(product_view.view_count, 0)
        self.assertEqual(product_view.recommendation_view_count, 0)

        self._view_product(self.client, product, count=2)
        product_view.refresh_from_db()
        self.assertEqual(product_view.view_count, 2)
        self.assertEqual(product_view.recommendation_view_count, 2)

        response = self.client.get(reverse("index"))
        recommendation_ids = [
            item["product"].pk
            for item in response.context["recommendation_products"]
        ]
        self.assertEqual(recommendation_ids[0], product.pk)
        self.assertEqual(len(recommendation_ids), 5)

    def test_existing_view_history_enters_recommendations_after_a_new_view(self):
        ProductView.objects.create(
            user=self.user,
            product=self.products[0],
            view_count=20,
        )

        response = self.client.get(reverse("index"))
        self.assertEqual(len(response.context["recommendation_products"]), 5)

        self._view_product(self.client, self.products[0], count=1)
        response = self.client.get(reverse("index"))
        recommendations = response.context["recommendation_products"]
        self.assertEqual(len(recommendations), 5)
        self.assertEqual(recommendations[0]["product"].pk, self.products[0].pk)
        self.assertEqual(len({item["product"].pk for item in recommendations}), 5)
        self.assertEqual(
            ProductView.objects.get(user=self.user, product=self.products[0]).recommendation_view_count,
            1,
        )

    def test_homepage_shows_fixed_discount_value_when_admin_edits_voucher(self):
        product = self.products[0]
        self._view_product(self.client, product)
        coupon = Coupon.objects.get(recommendation_product=product)
        coupon.discount_type = "fixed"
        coupon.discount_value = 100_000
        coupon.save(update_fields=["discount_type", "discount_value"])

        response = self.client.get(reverse("index"))

        self.assertContains(response, "100.000₫")

    def test_price_tiers_cover_selected_boundaries(self):
        self.assertEqual(recommendation_voucher_terms(4_999_999), (5, 500_000))
        self.assertEqual(recommendation_voucher_terms(5_000_000), (10, 1_000_000))
        self.assertEqual(recommendation_voucher_terms(10_000_000), (10, 1_000_000))
        self.assertEqual(recommendation_voucher_terms(10_000_001), (15, 1_500_000))

    def test_claim_is_product_specific_and_expires_after_24_hours_without_extension(self):
        product = self.products[0]
        self._view_product(self.client, product)
        claim_url = reverse("claim_product_recommendation_voucher", args=[product.pk])

        first_response = self.client.post(claim_url)
        self.assertEqual(first_response.status_code, 201)
        self.assertTrue(first_response.json()["created"])
        wallet_response = self.client.get(reverse("my_vouchers"))
        self.assertContains(wallet_response, first_response.json()["code"])
        self.assertContains(wallet_response, "Sẵn sàng sử dụng")
        homepage = self.client.get(reverse("index"))
        self.assertContains(homepage, "Voucher đã sẵn sàng")
        self.assertContains(homepage, "Hãy sử dụng voucher của bạn")
        self.assertNotContains(homepage, "data-recommendation-voucher")

        first_claim = CustomerCoupon.objects.get(user=self.user, recommendation_product=product)
        first_expiry = first_claim.expires_at
        self.assertEqual(
            round((first_expiry - timezone.now()).total_seconds()),
            86_400,
        )
        self.assertContains(homepage, "Voucher đã sẵn sàng")
        self.assertContains(
            homepage,
            f'class="recommendation-view-link" href="{reverse("product_detail", args=[product.pk])}"',
        )

        repeat_response = self.client.post(claim_url)
        self.assertEqual(repeat_response.status_code, 200)
        self.assertFalse(repeat_response.json()["created"])
        first_claim.refresh_from_db()
        self.assertEqual(first_claim.expires_at, first_expiry)
        self.assertEqual(CustomerCoupon.objects.filter(user=self.user).count(), 1)

        first_claim.expires_at = timezone.now() - timedelta(seconds=1)
        first_claim.save(update_fields=["expires_at"])
        expired_homepage = self.client.get(reverse("index"))
        self.assertNotContains(expired_homepage, "Voucher đã sẵn sàng")
        self.assertContains(expired_homepage, "data-recommendation-voucher")
        self.assertContains(
            expired_homepage,
            f'class="recommendation-view-link" href="{reverse("product_detail", args=[product.pk])}"',
        )

        renewed_response = self.client.post(claim_url)
        self.assertEqual(renewed_response.status_code, 201)
        self.assertTrue(renewed_response.json()["created"])
        first_claim.refresh_from_db()
        self.assertEqual(first_claim.status, "available")
        self.assertAlmostEqual(
            (first_claim.expires_at - timezone.now()).total_seconds(),
            86_400,
            delta=2,
        )

        another_user = User.objects.create(
            name="Another Recommendation User",
            email="another-recommendations@example.com",
            password="password",
            phone="0900000001",
        )
        another_client = self.client_class()
        self._login(another_client, another_user)
        self._view_product(another_client, product)
        another_response = another_client.post(claim_url)

        self.assertEqual(another_response.status_code, 201)
        self.assertEqual(another_response.json()["code"], first_response.json()["code"])
        self.assertEqual(
            CustomerCoupon.objects.filter(
                coupon=first_claim.coupon,
                recommendation_product=product,
            ).count(),
            2,
        )
        another_claim = CustomerCoupon.objects.get(
            user=another_user,
            recommendation_product=product,
        )
        self.assertGreater(another_claim.expires_at, first_claim.expires_at)
        self.assertEqual(
            round((another_claim.expires_at - timezone.now()).total_seconds()),
            86_400,
        )

    def test_existing_product_order_does_not_block_claim_or_checkout(self):
        product = self.products[0]
        create_order_with_stock(
            user=self.user,
            customer_name=self.user.name,
            customer_email=self.user.email,
            customer_phone=self.user.phone,
            customer_address="Test address",
            payment_method="COD",
            items=[(product.pk, 1)],
        )
        self._view_product(self.client, product)

        claim_response = self.client.post(
            reverse("claim_product_recommendation_voucher", args=[product.pk])
        )

        self.assertEqual(claim_response.status_code, 201)
        claim = CustomerCoupon.objects.get(
            user=self.user,
            recommendation_product=product,
        )
        next_order = create_order_with_stock(
            user=self.user,
            customer_name=self.user.name,
            customer_email=self.user.email,
            customer_phone=self.user.phone,
            customer_address="Second test address",
            payment_method="COD",
            items=[(product.pk, 1)],
            coupon_code=claim_response.json()["code"],
        )

        self.assertEqual(next_order.customer_coupon_id, claim.pk)
        claim.refresh_from_db()
        self.assertEqual(claim.status, "redeemed")

    def test_account_links_to_voucher_wallet_and_wallet_lists_all_owned_vouchers(self):
        account_response = self.client.get(reverse("info"))
        self.assertContains(account_response, reverse("my_vouchers"))
        self.assertNotContains(account_response, "Kho voucher gần đây")
        self.assertContains(account_response, "Đổi điểm lấy voucher")

        now = timezone.now()
        for index in range(12):
            coupon = Coupon.objects.create(
                code=f"WALLET{index:02d}",
                discount_type="percent",
                discount_value=5,
            )
            CustomerCoupon.objects.create(
                user=self.user,
                coupon=coupon,
                status="redeemed" if index == 1 else "available",
                expires_at=(
                    now - timedelta(seconds=1)
                    if index == 0
                    else now + timedelta(hours=12)
                ),
            )

        other_user = User.objects.create(
            name="Other Wallet User",
            email="other-wallet@example.com",
            password="password",
            phone="0900000002",
        )
        other_coupon = Coupon.objects.create(
            code="OTHERWALLET",
            discount_type="fixed",
            discount_value=100_000,
        )
        CustomerCoupon.objects.create(user=other_user, coupon=other_coupon)

        response = self.client.get(reverse("my_vouchers"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_vouchers.html")
        self.assertEqual(response.context["voucher_filter"], "available")
        self.assertEqual(response.context["voucher_counts"]["available"], 10)
        self.assertEqual(response.context["voucher_counts"]["redeemed"], 1)
        self.assertEqual(response.context["voucher_counts"]["expired"], 1)
        self.assertEqual(len(response.context["customer_coupons"]), 10)
        self.assertContains(response, "WALLET02")
        self.assertContains(response, "WALLET11")
        self.assertNotContains(response, "WALLET00")
        self.assertNotContains(response, "WALLET01")
        self.assertNotContains(response, "OTHERWALLET")

        redeemed_response = self.client.get(
            reverse("my_vouchers"),
            {"status": "redeemed"},
        )
        self.assertEqual(redeemed_response.context["voucher_filter"], "redeemed")
        self.assertEqual(len(redeemed_response.context["customer_coupons"]), 1)
        self.assertContains(redeemed_response, "WALLET01")
        self.assertNotContains(redeemed_response, "WALLET02")

        expired_response = self.client.get(
            reverse("my_vouchers"),
            {"status": "expired"},
        )
        self.assertEqual(expired_response.context["voucher_filter"], "expired")
        self.assertEqual(len(expired_response.context["customer_coupons"]), 1)
        self.assertContains(expired_response, "WALLET00")
        self.assertNotContains(expired_response, "WALLET02")

    def test_wallet_claim_saves_a_valid_coupon_code(self):
        coupon = Coupon.objects.create(
            code="WALLETCODE",
            discount_type="percent",
            discount_value=10,
            usage_limit=2,
        )

        response = self.client.post(
            reverse("my_vouchers"),
            {"coupon_code": "  walletcode  "},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Đã lưu voucher WALLETCODE vào kho của bạn.")
        self.assertContains(response, 'name="coupon_code"')
        self.assertContains(response, "Lưu vào kho")
        self.assertTrue(
            CustomerCoupon.objects.filter(user=self.user, coupon=coupon).exists()
        )

    def test_wallet_claim_rejects_unavailable_coupon_types_and_unknown_codes(self):
        Coupon.objects.create(
            code="INACTIVEWALLET",
            discount_type="percent",
            discount_value=10,
            is_active=False,
        )
        Coupon.objects.create(
            code="EXPIREDWALLET",
            discount_type="percent",
            discount_value=10,
            ends_at=timezone.now() - timedelta(seconds=1),
        )
        Coupon.objects.create(
            code="POINTSWALLET",
            discount_type="percent",
            discount_value=10,
            points_cost=5,
        )
        Coupon.objects.create(
            code="RECOMMENDWALLET",
            discount_type="percent",
            discount_value=10,
            is_recommendation_voucher=True,
            recommendation_product=self.products[0],
        )

        cases = [
            ("UNKNOWNWALLET", "Mã voucher không tồn tại."),
            ("INACTIVEWALLET", "Voucher này hiện không hoạt động."),
            ("EXPIREDWALLET", "Voucher đã hết hạn."),
            ("POINTSWALLET", "cần đổi bằng điểm"),
            ("RECOMMENDWALLET", "chỉ có thể nhận tại sản phẩm áp dụng"),
        ]
        for code, expected_message in cases:
            with self.subTest(code=code):
                response = self.client.post(
                    reverse("my_vouchers"),
                    {"coupon_code": code},
                    follow=True,
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, expected_message)
                self.assertFalse(
                    CustomerCoupon.objects.filter(
                        user=self.user,
                        coupon__code=code,
                    ).exists()
                )

    def test_wallet_claim_rejects_duplicate_and_exhausted_coupon(self):
        coupon = Coupon.objects.create(
            code="DUPLICATEWALLET",
            discount_type="percent",
            discount_value=10,
        )
        first_response = self.client.post(
            reverse("my_vouchers"),
            {"coupon_code": coupon.code},
        )
        self.assertRedirects(first_response, reverse("my_vouchers"))

        duplicate_response = self.client.post(
            reverse("my_vouchers"),
            {"coupon_code": coupon.code},
            follow=True,
        )
        self.assertContains(duplicate_response, "đã có trong kho")
        self.assertEqual(
            CustomerCoupon.objects.filter(user=self.user, coupon=coupon).count(),
            1,
        )

        limited_coupon = Coupon.objects.create(
            code="LIMITEDWALLET",
            discount_type="percent",
            discount_value=10,
            usage_limit=1,
        )
        another_user = User.objects.create(
            name="Limited Voucher User",
            email="limited-voucher@example.com",
            password="password",
            phone="0900000003",
        )
        CustomerCoupon.objects.create(
            user=another_user,
            coupon=limited_coupon,
        )
        exhausted_response = self.client.post(
            reverse("my_vouchers"),
            {"coupon_code": limited_coupon.code},
            follow=True,
        )
        self.assertContains(exhausted_response, "đã hết lượt sử dụng")
        self.assertFalse(
            CustomerCoupon.objects.filter(
                user=self.user,
                coupon=limited_coupon,
            ).exists()
        )

    def test_voucher_wallet_requires_login(self):
        response = self.client_class().get(reverse("my_vouchers"))

        self.assertRedirects(response, reverse("login"))

    def test_claim_requires_three_views_and_login(self):
        product = self.products[0]
        claim_url = reverse("claim_product_recommendation_voucher", args=[product.pk])
        self.assertEqual(self.client_class().post(claim_url).status_code, 401)

        self._view_product(self.client, product, count=2)
        response = self.client.post(claim_url)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(Coupon.objects.filter(recommendation_product=product).exists())
        self.assertFalse(CustomerCoupon.objects.exists())

    def test_product_voucher_cannot_be_used_for_another_product(self):
        product = self.products[0]
        other_product = self.products[1]
        self._view_product(self.client, product)
        claim_response = self.client.post(
            reverse("claim_product_recommendation_voucher", args=[product.pk])
        )
        coupon_code = claim_response.json()["code"]

        with self.assertRaisesMessage(ValueError, "chỉ áp dụng cho sản phẩm"):
            create_order_with_stock(
                user=self.user,
                customer_name=self.user.name,
                customer_email=self.user.email,
                customer_phone=self.user.phone,
                customer_address="Test address",
                payment_method="COD",
                items=[(other_product.pk, 1)],
                coupon_code=coupon_code,
            )

        self.assertFalse(Order.objects.exists())

    def test_product_voucher_only_discounts_its_matching_cart_product(self):
        product = self.products[0]
        other_product = self.products[1]
        self._view_product(self.client, product)
        claim_response = self.client.post(
            reverse("claim_product_recommendation_voucher", args=[product.pk])
        )
        order = create_order_with_stock(
            user=self.user,
            customer_name=self.user.name,
            customer_email=self.user.email,
            customer_phone=self.user.phone,
            customer_address="Test address",
            payment_method="COD",
            items=[(product.pk, 1), (other_product.pk, 1)],
            coupon_code=claim_response.json()["code"],
        )

        self.assertEqual(order.coupon_discount_amount, product.price * 5 // 100)
        self.assertEqual(
            order.subtotal_amount,
            product.price + other_product.price,
        )
        self.assertEqual(order.customer_coupon.recommendation_product_id, product.pk)
        self.assertEqual(order.customer_coupon.status, "redeemed")

    def test_expired_recommendation_claim_cannot_be_used(self):
        product = self.products[0]
        self._view_product(self.client, product)
        claim_response = self.client.post(
            reverse("claim_product_recommendation_voucher", args=[product.pk])
        )
        claim = CustomerCoupon.objects.get(user=self.user, recommendation_product=product)
        claim.expires_at = timezone.make_aware(datetime(2020, 1, 1))
        claim.save(update_fields=["expires_at"])

        with self.assertRaisesMessage(ValueError, "chưa nhận voucher này"):
            create_order_with_stock(
                user=self.user,
                customer_name=self.user.name,
                customer_email=self.user.email,
                customer_phone=self.user.phone,
                customer_address="Test address",
                payment_method="COD",
                items=[(product.pk, 1)],
                coupon_code=claim_response.json()["code"],
            )
