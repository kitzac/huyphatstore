from unittest.mock import patch
from io import BytesIO
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from django.urls import reverse
from openpyxl import load_workbook

from .models import Brand, ContactMessage, Order, OrderItem, Product, ProductImage, Review, User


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

    def test_export_includes_dashboard_metrics_daily_sales_and_product_rankings(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_export_details",
            password="adminpass123",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff_user)

        customer = User.objects.create(
            name="Report Customer",
            email="report-customer@example.com",
            password="password",
            phone="0123456789",
        )
        product = Product.objects.create(
            name="Report Smartphone",
            category="smartphone",
            price=300000,
        )
        order = Order.objects.create(
            user=customer,
            customer_name=customer.name,
            customer_email=customer.email,
            customer_phone=customer.phone,
            customer_address="Test address",
            total_amount=600000,
            status="completed",
        )
        OrderItem.objects.create(
            order=order,
            product=product,
            product_name=product.name,
            price=300000,
            quantity=2,
            subtotal=600000,
        )
        cancelled_order = Order.objects.create(
            user=customer,
            customer_name=customer.name,
            customer_email=customer.email,
            customer_phone=customer.phone,
            customer_address="Test address",
            total_amount=900000,
            status="cancelled",
        )
        OrderItem.objects.create(
            order=cancelled_order,
            product=product,
            product_name=product.name,
            price=300000,
            quantity=3,
            subtotal=900000,
        )
        Review.objects.create(product=product, rating=5, comment="Excellent")
        Brand.objects.create(name="Report Brand", categories="smartphone")
        ContactMessage.objects.create(
            name="Report Contact",
            email="contact@example.com",
            phone="0987654321",
            message="Please contact me",
        )
        ProductImage.objects.create(product=product, image="products/report-image.jpg")

        report_date = timezone.localdate()
        response = self.client.get(
            reverse("admin:export_report"),
            {
                "from_date": report_date.isoformat(),
                "to_date": report_date.isoformat(),
                "stats_date": report_date.isoformat(),
                "mode": "revenue",
            },
        )
        workbook = load_workbook(BytesIO(response.content), data_only=True)

        self.assertEqual(
            workbook.sheetnames,
            [
                "Tổng quan", "Doanh thu", "Danh mục", "Sản phẩm", "Đơn hàng",
                "Chi tiết đơn", "Liên hệ", "Hãng", "Người dùng", "Đánh giá",
            ],
        )
        summary = workbook["Tổng quan"]
        self.assertEqual(summary["B9"].value, 600000)
        self.assertEqual(summary["B10"].value, 1)
        self.assertEqual(summary["B11"].value, 2)
        self.assertEqual(summary["B12"].value, 1)
        self.assertEqual(summary["B27"].value, 1)
        self.assertEqual(summary["B28"].value, 1)
        self.assertEqual(summary["B29"].value, 2)
        self.assertEqual(summary["B39"].value, 1)

        revenue_sheet = workbook["Doanh thu"]
        self.assertEqual(revenue_sheet["A6"].value, report_date.strftime("%d/%m/%Y"))
        self.assertEqual(revenue_sheet["B6"].value, 600000)
        self.assertEqual(revenue_sheet["C6"].value, 1)
        self.assertEqual(len(revenue_sheet._charts), 1)

        category_sheet = workbook["Danh mục"]
        self.assertEqual(category_sheet["A5"].value, "Điện thoại")
        self.assertEqual(category_sheet["B5"].value, 1)

        product_sheet = workbook["Sản phẩm"]
        self.assertEqual(product_sheet["A5"].value, product.id)
        self.assertEqual(product_sheet["B5"].value, product.name)
        self.assertEqual(product_sheet["J5"].value, 2)
        self.assertEqual(product_sheet["J5"].number_format, "#,##0")

        order_sheet = workbook["Đơn hàng"]
        self.assertEqual(order_sheet.max_row, 6)
        self.assertEqual(order_sheet["A5"].value, order.id)
        self.assertEqual(order_sheet["D5"].value, "Hoàn thành")
        self.assertEqual(order_sheet["D6"].value, "Đã hủy")

        order_item_sheet = workbook["Chi tiết đơn"]
        self.assertEqual(order_item_sheet.max_row, 6)
        self.assertEqual(order_item_sheet["F5"].value, 2)
        self.assertEqual(order_item_sheet["F5"].number_format, "#,##0")
        self.assertEqual(order_item_sheet["F6"].value, 3)

        self.assertEqual(workbook["Liên hệ"]["C5"].value, "Report Contact")
        self.assertEqual(workbook["Hãng"]["B5"].value, "Report Brand")
        self.assertEqual(workbook["Người dùng"]["B5"].value, "Report Customer")
        self.assertEqual(workbook["Đánh giá"]["G5"].value, "Excellent")
        self.assertNotIn("Ảnh sản phẩm", workbook.sheetnames)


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
        self.assertEqual([product.rating_percent for product in response.context["top_rated_products"]], [100, 80])
        self.assertContains(response, "Biểu đồ cột điểm đánh giá trung bình của sản phẩm")
        self.assertContains(response, "Điểm đánh giá của Top Rated")
        self.assertEqual(response.context["total_review_count"], 2)
        self.assertEqual(
            [(item["rating"], item["count"], item["percent"]) for item in response.context["rating_distribution"]],
            [(5, 1, 50), (4, 1, 50), (3, 0, 0), (2, 0, 0), (1, 0, 0)],
        )
        self.assertEqual(
            [(product.name, product.units_sold) for product in response.context["best_selling_products"]],
            [(best_seller.name, 6), (top_rated.name, 2)],
        )
        self.assertEqual(
            [product.sales_percent for product in response.context["best_selling_products"]],
            [100, 33],
        )
        self.assertContains(response, "Biểu đồ số lượng sản phẩm bán chạy")
        self.assertContains(response, "Số lượng bán của Best Seller")
        self.assertNotContains(response, "Cancelled Only")

    def test_dashboard_groups_statistics_by_day_week_and_month(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_time_stats",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="test-password")

        customer = User.objects.create(
            name="Time Stats Customer",
            email="time-stats-customer@example.com",
            password="test-password",
            phone="0123456789",
        )
        start_date = timezone.localdate().replace(day=1)
        second_date = start_date + timedelta(days=1)
        end_date = start_date + timedelta(days=2)
        for index, order_date in enumerate((start_date, second_date), start=1):
            order = Order.objects.create(
                user=customer,
                customer_name=customer.name,
                customer_email=customer.email,
                customer_phone=customer.phone,
                customer_address="Test address",
                total_amount=index * 100000,
                status="completed",
            )
            Order.objects.filter(pk=order.pk).update(
                created_at=timezone.make_aware(datetime.combine(order_date, time.min))
            )

        date_params = {
            "from_date": start_date.isoformat(),
            "to_date": end_date.isoformat(),
            "stats_scope": "custom",
        }
        daily_response = self.client.get(reverse("admin:index"), {
            **date_params,
            "time_unit": "day",
        })
        weekly_response = self.client.get(reverse("admin:index"), {
            **date_params,
            "time_unit": "week",
        })
        monthly_response = self.client.get(reverse("admin:index"), {
            **date_params,
            "time_unit": "month",
        })

        self.assertEqual(len(daily_response.context["period_stats"]), 3)
        self.assertEqual(len(weekly_response.context["period_stats"]), 1)
        self.assertEqual(weekly_response.context["period_stats"][0]["orders"], 2)
        self.assertEqual(weekly_response.context["period_stats"][0]["revenue"], 300000)
        self.assertEqual(len(monthly_response.context["period_stats"]), 1)
        self.assertEqual(
            monthly_response.context["period_stats"][0]["label"],
            start_date.strftime("Tháng %m/%Y"),
        )

    def test_dashboard_quick_periods_use_today_current_week_and_current_month(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_quick_periods",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="test-password")
        today = timezone.localdate()
        week_start = today - timedelta(days=today.weekday())
        month_start = today.replace(day=1)

        for time_unit, expected_start in (
            ("day", today),
            ("week", week_start),
            ("month", month_start),
        ):
            with self.subTest(time_unit=time_unit):
                response = self.client.get(reverse("admin:index"), {
                    "time_unit": time_unit,
                    "from_date": "2020-01-01",
                    "to_date": "2020-01-02",
                })

                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["from_date_str"], expected_start.isoformat())
                self.assertEqual(response.context["to_date_str"], today.isoformat())
                self.assertEqual(len(response.context["period_stats"]), 1)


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


class ProductComparisonTests(TestCase):
    def setUp(self):
        self.phones = [
            Product.objects.create(
                name=f"Điện thoại {number}",
                category="smartphone",
                price=10000000 + number,
                brand="Huy Phát",
                description=f"RAM: {number} GB\nBộ nhớ: {number * 128} GB",
            )
            for number in range(1, 5)
        ]
        self.laptop = Product.objects.create(
            name="Laptop",
            category="laptop",
            price=20000000,
        )

    def _add_product(self, product):
        return self.client.post(
            reverse("comparison_add"),
            {"product_id": product.id},
            content_type="application/json",
        )

    def test_comparison_accepts_three_products_and_rejects_a_fourth(self):
        for product in self.phones[:3]:
            response = self._add_product(product)
            self.assertEqual(response.status_code, 200)

        response = self._add_product(self.phones[3])

        self.assertEqual(response.status_code, 400)
        self.assertIn("tối đa 3", response.json()["message"])
        self.assertEqual(response.json()["count"], 3)

        response = self.client.post(
            reverse("comparison_remove"),
            {"product_id": self.phones[1].id},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        response = self._add_product(self.phones[3])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 3)

    def test_comparison_rejects_products_from_different_categories(self):
        self.assertEqual(self._add_product(self.phones[0]).status_code, 200)

        response = self._add_product(self.laptop)

        self.assertEqual(response.status_code, 400)
        self.assertIn("cùng loại", response.json()["message"])
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(response.json()["items"][0]["id"], self.phones[0].id)

    def test_comparison_page_renders_product_details_and_shared_specs(self):
        self._add_product(self.phones[0])
        self._add_product(self.phones[1])

        response = self.client.get(reverse("compare_products"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.phones[0].name)
        self.assertContains(response, "RAM")
        self.assertContains(response, "Bộ nhớ")

    def test_comparison_state_handles_invalid_and_missing_product_ids(self):
        invalid_response = self.client.post(
            reverse("comparison_add"),
            {"product_id": "not-an-id"},
            content_type="application/json",
        )
        missing_response = self.client.post(
            reverse("comparison_add"),
            {"product_id": 999999},
            content_type="application/json",
        )

        self.assertEqual(invalid_response.status_code, 400)
        self.assertEqual(missing_response.status_code, 404)
        self.assertEqual(self.client.get(reverse("comparison_state")).json()["count"], 0)

    def test_compare_controls_are_available_on_product_browsing_pages(self):
        pages = [
            reverse("index"),
            f'{reverse("product_list")}?category=smartphone',
            f'{reverse("search_products")}?q=Điện%20thoại%201',
            reverse("product_detail", kwargs={"product_id": self.phones[0].id}),
        ]

        for url in pages:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, f'data-product-id="{self.phones[0].id}"')
