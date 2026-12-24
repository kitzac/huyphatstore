from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Order, Product, User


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
    def test_chatbot_prefers_ai_response_when_available(self):
        Product.objects.create(
            name="Galaxy S24",
            brand="Samsung",
            category="smartphone",
            price=18990000,
            original_price=22990000,
            description="Điện thoại Samsung",
        )

        with patch("store.views.is_gemini_available", return_value=True), patch(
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
