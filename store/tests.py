from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Order, OrderItem, Product, Review, User


class AdminExportReportTests(TestCase):
    def test_admin_can_export_dashboard_report_to_excel(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_export",
            password="adminpass123",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username="admin_export", password="adminpass123")

        response = self.client.get(reverse("admin:export_report"))

        self.assertEqual(response.status_code, 200)
        self.assertIn("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", response["Content-Type"])
        self.assertIn("attachment; filename=", response["Content-Disposition"])


class AdminDashboardProductStatsTests(TestCase):
    def test_dashboard_ranks_rated_products_and_only_counts_completed_sales(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_dashboard",
            password="adminpass123",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username="admin_dashboard", password="adminpass123")

        top_rated = Product.objects.create(name="Top Rated", price=100000)
        lower_rated = Product.objects.create(name="Lower Rated", price=100000)
        best_seller = Product.objects.create(name="Best Seller", price=100000)
        cancelled_only = Product.objects.create(name="Cancelled Only", price=100000)
        Review.objects.create(product=top_rated, rating=5, comment="Excellent")
        Review.objects.create(product=lower_rated, rating=4, comment="Good")

        customer = User.objects.create(
            name="Customer",
            email="dashboard-customer@example.com",
            password="password",
            phone="0123456789",
        )
        completed_order = Order.objects.create(
            user=customer,
            customer_name=customer.name,
            customer_email=customer.email,
            customer_phone=customer.phone,
            customer_address="Test address",
            total_amount=600000,
            status="completed",
        )
        cancelled_order = Order.objects.create(
            user=customer,
            customer_name=customer.name,
            customer_email=customer.email,
            customer_phone=customer.phone,
            customer_address="Test address",
            total_amount=700000,
            status="cancelled",
        )
        OrderItem.objects.create(
            order=completed_order,
            product=best_seller,
            product_name=best_seller.name,
            price=100000,
            quantity=6,
            subtotal=600000,
        )
        OrderItem.objects.create(
            order=completed_order,
            product=top_rated,
            product_name=top_rated.name,
            price=100000,
            quantity=2,
            subtotal=200000,
        )
        OrderItem.objects.create(
            order=cancelled_order,
            product=cancelled_only,
            product_name=cancelled_only.name,
            price=100000,
            quantity=20,
            subtotal=2000000,
        )

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["top_rated_products"]), [top_rated, lower_rated])
        self.assertEqual(
            [(product.name, product.units_sold) for product in response.context["best_selling_products"]],
            [(best_seller.name, 6), (top_rated.name, 2)],
        )
        self.assertNotContains(response, "Cancelled Only")


class OrderReceiptConfirmationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            name="Test Customer",
            email="customer@example.com",
            password="password",
            phone="0123456789",
        )
        self.order = Order.objects.create(
            user=self.user,
            customer_name=self.user.name,
            customer_email=self.user.email,
            customer_phone=self.user.phone,
            customer_address="Test address",
            total_amount=100000,
            status="delivered_received_payment",
            payment_status="paid",
        )
        self.client.post(
            reverse("login"),
            {"email": self.user.email, "password": self.user.password},
        )

    def test_customer_confirmation_completes_delivered_order(self):
        response = self.client.post(reverse("confirm_order_received", args=[self.order.id]))

        self.assertRedirects(response, reverse("order_status", args=[self.order.id]))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "completed")
        self.assertTrue(self.order.customer_confirmed)

    def test_customer_cannot_confirm_order_before_delivery(self):
        self.order.status = "delivering"
        self.order.save(update_fields=["status"])

        response = self.client.post(reverse("confirm_order_received", args=[self.order.id]))

        self.assertRedirects(response, reverse("order_status", args=[self.order.id]))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "delivering")
        self.assertFalse(self.order.customer_confirmed)


class ChatbotAPITests(TestCase):
    def test_chatbot_falls_back_to_store_reply_when_ai_is_unavailable(self):
        Product.objects.create(
            name="Galaxy A35",
            brand="Samsung",
            category="smartphone",
            price=6790000,
            description="Điện thoại chụp ảnh tốt",
        )

        with patch("store.views.generate_chatbot_reply", return_value=None):
            response = self.client.post(
                reverse("chatbot_response"),
                {"message": "Tôi cần điện thoại chụp ảnh tốt"},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("gặp sự cố khi truy cập AI", response.json()["reply"])
        self.assertIn("Galaxy A35", response.json()["reply"])

    def test_chatbot_explains_and_recommends_other_brand_when_budget_has_no_match(self):
        Product.objects.create(
            name="Samsung Galaxy S24",
            brand="Samsung",
            category="smartphone",
            price=15000000,
        )
        Product.objects.create(
            name="Xiaomi Redmi Note",
            brand="Xiaomi",
            category="smartphone",
            price=8000000,
        )

        with patch("store.views.generate_chatbot_reply", return_value=None):
            response = self.client.post(
                reverse("chatbot_response"),
                {"message": "Tôi cần điện thoại Samsung dưới 10 triệu"},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("chưa có sản phẩm Samsung", response.json()["reply"])
        self.assertIn("Xiaomi Redmi Note", response.json()["reply"])
        self.assertIn("Xiaomi Redmi Note", str(response.json().get("product_cards", [])))

    def test_brand_only_query_defaults_to_latest_smartphones_from_that_brand(self):
        Product.objects.create(
            name="Samsung Galaxy A",
            brand="Samsung",
            category="smartphone",
            price=8000000,
        )
        Product.objects.create(
            name="Samsung Tablet B",
            brand="Samsung",
            category="tablet",
            price=9000000,
        )
        Product.objects.create(
            name="Xiaomi Phone C",
            brand="Xiaomi",
            category="smartphone",
            price=7000000,
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Samsung"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        cards = response.json()["product_cards"]
        self.assertEqual([card["name"] for card in cards], ["Samsung Galaxy A"])
        reply = response.json()["reply"].lower()
        self.assertIn("dùng điện thoại để làm gì", reply)
        self.assertIn("camera", reply)
        self.assertIn("ngân sách", reply)

    def test_unavailable_brand_asks_for_budget_and_use_case(self):
        Product.objects.create(
            name="Samsung Galaxy A",
            brand="Samsung",
            category="smartphone",
            price=8000000,
        )
        Product.objects.create(
            name="Xiaomi Phone B",
            brand="Xiaomi",
            category="smartphone",
            price=7000000,
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Nokia"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"].lower()
        self.assertIn("chưa có điện thoại nokia", reply)
        self.assertIn("samsung", reply)
        self.assertIn("xiaomi", reply)
        self.assertIn("ngân sách", reply)
        self.assertIn("camera", reply)
        self.assertEqual(response.json().get("product_cards", []), [])

    def test_new_brand_listing_clears_old_budget_and_camera_context(self):
        Product.objects.create(
            name="Samsung Galaxy Premium",
            brand="Samsung",
            category="smartphone",
            price=20000000,
        )
        self.client.session["chatbot_context"] = {
            "brand": "Samsung",
            "category": "smartphone",
            "budget": 10000000,
            "use_case": "camera",
        }
        self.client.session.save()

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Cửa hàng có những điện thoại Samsung nào?"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["product_cards"][0]["name"], "Samsung Galaxy Premium")

    def test_new_brand_listing_clears_old_brand_exclusion(self):
        Product.objects.create(
            name="Samsung Galaxy Premium",
            brand="Samsung",
            category="smartphone",
            price=20000000,
        )
        Product.objects.create(
            name="Xiaomi Phone Alternative",
            brand="Xiaomi",
            category="smartphone",
            price=10000000,
        )
        session = self.client.session
        session["chatbot_context"] = {
            "exclude_brand": "Samsung",
            "category": "smartphone",
        }
        session.save()

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Samsung"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [card["name"] for card in response.json()["product_cards"]],
            ["Samsung Galaxy Premium"],
        )

    def test_recommendations_rank_by_customer_rating_before_recency(self):
        lower_rated = Product.objects.create(
            name="Samsung Galaxy New",
            brand="Samsung",
            category="smartphone",
            price=8000000,
        )
        higher_rated = Product.objects.create(
            name="Samsung Galaxy Favorite",
            brand="Samsung",
            category="smartphone",
            price=9000000,
        )
        Review.objects.create(product=lower_rated, rating=3, comment="Tạm ổn")
        Review.objects.create(product=higher_rated, rating=5, comment="Rất tốt")

        with patch("store.views.generate_chatbot_reply", return_value=None):
            response = self.client.post(
                reverse("chatbot_response"),
                {"message": "Samsung"},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        names = [card["name"] for card in response.json()["product_cards"]]
        self.assertEqual(names[0], "Samsung Galaxy Favorite")

    def test_chatbot_passes_prior_turns_to_ai_for_follow_up_questions(self):
        Product.objects.create(
            name="Samsung Galaxy A",
            brand="Samsung",
            category="smartphone",
            price=8000000,
        )
        with patch(
            "store.views.generate_chatbot_reply",
            return_value={"reply": "Tôi đang tìm điện thoại Samsung.", "product_cards": []},
        ) as generate_reply:
            self.client.post(
                reverse("chatbot_response"),
                {"message": "Tôi cần điện thoại Samsung"},
                content_type="application/json",
            )
            self.client.post(
                reverse("chatbot_response"),
                {"message": "máy nào dưới 10 triệu"},
                content_type="application/json",
            )

        conversation_history = generate_reply.call_args.args[3]
        session_context = generate_reply.call_args.args[2]
        self.assertEqual(session_context["brand"], "Samsung")
        self.assertEqual(session_context["budget"], 10000000)
        self.assertEqual(conversation_history[0], {"role": "user", "text": "Tôi cần điện thoại Samsung"})
        self.assertEqual(
            conversation_history[1],
            {"role": "assistant", "text": "Tôi đang tìm điện thoại Samsung."},
        )

    def test_chatbot_prefers_ai_response_when_available(self):
        Product.objects.create(
            name="Galaxy S24",
            brand="Samsung",
            category="smartphone",
            price=18990000,
            original_price=22990000,
            description="Điện thoại Samsung",
        )

        with patch(
            "store.views.generate_chatbot_reply",
            return_value={
                "reply": "AI ưu tiên trả lời: Có Galaxy S24 phù hợp cho bạn.",
                "product_cards": [{
                    "id": 1,
                    "name": "Galaxy S24",
                    "price": 18990000,
                    "url": "/products/1/",
                    "image": "",
                }],
            },
        ):
            response = self.client.post(
                reverse("chatbot_response"),
                {"message": "Tôi cần điện thoại Samsung"},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reply"], "AI ưu tiên trả lời: Có Galaxy S24 phù hợp cho bạn.")

    def test_chatbot_returns_store_help_answer(self):
        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Sản phẩm điện thoại có gì?"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["success"], True)
        self.assertIn("điện thoại", response.json()["reply"].lower())

    def test_chatbot_handles_non_phone_category_question(self):
        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Ngoài điện thoại thì ở đây có gì?"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"].lower()
        self.assertIn("laptop", reply)
        self.assertIn("tablet", reply)

    def test_chatbot_rejects_random_question(self):
        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "abc"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("không hiểu", response.json()["reply"].lower())

    def test_chatbot_can_find_product_by_name(self):
        Product.objects.create(
            name="iPhone 15 Pro",
            brand="Apple",
            category="smartphone",
            price=24990000,
            original_price=28990000,
            description="Test product",
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Có iPhone 15 Pro không?"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("iphone 15 pro", reply.lower())
        self.assertIn("24,990,000đ", reply)
        self.assertIn("/products/", reply)

    def test_chatbot_recommends_products_by_need(self):
        Product.objects.create(
            name="Laptop học tập A",
            brand="Dell",
            category="laptop",
            price=14990000,
            original_price=17990000,
            description="Laptop học tập",
        )
        Product.objects.create(
            name="Laptop văn phòng B",
            brand="HP",
            category="laptop",
            price=16990000,
            original_price=19990000,
            description="Laptop văn phòng",
        )
        Product.objects.create(
            name="Phone giá rẻ C",
            brand="Xiaomi",
            category="smartphone",
            price=3990000,
            original_price=4990000,
            description="Smartphone",
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Tôi cần laptop học tập giá hợp lý"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"].lower()
        self.assertIn("laptop", reply)
        self.assertIn("học tập", reply)

    def test_chatbot_returns_product_cards_with_images_and_links(self):
        product = Product.objects.create(
            name="Galaxy S24",
            brand="Samsung",
            category="smartphone",
            price=18990000,
            original_price=22990000,
            description="Điện thoại Samsung",
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Cho tôi xem Galaxy S24"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("product_cards", response.json())
        self.assertIn("/products/", response.json()["product_cards"][0]["url"])
        self.assertIn("name", response.json()["product_cards"][0])

    def test_chatbot_filters_products_by_brand_for_samsung_queries(self):
        Product.objects.create(
            name="Galaxy S24",
            brand="Samsung",
            category="smartphone",
            price=18990000,
            original_price=22990000,
            description="Điện thoại Samsung",
        )
        Product.objects.create(
            name="iPhone 15 Pro",
            brand="Apple",
            category="smartphone",
            price=24990000,
            original_price=28990000,
            description="Điện thoại Apple",
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Có những mẫu điện thoại samsung nào"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Samsung", response.json()["reply"])
        self.assertIn("Galaxy S24", response.json()["reply"])
        self.assertNotIn("iPhone 15 Pro", response.json()["reply"])

    def test_chatbot_ignores_stale_laptop_context_for_samsung_phone_query(self):
        Product.objects.create(
            name="Galaxy S24",
            brand="Samsung",
            category="smartphone",
            price=18990000,
            original_price=22990000,
            description="Điện thoại Samsung",
        )
        Product.objects.create(
            name="Laptop học tập A",
            brand="Dell",
            category="laptop",
            price=14990000,
            original_price=17990000,
            description="Laptop học tập cho sinh viên",
        )

        self.client.post(
            reverse("chatbot_response"),
            {"message": "Tôi cần laptop cho học tập"},
            content_type="application/json",
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Có điện thoại Samsung nào không?"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"].lower()
        self.assertIn("điện thoại", reply)
        self.assertIn("samsung", reply)
        self.assertNotIn("laptop cho học tập", reply)
        self.assertIn("galaxy s24", reply.lower())

    def test_chatbot_excludes_brand_when_user_asks_for_other_brands(self):
        Product.objects.create(
            name="Galaxy S24",
            brand="Samsung",
            category="smartphone",
            price=18990000,
            original_price=22990000,
            description="Điện thoại Samsung",
        )
        Product.objects.create(
            name="iPhone 15 Pro",
            brand="Apple",
            category="smartphone",
            price=24990000,
            original_price=28990000,
            description="Điện thoại Apple",
        )
        Product.objects.create(
            name="Xiaomi 14",
            brand="Xiaomi",
            category="smartphone",
            price=15990000,
            original_price=17990000,
            description="Điện thoại Xiaomi",
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "ngoài samsung còn hãng nào khác"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("Xiaomi 14", reply)
        self.assertIn("iPhone 15 Pro", reply)
        self.assertNotIn("Galaxy S24", reply)

    def test_chatbot_handles_brand_exclusion_with_misspelling_or_variation(self):
        Product.objects.create(
            name="Galaxy S24",
            brand="Samsung",
            category="smartphone",
            price=18990000,
            original_price=22990000,
            description="Điện thoại Samsung",
        )
        Product.objects.create(
            name="iPhone 15 Pro",
            brand="Apple",
            category="smartphone",
            price=24990000,
            original_price=28990000,
            description="Điện thoại Apple",
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "không thích samsung thì còn mẫu nào khác"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("iPhone 15 Pro", reply)
        self.assertNotIn("Galaxy S24", reply)

    def test_chatbot_clears_stale_camera_context_for_student_phone_query(self):
        Product.objects.create(
            name="Galaxy A35",
            brand="Samsung",
            category="smartphone",
            price=6790000,
            original_price=7990000,
            description="Điện thoại tầm trung cho sinh viên",
        )
        Product.objects.create(
            name="iPhone 15",
            brand="Apple",
            category="smartphone",
            price=18990000,
            original_price=21990000,
            description="Điện thoại Apple",
        )
        Product.objects.create(
            name="OPPO A5",
            brand="OPPO",
            category="smartphone",
            price=4690000,
            original_price=5790000,
            description="Được ưa chuộng cho chụp ảnh",
        )

        self.client.post(
            reverse("chatbot_response"),
            {"message": "Tôi cần điện thoại chụp ảnh đẹp"},
            content_type="application/json",
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Điện thoại tầm trung cho sinh viên, không cần iPhone"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"].lower()
        self.assertIn("điện thoại", reply)
        self.assertIn("sinh viên", reply)
        self.assertNotIn("chụp ảnh", reply)
        self.assertNotIn("iphone", reply.lower())
        self.assertIn("galaxy a35", reply.lower())

    def test_chatbot_recommends_by_use_case_like_study(self):
        Product.objects.create(
            name="Laptop học tập A",
            brand="Dell",
            category="laptop",
            price=14990000,
            original_price=17990000,
            description="Laptop học tập cho sinh viên",
        )
        Product.objects.create(
            name="Laptop gaming X",
            brand="ASUS",
            category="laptop",
            price=25990000,
            original_price=31990000,
            description="Laptop gaming mạnh mẽ",
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Tôi cần laptop cho học tập"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("Laptop học tập A", reply)
        self.assertNotIn("Laptop gaming X", reply)

    def test_chatbot_replies_in_a_more_natural_style(self):
        Product.objects.create(
            name="Laptop học tập A",
            brand="Dell",
            category="laptop",
            price=14990000,
            original_price=17990000,
            description="Laptop học tập cho sinh viên, nhẹ, bền bỉ",
        )
        Product.objects.create(
            name="Laptop học tập B",
            brand="HP",
            category="laptop",
            price=16990000,
            original_price=19990000,
            description="Laptop văn phòng và học tập", 
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Tôi cần laptop cho học tập và ngân sách khoảng 20 triệu"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("Nếu bạn đang tìm", reply)
        self.assertIn("Laptop học tập A", reply)

    def test_chatbot_remembers_user_context_across_follow_up_questions(self):
        Product.objects.create(
            name="Laptop học tập A",
            brand="Dell",
            category="laptop",
            price=14990000,
            original_price=17990000,
            description="Laptop học tập cho sinh viên",
        )
        Product.objects.create(
            name="Laptop gaming X",
            brand="ASUS",
            category="laptop",
            price=17990000,
            original_price=21990000,
            description="Laptop gaming mạnh mẽ",
        )

        self.client.post(
            reverse("chatbot_response"),
            {"message": "Tôi cần laptop cho học tập"},
            content_type="application/json",
        )

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Giá dưới 20 triệu"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        reply = response.json()["reply"]
        self.assertIn("Laptop học tập A", reply)
        self.assertNotIn("Laptop gaming X", reply)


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
