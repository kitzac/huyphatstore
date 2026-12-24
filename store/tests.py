from unittest.mock import Mock, patch
from io import BytesIO
from datetime import datetime, time, timedelta
from types import SimpleNamespace
import json
import tempfile
import threading

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone
from django.urls import reverse
from openpyxl import load_workbook
from PIL import Image

from .models import AdminAIChatConversation, AdminAIChatTurn, Brand, ContactMessage, Coupon, CustomerAIChatConversation, CustomerAIChatTurn, CustomerCoupon, LoyaltyPointTransaction, Order, OrderItem, PaymentTransaction, Product, ProductFavorite, ProductImage, Review, ReviewMedia, User, UserAddress
from .services.chatbot_ai import (
    generate_admin_ai_reply,
    get_quick_customer_reply,
    get_quick_admin_reply,
    get_product_performance_recommendations,
)
from .services.admin_ai_analytics import (
    InvalidAdminReportingPeriod,
    build_admin_ai_performance_context,
    resolve_admin_reporting_period,
)


class AdminAiChatServiceTests(SimpleTestCase):
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status")
    def test_quick_greeting_replies_without_calling_gemini(self, get_ai_status_mock, genai_mock):
        result = generate_admin_ai_reply("Hello!", {})

        self.assertEqual(result["status"], "active")
        self.assertIn("Xin chào", result["reply"])
        get_ai_status_mock.assert_not_called()
        genai_mock.Client.assert_not_called()

    def test_quick_reply_normalizes_vietnamese_greetings_and_thanks(self):
        self.assertIn("Xin chào", get_quick_admin_reply("  XIN CHÀO!  "))
        self.assertIn("Rất vui", get_quick_admin_reply("Cảm ơn bạn"))
        self.assertIn("chưa có dữ liệu thời tiết trực tiếp", get_quick_admin_reply("Thời tiết hôm nay thế nào?"))
        self.assertIn("phản hồi khách nhanh", get_quick_admin_reply("Nêu 3 việc cải thiện chăm sóc khách hàng"))
        self.assertIn("chưa lưu thời hạn bảo hành", get_quick_admin_reply("Hàng bảo hành bao lâu?"))
        self.assertIn("COD", get_quick_admin_reply("Khách có thể thanh toán bằng cách nào?"))
        self.assertIsNone(get_quick_admin_reply("Tổng hợp báo cáo doanh thu hôm nay"))
        self.assertIsNone(get_quick_admin_reply("Đơn VietQR hôm nay có bao nhiêu?"))
        self.assertIsNone(get_quick_admin_reply("Tôi nên cải thiện chất lượng ra sao?"))

    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="missing_key")
    def test_warranty_question_is_answered_without_gemini_or_inventing_a_duration(
        self,
        _get_ai_status,
        genai_mock,
    ):
        result = generate_admin_ai_reply("Hàng bảo hành bao lâu?", {})

        self.assertEqual(result["status"], "active")
        self.assertIn("chưa lưu thời hạn bảo hành", result["reply"])
        self.assertNotRegex(result["reply"], r"\d+\s*(tháng|năm)")
        genai_mock.Client.assert_not_called()

    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="missing_key")
    def test_admin_can_get_internal_metrics_without_gemini(self, _get_ai_status, genai_mock):
        context = {
            "average_rating": 4.25,
            "total_reviews": 8,
            "rating_distribution": {"4": 6, "5": 2},
            "total_products": 12,
            "products_by_category": {"Điện thoại": 7, "Laptop": 5},
            "orders_by_status": {"Hoàn thành": 4, "Đang giao hàng": 2},
            "completed_revenue": 32000000,
            "best_selling_products": [{"name": "Phone X", "units_sold": 3}],
        }

        answers = {
            "Điểm đánh giá hiện tại thế nào?": "4.25/5",
            "Có bao nhiêu sản phẩm trong danh mục?": "12 sản phẩm",
            "Có bao nhiêu đơn hàng?": "Hoàn thành: 4",
            "Doanh thu đơn hoàn thành là bao nhiêu?": "32,000,000 đ",
            "Sản phẩm nào bán chạy?": "Phone X (3 sản phẩm)",
        }
        for question, expected in answers.items():
            with self.subTest(question=question):
                result = generate_admin_ai_reply(question, context)
                self.assertEqual(result["status"], "active")
                self.assertIn(expected, result["reply"])

        genai_mock.Client.assert_not_called()

    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="missing_key")
    def test_unrecognized_question_gets_honest_local_guidance_without_gemini(
        self,
        _get_ai_status,
        genai_mock,
    ):
        result = generate_admin_ai_reply("Hàng này bảo hành tới khi nào?", {})

        self.assertEqual(result["status"], "active")
        self.assertIn("chưa lưu thời hạn bảo hành", result["reply"])
        genai_mock.Client.assert_not_called()

    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status")
    def test_weather_question_gets_fast_honest_reply_without_gemini(
        self,
        get_ai_status_mock,
        genai_mock,
    ):
        result = generate_admin_ai_reply("Thời tiết hôm nay thế nào?", {})

        self.assertEqual(result["status"], "active")
        self.assertIn("chưa có dữ liệu thời tiết trực tiếp", result["reply"])
        get_ai_status_mock.assert_not_called()
        genai_mock.Client.assert_not_called()

    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_chat_uses_fast_model_without_web_search_and_keeps_context(
        self,
        _get_ai_status,
        genai_mock,
    ):
        genai_mock.Client.return_value.models.generate_content.return_value = SimpleNamespace(
            text="Ưu tiên kiểm tra nhóm sản phẩm có điểm thấp."
        )

        result = generate_admin_ai_reply(
            "Nên cải thiện gì trước?",
            {"average_rating": 3.5, "total_reviews": 8},
            [{"role": "user", "text": "Điểm đánh giá hiện tại thế nào?"}],
        )

        self.assertEqual(result["status"], "active")
        self.assertIn("Ưu tiên", result["reply"])
        request = genai_mock.Client.return_value.models.generate_content.call_args.kwargs
        self.assertEqual(request["model"], "gemini-3.6-flash")
        self.assertEqual(request["config"]["max_output_tokens"], 420)
        self.assertEqual(request["config"]["thinking_config"]["thinking_level"], "low")
        http_options = genai_mock.Client.call_args.kwargs["http_options"]
        self.assertEqual(http_options["timeout"], 12000)
        self.assertEqual(http_options["retry_options"]["attempts"], 2)
        self.assertEqual(http_options["retry_options"]["initial_delay"], 1.0)
        self.assertEqual(http_options["retry_options"]["max_delay"], 4.0)
        self.assertNotIn("tools", request)
        self.assertIn("Điểm đánh giá hiện tại thế nào?", request["contents"])
        self.assertIn('"average_rating": 3.5', request["contents"])
        self.assertIn("trả lời đủ từng ý", request["contents"])
        self.assertIn("Chỉ chào hỏi khi người dùng", request["contents"])

    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_revenue_advice_uses_gemini_instead_of_returning_only_revenue(
        self,
        _get_ai_status,
        genai_mock,
    ):
        genai_mock.Client.return_value.models.generate_content.return_value = SimpleNamespace(
            text="Ưu tiên sản phẩm bán tốt, kiểm tra tồn kho và theo dõi tỷ lệ hoàn thành đơn."
        )
        context = {
            "completed_revenue": 32000000,
            "completed_order_count": 4,
            "best_selling_products": [{"name": "Phone X", "units_sold": 3}],
        }

        result = generate_admin_ai_reply(
            "Cần làm gì để cải thiện doanh thu?",
            context,
        )

        self.assertIn("Ưu tiên sản phẩm bán tốt", result["reply"])
        request = genai_mock.Client.return_value.models.generate_content.call_args.kwargs
        self.assertIn('"completed_revenue": 32000000', request["contents"])
        self.assertIn("2–4 bước cụ thể", request["contents"])

    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_chat_keeps_last_sixteen_messages_from_persisted_history(
        self,
        _get_ai_status,
        genai_mock,
    ):
        genai_mock.Client.return_value.models.generate_content.return_value = SimpleNamespace(
            text="Tôi sẽ dựa trên nội dung trao đổi gần đây."
        )
        history = [
            {"role": "user", "text": f"Trao đổi cũ {index}"}
            for index in range(17)
        ]

        result = generate_admin_ai_reply(
            "Hãy tiếp tục từ trao đổi gần đây.",
            {},
            history,
        )

        self.assertEqual(result["status"], "active")
        prompt = genai_mock.Client.return_value.models.generate_content.call_args.kwargs["contents"]
        self.assertNotIn("Trao đổi cũ 0", prompt)
        self.assertIn("Trao đổi cũ 1", prompt)
        self.assertIn("Trao đổi cũ 16", prompt)

    @patch("store.services.chatbot_ai.get_ai_status", return_value="missing_key")
    def test_chat_reports_when_ai_is_not_configured(self, _get_ai_status):
        result = generate_admin_ai_reply("Nên cải thiện gì trước?", {})

        self.assertEqual(result["status"], "active")
        self.assertIn("chưa tìm thấy thông tin", result["reply"])


class AdminAiAnalyticsPeriodTests(SimpleTestCase):
    def setUp(self):
        self.today = datetime(2026, 11, 25).date()

    def test_resolves_relative_and_explicit_vietnamese_reporting_periods(self):
        cases = (
            ("doanh thu hôm nay", self.today, self.today),
            ("đơn hàng hôm qua", self.today - timedelta(days=1), self.today - timedelta(days=1)),
            ("báo cáo tuần này", datetime(2026, 11, 23).date(), self.today),
            ("doanh thu tháng trước", datetime(2026, 10, 1).date(), datetime(2026, 10, 31).date()),
            (
                "tổng hợp từ ngày 20/11/2026 đến ngày 25/11/2026",
                datetime(2026, 11, 20).date(),
                self.today,
            ),
            ("sản phẩm tháng 11/2025", datetime(2025, 11, 1).date(), datetime(2025, 11, 30).date()),
            ("doanh thu 7 ngày gần nhất", datetime(2026, 11, 19).date(), self.today),
        )

        for question, expected_start, expected_end in cases:
            with self.subTest(question=question):
                period = resolve_admin_reporting_period(question, today=self.today)
                self.assertEqual(period["start_date"], expected_start)
                self.assertEqual(period["end_date"], expected_end)
                self.assertTrue(period["is_date_scoped"])

    def test_rejects_invalid_explicit_dates_instead_of_falling_back_to_all_time(self):
        with self.assertRaises(InvalidAdminReportingPeriod):
            resolve_admin_reporting_period("doanh thu ngày 31/02/2026", today=self.today)


class AdminAiAnalyticsDataTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.customer = User.objects.create(
            name="Analytics Customer",
            email="analytics-customer@example.com",
            password="test-password",
            phone="0123456789",
        )
        self.product = Product.objects.create(
            name="Analytics Phone",
            category="smartphone",
            price=300000,
            stock_quantity=4,
        )
        yesterday = self.today - timedelta(days=1)
        self.previous_product = Product.objects.create(
            name="Previous Day Phone",
            category="smartphone",
            price=100000,
        )
        Product.objects.filter(pk=self.previous_product.pk).update(
            created_at=timezone.make_aware(datetime.combine(yesterday, time(10))),
        )

        self._create_completed_order(
            self.today,
            "Analytics Phone",
            300000,
            quantity=2,
        )
        self._create_completed_order(
            yesterday,
            "Previous Day Phone",
            1000000,
            quantity=9,
        )

    def _create_completed_order(self, order_date, product_name, total, quantity):
        order = Order.objects.create(
            user=self.customer,
            customer_name=self.customer.name,
            customer_email=self.customer.email,
            customer_phone=self.customer.phone,
            customer_address="Test address",
            total_amount=total,
            status="completed",
            payment_status="paid",
        )
        created_at = timezone.make_aware(datetime.combine(order_date, time(10)))
        Order.objects.filter(pk=order.pk).update(
            created_at=created_at,
            paid_at=created_at,
        )
        product = self.product if product_name == self.product.name else self.previous_product
        OrderItem.objects.create(
            order=order,
            product=product,
            product_name=product_name,
            price=total // quantity,
            quantity=quantity,
            subtotal=total,
        )

    def test_daily_context_excludes_other_days_and_answers_using_the_selected_period(self):
        question = "Tổng hợp sản phẩm trong ngày hôm nay"
        context = build_admin_ai_performance_context(question, today=self.today)

        self.assertEqual(context["reporting_period"]["label"], "hôm nay (25/11/2026)")
        self.assertEqual(context["total_orders"], 1)
        self.assertEqual(context["completed_order_count"], 1)
        self.assertEqual(context["completed_revenue"], 300000.0)
        self.assertEqual(context["products_sold"], 2)
        self.assertEqual(context["best_selling_products"][0]["name"], "Analytics Phone")
        self.assertEqual(context["new_products_count"], 1)
        self.assertEqual(context["paid_order_count"], 1)

        revenue_reply = generate_admin_ai_reply(
            "Tổng hợp báo cáo doanh thu hôm nay",
            context,
        )["reply"]
        product_reply = generate_admin_ai_reply(question, context)["reply"]
        order_reply = generate_admin_ai_reply(
            "Chỉ ngày hôm nay thôi tính tới thời điểm hiện tại và số đơn hàng hoàn thành",
            context,
        )["reply"]

        self.assertIn("300,000 đ", revenue_reply)
        self.assertNotIn("1,300,000", revenue_reply)
        self.assertIn("bán 2 sản phẩm", product_reply)
        self.assertIn("Có 1 sản phẩm mới", product_reply)
        self.assertIn("Có 1 đơn", order_reply)
        self.assertIn("chưa lưu riêng thời điểm", order_reply)

    def test_chat_api_builds_metrics_for_the_date_in_the_question(self):
        admin_user = get_user_model().objects.create_user(
            username="admin_ai_daily_metrics",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(admin_user)

        with patch(
            "store.admin.generate_admin_ai_reply",
            return_value={"status": "active", "reply": "Báo cáo ngày đã tổng hợp."},
        ) as chat_mock:
            response = self.client.post(
                reverse("admin:admin_ai_chat"),
                data=json.dumps({"message": "Doanh thu hôm nay"}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        context = chat_mock.call_args.args[1]
        self.assertEqual(context["reporting_period"]["mode"], "today")
        self.assertEqual(context["total_orders"], 1)
        self.assertEqual(context["completed_revenue"], 300000.0)

    def test_chat_answers_recent_customer_order_questions_from_order_records(self):
        admin_user = get_user_model().objects.create_user(
            username="admin_ai_recent_orders",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(admin_user)
        recent_customer = User.objects.create(
            name="Recent Order Customer",
            email="recent-order-customer@example.com",
            password="test-password",
            phone="0123456789",
        )
        order = Order.objects.create(
            user=recent_customer,
            customer_name=recent_customer.name,
            customer_email=recent_customer.email,
            customer_phone=recent_customer.phone,
            customer_address="Test address",
            total_amount=self.product.price,
            status="processing",
            payment_status="unpaid",
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.name,
            price=self.product.price,
            quantity=1,
            subtotal=self.product.price,
        )

        with patch(
            "store.admin.generate_admin_ai_reply",
            return_value={"status": "active", "reply": "Trả lời không liên quan."},
        ) as chat_mock:
            responses = [
                self.client.post(
                    reverse("admin:admin_ai_chat"),
                    data=json.dumps({"message": question}),
                    content_type="application/json",
                )
                for question in (
                    "Người dùng nào mới đặt hàng và sản phẩm đó là gì?",
                    "Người dùng nào mới đặt hàng thành công?",
                )
            ]

        for response in responses:
            self.assertEqual(response.status_code, 200)
            self.assertIn("Recent Order Customer", response.json()["reply"])
            self.assertIn("Analytics Phone", response.json()["reply"])
            self.assertIn("Đang xử lý", response.json()["reply"])
        chat_mock.assert_not_called()

    def test_chat_answers_customers_without_matching_orders(self):
        admin_user = get_user_model().objects.create_user(
            username="admin_ai_no_orders",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(admin_user)
        User.objects.create(
            name="No Order Customer",
            email="no-order-customer@example.com",
            password="test-password",
            phone="0123456789",
        )
        User.objects.create(
            name="Staff Account",
            email="staff-account@example.com",
            password="test-password",
            phone="0123456788",
            role="staff",
        )

        with patch(
            "store.admin.generate_admin_ai_reply",
            return_value={"status": "active", "reply": "Trả lời không liên quan."},
        ) as chat_mock:
            responses = [
                self.client.post(
                    reverse("admin:admin_ai_chat"),
                    data=json.dumps({"message": question}),
                    content_type="application/json",
                )
                for question in (
                    "Người dùng nào chưa đặt đơn hàng nào?",
                    "Khách hàng nào chưa đặt đơn hàng thành công?",
                )
            ]

        for response in responses:
            self.assertEqual(response.status_code, 200)
            self.assertIn("No Order Customer", response.json()["reply"])
            self.assertNotIn("Analytics Customer", response.json()["reply"])
            self.assertNotIn("Staff Account", response.json()["reply"])
        chat_mock.assert_not_called()

    def test_chat_answers_latest_customer_registration_from_user_records(self):
        admin_user = get_user_model().objects.create_user(
            username="admin_ai_recent_signup",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(admin_user)
        latest_customer = User.objects.create(
            name="Latest Registered Customer",
            email="latest-registered-customer@example.com",
            password="test-password",
            phone="0123456789",
        )
        latest_created_at = timezone.now() + timedelta(minutes=1)
        User.objects.filter(pk=latest_customer.pk).update(created_at=latest_created_at)
        staff_account = User.objects.create(
            name="Latest Staff Account",
            email="latest-staff-account@example.com",
            password="test-password",
            phone="0123456788",
            role="staff",
        )
        User.objects.filter(pk=staff_account.pk).update(
            created_at=latest_created_at + timedelta(minutes=1)
        )

        with patch(
            "store.admin.generate_admin_ai_reply",
            return_value={"status": "active", "reply": "Trả lời không liên quan."},
        ) as chat_mock:
            responses = [
                self.client.post(
                    reverse("admin:admin_ai_chat"),
                    data=json.dumps({"message": question}),
                    content_type="application/json",
                )
                for question in (
                    "Người dùng nào mới tạo tk gần nhất?",
                    "Tài khoản nào mới tạo gần nhất?",
                )
            ]

        for response in responses:
            self.assertEqual(response.status_code, 200)
            self.assertIn("Latest Registered Customer", response.json()["reply"])
            self.assertNotIn("Latest Staff Account", response.json()["reply"])
            self.assertNotIn(latest_customer.email, response.json()["reply"])
            self.assertNotIn(latest_customer.phone, response.json()["reply"])
        chat_mock.assert_not_called()


class ProductPerformanceRecommendationTests(SimpleTestCase):
    @patch("store.services.chatbot_ai.get_ai_status", return_value="missing_key")
    def test_analyzes_ratings_below_four_stars_and_suggests_improvements(self, _get_ai_status):
        result = get_product_performance_recommendations({5: 2, 3: 1, 2: 2})

        self.assertEqual(result["status"], "off")
        self.assertEqual(result["source"], "local")
        self.assertIn("3.40/5", result["analysis"])
        self.assertIn("3 lượt (60%)", result["analysis"])
        self.assertTrue(any("cải thiện" in item.lower() for item in result["items"]))

    @patch("store.services.chatbot_ai.get_ai_status", return_value="missing_key")
    def test_force_refresh_rotates_local_suggestions_when_gemini_is_unavailable(self, _get_ai_status):
        current = get_product_performance_recommendations({5: 2, 3: 1, 2: 2})
        refreshed = get_product_performance_recommendations({5: 2, 3: 1, 2: 2}, force_refresh=True)

        self.assertNotEqual(refreshed["items"], current["items"])

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="missing_key")
    def test_each_offline_refresh_rotates_to_a_different_suggestion_set(
        self,
        _get_ai_status,
        cache_mock,
    ):
        cached_values = {}
        cache_mock.get.side_effect = lambda key: cached_values.get(key)
        cache_mock.set.side_effect = lambda key, value, timeout: cached_values.__setitem__(key, value)

        results = [
            get_product_performance_recommendations({5: 2, 3: 1, 2: 2}, force_refresh=True)
            for _ in range(4)
        ]

        self.assertTrue(all(left["items"] != right["items"] for left, right in zip(results, results[1:])))
        self.assertEqual(len({tuple(result["items"]) for result in results}), 4)
        self.assertTrue(all("Gemini không khả dụng" in result["message"] for result in results))

    @patch("store.services.chatbot_ai.get_ai_status", return_value="missing_key")
    def test_recommends_maintenance_when_overall_rating_is_at_least_four(self, _get_ai_status):
        result = get_product_performance_recommendations({5: 1, 3: 1})

        self.assertIn("4.00/5", result["analysis"])
        self.assertTrue(any("duy trì" in item.lower() for item in result["items"]))

    @patch("store.services.chatbot_ai.get_ai_status", return_value="missing_key")
    def test_maintenance_analysis_avoids_a_zero_review_count(self, _get_ai_status):
        result = get_product_performance_recommendations({5: 3})

        self.assertIn("đạt mục tiêu từ 4 sao trở lên", result["analysis"])
        self.assertIn("Chưa ghi nhận đánh giá dưới 4 sao", result["analysis"])
        self.assertNotIn("0 lượt", result["analysis"])

    @patch("store.services.chatbot_ai.get_ai_status", return_value="missing_key")
    def test_maintenance_analysis_mentions_nonzero_low_ratings_clearly(self, _get_ai_status):
        result = get_product_performance_recommendations({5: 4, 3: 1})

        self.assertIn("Có 1 đánh giá (20%) dưới 4 sao", result["analysis"])
        self.assertIn("theo dõi phản hồi", result["analysis"])

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_initial_dashboard_view_does_not_call_ai(
        self,
        _get_ai_status,
        genai_mock,
        cache_mock,
    ):
        cache_mock.get.return_value = None

        result = get_product_performance_recommendations({5: 2, 3: 1, 2: 2})

        self.assertEqual(result["status"], "ready")
        self.assertIn("3.40/5", result["analysis"])
        genai_mock.Client.assert_not_called()
        cache_mock.get.assert_called_once()

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_refresh_generates_targeted_recommendations_without_web_search(
        self,
        _get_ai_status,
        genai_mock,
        cache_mock,
    ):
        genai_mock.Client.return_value.models.generate_content.return_value = SimpleNamespace(
            text=(
                '{"analysis":"Điểm trung bình dưới 4 sao, cần cải thiện.","recommendations":'
                '["Rà soát đánh giá.","Kiểm tra quy trình.","Theo dõi kết quả."]}'
            )
        )

        result = get_product_performance_recommendations({5: 2, 3: 1, 2: 2}, force_refresh=True)

        self.assertEqual(result["status"], "active")
        self.assertEqual(result["source"], "gemini")
        self.assertEqual(result["status_label"], "AI đã cập nhật")
        self.assertEqual(result["sources"], [])
        request = genai_mock.Client.return_value.models.generate_content.call_args.kwargs
        self.assertEqual(request["model"], "gemini-3.6-flash")
        self.assertIn("3.40/5", request["contents"])
        self.assertIn("Không tự tạo số lượng khách", request["contents"])
        self.assertIn("Không đề nghị tặng quà", request["contents"])
        self.assertEqual(request["config"]["response_mime_type"], "application/json")
        self.assertNotIn("google_search", str(request))
        http_options = genai_mock.Client.call_args.kwargs["http_options"]
        self.assertEqual(http_options["timeout"], 30000)
        self.assertEqual(http_options["retry_options"]["attempts"], 3)
        self.assertEqual(
            http_options["retry_options"]["http_status_codes"],
            [408, 429, 500, 502, 503, 504],
        )

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_refresh_asks_ai_to_avoid_previous_recommendations(
        self,
        _get_ai_status,
        genai_mock,
        cache_mock,
    ):
        cache_mock.get.return_value = {
            "source": "gemini",
            "items": ["Đề xuất cũ một.", "Đề xuất cũ hai.", "Đề xuất cũ ba."],
        }
        genai_mock.Client.return_value.models.generate_content.return_value = SimpleNamespace(
            text=(
                '{"analysis":"Phân tích mới.","recommendations":'
                '["Đề xuất mới một.","Đề xuất mới hai.","Đề xuất mới ba."]}'
            )
        )

        result = get_product_performance_recommendations({5: 1}, force_refresh=True)

        self.assertEqual(result["status"], "active")
        prompt = genai_mock.Client.return_value.models.generate_content.call_args.kwargs["contents"]
        self.assertIn("Đề xuất cũ một.", prompt)

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_refresh_replaces_identical_gemini_recommendations_with_a_new_set(
        self,
        _get_ai_status,
        genai_mock,
        cache_mock,
    ):
        previous_items = ["Gợi ý cũ một.", "Gợi ý cũ hai.", "Gợi ý cũ ba."]
        cache_mock.get.return_value = {"source": "gemini", "items": previous_items}
        genai_mock.Client.return_value.models.generate_content.return_value = SimpleNamespace(
            text=json.dumps(
                {"analysis": "Phân tích lặp.", "recommendations": previous_items},
                ensure_ascii=False,
            )
        )

        result = get_product_performance_recommendations({5: 1}, force_refresh=True)

        self.assertEqual(result["source"], "local")
        self.assertEqual(result["status_label"], "Gợi ý đã được đổi mới")
        self.assertNotEqual(result["items"], previous_items)
        self.assertIn("giống lần trước", result["message"])

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_force_refresh_does_not_stop_at_a_cached_api_error(
        self,
        _get_ai_status,
        genai_mock,
        cache_mock,
    ):
        cache_mock.get.return_value = {
            "status": "error",
            "message": "Gateway timeout",
            "items": ["Gợi ý trước 1.", "Gợi ý trước 2.", "Gợi ý trước 3."],
        }
        genai_mock.Client.return_value.models.generate_content.return_value = SimpleNamespace(
            text=(
                '{"analysis":"Phân tích mới.","recommendations":'
                '["Gợi ý mới 1.","Gợi ý mới 2.","Gợi ý mới 3."]}'
            )
        )

        result = get_product_performance_recommendations({5: 1}, force_refresh=True)

        self.assertEqual(result["status"], "active")
        genai_mock.Client.return_value.models.generate_content.assert_called_once()

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_stream_refresh_reports_model_request_and_completion_milestones(
        self,
        _get_ai_status,
        genai_mock,
        cache_mock,
    ):
        genai_mock.Client.return_value.models.generate_content.return_value = SimpleNamespace(
            text=(
                '{"analysis":"Phân tích đánh giá.","recommendations":'
                '["Đề xuất một.","Đề xuất hai.","Đề xuất ba."]}'
            )
        )
        progress_callback = Mock()

        result = get_product_performance_recommendations(
            {5: 1},
            force_refresh=True,
            progress_callback=progress_callback,
        )

        request = genai_mock.Client.return_value.models.generate_content.call_args.kwargs
        self.assertEqual(request["model"], "gemini-3.6-flash")
        self.assertEqual(result["status"], "active")
        self.assertIn(10, [call.args[0] for call in progress_callback.call_args_list])
        self.assertIn(82, [call.args[0] for call in progress_callback.call_args_list])
        self.assertEqual(progress_callback.call_args.args[0], 100)

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_refresh_reports_google_quota_errors_instead_of_generic_failure(
        self,
        _get_ai_status,
        genai_mock,
        _cache_mock,
    ):
        quota_error = RuntimeError("quota exceeded")
        quota_error.code = 429
        genai_mock.Client.return_value.models.generate_content.side_effect = quota_error

        result = get_product_performance_recommendations({5: 1}, force_refresh=True)

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["status_label"], "Đã đổi gợi ý · quota Gemini")
        self.assertIn("HTTP 429", result["message"])
        self.assertIn("quota", result["message"].lower())

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_refresh_explains_temporary_gemini_overload_after_all_fallbacks(
        self,
        _get_ai_status,
        genai_mock,
        _cache_mock,
    ):
        overload_error = RuntimeError("model temporarily unavailable")
        overload_error.code = 503
        genai_mock.Client.return_value.models.generate_content.side_effect = overload_error

        result = get_product_performance_recommendations({5: 1}, force_refresh=True)

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["status_label"], "Đã đổi gợi ý · Gemini quá tải")
        self.assertIn("HTTP 503", result["message"])
        self.assertIn("quá tải", result["message"])
        requested_models = [
            call.kwargs["model"]
            for call in genai_mock.Client.return_value.models.generate_content.call_args_list
        ]
        self.assertEqual(
            requested_models,
            ["gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        )

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_refresh_retries_once_after_temporary_gemini_gateway_error(
        self,
        _get_ai_status,
        genai_mock,
        _cache_mock,
    ):
        gateway_error = RuntimeError("gateway timeout")
        gateway_error.code = 504
        genai_mock.Client.return_value.models.generate_content.side_effect = [
            gateway_error,
            SimpleNamespace(
                text=(
                    '{"analysis":"Phân tích mới.","recommendations":'
                    '["Gợi ý mới một.","Gợi ý mới hai.","Gợi ý mới ba."]}'
                )
            ),
        ]

        result = get_product_performance_recommendations({5: 1}, force_refresh=True)

        self.assertEqual(result["status"], "active")
        self.assertEqual(result["source"], "gemini")
        self.assertEqual(
            genai_mock.Client.return_value.models.generate_content.call_count,
            2,
        )
        requested_models = [
            call.kwargs["model"]
            for call in genai_mock.Client.return_value.models.generate_content.call_args_list
        ]
        self.assertEqual(requested_models, ["gemini-3.6-flash", "gemini-3.5-flash-lite"])

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_refresh_falls_back_when_primary_model_returns_invalid_json(
        self,
        _get_ai_status,
        genai_mock,
        _cache_mock,
    ):
        genai_mock.Client.return_value.models.generate_content.side_effect = [
            SimpleNamespace(text="Tôi chưa thể tạo JSON hợp lệ."),
            SimpleNamespace(
                text=(
                    '{"analysis":"Phân tích mới.","recommendations":'
                    '["Gợi ý thay thế một.","Gợi ý thay thế hai.","Gợi ý thay thế ba."]}'
                )
            ),
        ]

        result = get_product_performance_recommendations({5: 1}, force_refresh=True)

        self.assertEqual(result["status"], "active")
        self.assertEqual(result["source"], "gemini")
        self.assertEqual(result["items"], ["Gợi ý thay thế một.", "Gợi ý thay thế hai.", "Gợi ý thay thế ba."])
        requested_models = [
            call.kwargs["model"]
            for call in genai_mock.Client.return_value.models.generate_content.call_args_list
        ]
        self.assertEqual(requested_models, ["gemini-3.6-flash", "gemini-3.5-flash-lite"])

    @patch("store.services.chatbot_ai.cache")
    @patch("store.services.chatbot_ai.genai")
    @patch("store.services.chatbot_ai.get_ai_status", return_value="active")
    def test_repeated_gemini_quota_errors_still_rotate_fallback_suggestions(
        self,
        _get_ai_status,
        genai_mock,
        cache_mock,
    ):
        cached_values = {}
        cache_mock.get.side_effect = lambda key: cached_values.get(key)
        cache_mock.set.side_effect = lambda key, value, timeout: cached_values.__setitem__(key, value)
        quota_error = RuntimeError("quota exceeded")
        quota_error.code = 429
        genai_mock.Client.return_value.models.generate_content.side_effect = quota_error

        results = [
            get_product_performance_recommendations({5: 2, 3: 1, 2: 2}, force_refresh=True)
            for _ in range(4)
        ]

        self.assertTrue(all(result["status"] == "error" for result in results))
        self.assertTrue(all(left["items"] != right["items"] for left, right in zip(results, results[1:])))
        self.assertEqual(len({tuple(result["items"]) for result in results}), 4)
        self.assertTrue(all("HTTP 429" in result["message"] for result in results))


class RegistrationAddressTests(TestCase):
    def test_registration_requires_and_saves_address(self):
        response = self.client.post(
            reverse("register"),
            {
                "name": "New Customer",
                "email": "new-customer@example.com",
                "phone": "0123456789",
                "address": "123 Test Street",
                "password": "test-password",
                "confirm_password": "test-password",
            },
        )

        self.assertRedirects(response, reverse("login"))
        user = User.objects.get(email="new-customer@example.com")
        self.assertEqual(user.address, "123 Test Street")
        self.assertTrue(
            user.saved_addresses.filter(address="123 Test Street", is_default=True).exists()
        )

    def test_registration_rejects_missing_address(self):
        response = self.client.post(
            reverse("register"),
            {
                "name": "New Customer",
                "email": "new-customer@example.com",
                "phone": "0123456789",
                "address": " ",
                "password": "test-password",
                "confirm_password": "test-password",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email="new-customer@example.com").exists())

    def test_profile_update_requires_address(self):
        user = User.objects.create(
            name="Existing Customer",
            email="existing-customer@example.com",
            phone="0123456789",
            address="Current address",
            password="test-password",
        )
        session = self.client.session
        session["user_id"] = user.id
        session.save()

        response = self.client.post(
            reverse("edit_profile"),
            {
                "name": user.name,
                "email": user.email,
                "phone": user.phone,
                "address": " ",
            },
        )

        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.address, "Current address")

    def test_profile_can_add_set_default_and_delete_saved_addresses(self):
        user = User.objects.create(
            name="Address Book User",
            email="address-book@example.com",
            phone="0123456789",
            address="Home Street",
            password="test-password",
        )
        default_address = UserAddress.objects.create(
            user=user,
            label="Nhà riêng",
            address="Home Street",
            is_default=True,
        )
        session = self.client.session
        session["user_id"] = user.id
        session.save()

        add_response = self.client.post(
            reverse("edit_profile"),
            {
                "address_action": "add",
                "address_label": "Công ty",
                "new_address": "Office Street",
            },
        )
        self.assertRedirects(add_response, reverse("edit_profile"), fetch_redirect_response=False)
        office_address = user.saved_addresses.get(address="Office Street")
        self.assertFalse(office_address.is_default)
        self.assertTrue(default_address.is_default)

        default_response = self.client.post(
            reverse("edit_profile"),
            {"address_action": "default", "address_id": office_address.id},
        )
        self.assertRedirects(default_response, reverse("edit_profile"), fetch_redirect_response=False)
        user.refresh_from_db()
        office_address.refresh_from_db()
        self.assertTrue(office_address.is_default)
        self.assertEqual(user.address, "Office Street")

        delete_response = self.client.post(
            reverse("edit_profile"),
            {"address_action": "delete", "address_id": office_address.id},
        )
        self.assertRedirects(delete_response, reverse("edit_profile"), fetch_redirect_response=False)
        user.refresh_from_db()
        default_address.refresh_from_db()
        self.assertTrue(default_address.is_default)
        self.assertEqual(user.address, "Home Street")


class BrandAdminPresentationTests(TestCase):
    def test_brand_change_form_uses_styled_editable_fields(self):
        admin_user = get_user_model().objects.create_user(
            username="brand_detail_presentation",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        brand = Brand.objects.create(name="Detail Presentation Brand", categories="smartphone,laptop")
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_brand_change", args=[brand.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "brand_detail.css")
        self.assertContains(response, 'id="id_name"')
        self.assertContains(response, 'id="id_categories_0"')
        self.assertContains(response, "Detail Presentation Brand")
        self.assertContains(response, "Lưu lại")

    def test_brand_changelist_shows_brand_header_and_category_chips(self):
        admin_user = get_user_model().objects.create_user(
            username="brand_admin_presentation",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        brand = Brand.objects.create(name="Presentation Brand", categories="smartphone,laptop")
        Product.objects.create(name="Presentation Phone", brand=brand.name, price=500000)
        Product.objects.create(name="Presentation Laptop", brand=brand.name, price=1000000)
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_brand_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "DANH MỤC SẢN PHẨM")
        self.assertContains(response, "Quản lý thương hiệu")
        self.assertContains(response, "brand-category-chip")
        self.assertContains(response, "Điện thoại")
        self.assertContains(response, "Laptop")
        self.assertContains(response, "product_count_display")
        self.assertContains(response, "2")
        self.assertContains(response, "1")

    def test_brand_bulk_delete_confirmation_and_submission(self):
        admin_user = get_user_model().objects.create_user(
            username="brand_delete_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        brand = Brand.objects.create(name="Brand To Delete", categories="smartphone")
        self.client.force_login(admin_user)
        changelist_url = reverse("admin:store_brand_changelist")

        confirmation_response = self.client.post(
            changelist_url,
            {
                "action": "delete_selected",
                "index": "0",
                "_selected_action": [brand.pk],
            },
        )

        self.assertEqual(confirmation_response.status_code, 200)
        self.assertContains(confirmation_response, "Brand To Delete")
        self.assertTrue(Brand.objects.filter(pk=brand.pk).exists())

        delete_response = self.client.post(
            changelist_url,
            {
                "action": "delete_selected",
                "index": "0",
                "_selected_action": [brand.pk],
                "post": "yes",
            },
        )

        self.assertEqual(delete_response.status_code, 302)
        self.assertFalse(Brand.objects.filter(pk=brand.pk).exists())


class CouponAdminPresentationTests(TestCase):
    def test_coupon_change_form_uses_styled_editable_fields(self):
        admin_user = get_user_model().objects.create_user(
            username="coupon_detail_presentation",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        coupon = Coupon.objects.create(code="DETAIL10", discount_value=10)
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_coupon_change", args=[coupon.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "coupon_detail.css")
        self.assertContains(response, 'id="id_code"')
        self.assertContains(response, 'id="id_discount_value"')
        self.assertContains(response, 'id="id_starts_at_0"')
        self.assertContains(response, 'id="id_is_active"')
        self.assertContains(response, "coupon-section--recommendation")
        self.assertContains(response, "coupon-section--discount")
        self.assertContains(response, "coupon_admin_form.js")
        self.assertContains(response, "id_is_recommendation_voucher")
        self.assertContains(response, "id_recommendation_product")
        for field_name in (
            "id_discount_type",
            "id_discount_value",
            "id_minimum_order_amount",
            "id_applicable_category",
            "id_usage_limit",
            "id_exchange_limit",
            "id_max_exchange_per_user",
        ):
            self.assertContains(response, f'id="{field_name}"')
        self.assertContains(response, "Đã sử dụng")
        self.assertContains(response, "Lưu lại")


class CustomerCouponAdminPresentationTests(TestCase):
    def test_customer_coupon_change_form_is_styled_and_remains_read_only(self):
        admin_user = get_user_model().objects.create_user(
            username="customer_coupon_detail_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        customer = User.objects.create(
            name="Coupon Customer",
            email="coupon-customer@example.com",
            phone="0123456789",
            address="Home Street",
            password="test-password",
        )
        coupon = Coupon.objects.create(code="DETAIL-GIFT", discount_value=10)
        customer_coupon = CustomerCoupon.objects.create(
            user=customer,
            coupon=coupon,
            status="expired",
        )
        self.client.force_login(admin_user)

        response = self.client.get(
            reverse("admin:store_customercoupon_change", args=[customer_coupon.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "customercoupon_detail.css")
        self.assertContains(response, "coupon-customer@example.com")
        self.assertContains(response, "DETAIL-GIFT")
        self.assertContains(response, "Hết hạn")
        self.assertContains(response, "Ngày đổi")
        self.assertContains(response, 'class="closelink"')
        self.assertNotContains(response, 'id="id_status"')


class AdminFeatureListPresentationTests(TestCase):
    def setUp(self):
        admin_user = get_user_model().objects.create_user(
            username="admin_feature_pages",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(admin_user)

    def test_loyalty_point_transaction_detail_uses_the_styled_read_only_view(self):
        customer = User.objects.create(
            name="Loyalty Detail Customer",
            email="loyalty-detail@example.com",
            password="test-password",
            phone="0123456789",
        )
        transaction = LoyaltyPointTransaction.objects.create(
            user=customer,
            transaction_type="exchange",
            points=-100,
            qualifying_amount=0,
        )

        response = self.client.get(
            reverse("admin:store_loyaltypointtransaction_change", args=[transaction.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "loyaltypointtransaction_detail.css")
        self.assertContains(response, "field-transaction_type")
        self.assertContains(response, "field-points")
        self.assertContains(response, "Đổi điểm lấy ưu đãi")
        self.assertContains(response, "-100")
        self.assertContains(response, "loyalty-detail@example.com")

    def test_payment_transaction_detail_uses_the_styled_read_only_view(self):
        customer = User.objects.create(
            name="Payment Detail Customer",
            email="payment-detail@example.com",
            password="test-password",
            phone="0123456789",
        )
        order = Order.objects.create(
            user=customer,
            customer_name=customer.name,
            customer_email=customer.email,
            customer_phone=customer.phone,
            customer_address="Test address",
            total_amount=250000,
            payment_method="vietqr",
        )
        payment = PaymentTransaction.objects.create(
            order=order,
            request_id="payment-detail-request",
            order_reference="PAYMENT-DETAIL-ORDER",
            amount=order.total_amount,
            status="reported",
        )

        response = self.client.get(
            f"/admin/store/paymenttransaction/{payment.pk}/change/"
        )

        self.assertEqual(response.status_code, 404)

    def test_feature_admin_lists_render_their_visual_headers(self):
        pages = (
            ("admin:store_coupon_changelist", "Quản lý mã giảm giá", "admin-feature-header--coupons"),
            ("admin:store_customercoupon_changelist", "Ưu đãi của khách hàng", "admin-feature-header--customer-coupons"),
            ("admin:store_loyaltypointtransaction_changelist", "Giao dịch điểm thưởng", "admin-feature-header--loyalty"),
            ("admin:store_inventorymovement_changelist", "Lịch sử tồn kho", "admin-feature-header--inventory"),
        )

        for route_name, heading, style_class in pages:
            with self.subTest(page=route_name):
                response = self.client.get(reverse(route_name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, heading)
                self.assertContains(response, style_class)
                self.assertContains(response, "admin-feature-count-value")
                self.assertContains(response, 'class="product-ai-chat-widget"')
                self.assertContains(response, "admin_ai_chat.css")

    def test_inventory_adjustment_page_is_still_available_with_its_existing_overview(self):
        response = self.client.get(reverse("admin:inventory_adjustment"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Quản lý tồn kho")
        self.assertContains(response, "Tổng quan tồn kho")
        self.assertContains(response, 'class="product-ai-chat-widget"')


class UserAdminPresentationTests(TestCase):
    def test_user_change_form_uses_styled_editable_fields(self):
        admin_user = get_user_model().objects.create_user(
            username="user_detail_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        customer = User.objects.create(
            name="Detail Presentation Customer",
            email="detail-presentation@example.com",
            password="unused",
            phone="0123456789",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_user_change", args=[customer.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "user_detail.css")
        self.assertContains(response, 'id="id_name"')
        self.assertContains(response, 'id="id_email"')
        self.assertContains(response, 'id="id_password"')
        self.assertContains(response, 'id="id_role"')
        self.assertContains(response, "Thông tin hệ thống")
        self.assertContains(response, "Lưu lại")

    def test_user_changelist_shows_account_header_and_role_badges(self):
        admin_user = get_user_model().objects.create_user(
            username="user_list_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        User.objects.create(
            name="Presentation Customer",
            email="customer-presentation@example.com",
            password="unused",
            phone="0123456789",
            role="user",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_user_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "QUẢN LÝ TÀI KHOẢN")
        self.assertContains(response, "Danh sách người dùng")
        self.assertContains(response, "user-role-badge--customer")
        self.assertContains(response, "customer-presentation@example.com")


class ProductAdminPresentationTests(TestCase):
    def test_product_change_form_uses_styled_editable_fields_and_image_inline(self):
        admin_user = get_user_model().objects.create_user(
            username="product_detail_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        product = Product.objects.create(
            name="Detail Presentation Product",
            brand="Apple",
            category="smartphone",
            price=500000,
            original_price=600000,
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_product_change", args=[product.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "product_detail.css")
        self.assertContains(response, 'id="id_name"')
        self.assertContains(response, 'id="id_category"')
        self.assertContains(response, 'id="id_price"')
        self.assertContains(response, "Ảnh sản phẩm")

    def test_product_changelist_shows_header_and_product_badges(self):
        admin_user = get_user_model().objects.create_user(
            username="product_list_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        Product.objects.create(
            name="Presentation Product",
            brand="Apple",
            category="smartphone",
            price=500000,
            original_price=600000,
            discount_percent=17,
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_product_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "KHO SẢN PHẨM")
        self.assertContains(response, "Quản lý sản phẩm")
        self.assertContains(response, "product-category-chip")
        self.assertContains(response, "Điện thoại")
        self.assertContains(response, "product-discount--active")
        self.assertContains(response, "product-list-count-value")


class ReviewAdminPresentationTests(TestCase):
    def test_review_detail_uses_styled_read_only_fields_and_media_inline(self):
        admin_user = get_user_model().objects.create_user(
            username="review_detail_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        product = Product.objects.create(name="Review Detail Product", price=500000)
        customer = User.objects.create(
            name="Review Detail Customer",
            email="review-detail@example.com",
            password="unused",
            phone="0123456789",
        )
        review = Review.objects.create(
            product=product,
            user=customer,
            rating=5,
            comment="A detailed review.",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_review_change", args=[review.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "review_detail.css")
        self.assertContains(response, "field-rating")
        self.assertContains(response, "field-comment")
        self.assertContains(response, "A detailed review.")
        self.assertContains(response, "Ảnh/video đánh giá")

    def test_review_changelist_shows_header_and_star_badges(self):
        admin_user = get_user_model().objects.create_user(
            username="review_list_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        product = Product.objects.create(name="Reviewed Product", price=500000)
        customer = User.objects.create(
            name="Review Customer",
            email="review-customer@example.com",
            password="unused",
            phone="0123456789",
        )
        Review.objects.create(
            product=product,
            user=customer,
            rating=5,
            comment="Great product",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_review_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "PHẢN HỒI KHÁCH HÀNG")
        self.assertContains(response, "Quản lý đánh giá")
        self.assertContains(response, "review-rating-badge")
        self.assertContains(response, "★ 5")
        self.assertContains(response, "Great product")


class ProductImageAdminPresentationTests(TestCase):
    def test_product_image_changelist_shows_header_and_image_status(self):
        admin_user = get_user_model().objects.create_user(
            username="product_image_list_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        product = Product.objects.create(name="Image List Product", price=500000)
        ProductImage.objects.create(product=product, image="products/admin-list-image.jpg")
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_productimage_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "THƯ VIỆN SẢN PHẨM")
        self.assertContains(response, "Quản lý ảnh sản phẩm")
        self.assertContains(response, "Image List Product")
        self.assertContains(response, "product-image-status--available")
        self.assertContains(response, "Có ảnh")

    def test_product_image_change_form_styles_preview_and_keeps_edit_actions(self):
        admin_user = get_user_model().objects.create_user(
            username="product_image_detail_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        product = Product.objects.create(name="Image Detail Product", price=500000)
        product_image = ProductImage.objects.create(
            product=product,
            image="products/product-detail-image.jpg",
        )
        self.client.force_login(admin_user)

        response = self.client.get(
            reverse("admin:store_productimage_change", args=[product_image.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "productimage_detail.css")
        self.assertContains(response, 'id="id_product"')
        self.assertContains(response, 'id="id_image"')
        self.assertContains(response, 'id="view_id_product"')
        self.assertContains(response, "product-detail-image.jpg")
        self.assertContains(response, "Xem trước")
        self.assertContains(response, "Thông tin hệ thống")
        self.assertContains(response, "Lưu lại")
        self.assertContains(response, "Xóa")


class OrderAdminPresentationTests(TestCase):
    def test_order_changelist_shows_header_and_status_badges(self):
        admin_user = get_user_model().objects.create_user(
            username="order_list_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        customer = User.objects.create(
            name="Order Customer",
            email="order-customer@example.com",
            password="unused",
            phone="0123456789",
        )
        Order.objects.create(
            user=customer,
            customer_name=customer.name,
            customer_email=customer.email,
            customer_phone=customer.phone,
            customer_address="Test address",
            total_amount=500000,
            payment_method="COD",
            payment_status="unpaid",
            status="processing",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_order_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "QUẢN LÝ BÁN HÀNG")
        self.assertContains(response, "Theo dõi đơn hàng")
        self.assertContains(response, "order-payment-method--cod")
        self.assertContains(response, "order-payment-status--unpaid")
        self.assertContains(response, "order-status-badge--processing")
        self.assertContains(response, "order-customer@example.com")

    def test_order_change_form_uses_styled_sections_and_preserves_controls(self):
        admin_user = get_user_model().objects.create_user(
            username="order_detail_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        customer = User.objects.create(
            name="Order Detail Customer",
            email="order-detail@example.com",
            password="unused",
            phone="0123456789",
        )
        order = Order.objects.create(
            user=customer,
            customer_name=customer.name,
            customer_email=customer.email,
            customer_phone=customer.phone,
            customer_address="Order detail address",
            total_amount=750000,
            payment_method="COD",
            payment_status="unpaid",
            status="processing",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_order_change", args=[order.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "order_detail.css")
        self.assertContains(response, 'id="id_payment_method"')
        self.assertContains(response, 'id="id_payment_status"')
        self.assertContains(response, 'id="id_status"')
        self.assertContains(response, 'id="id_total_amount"')
        self.assertContains(response, 'id="id_cancel_reason"')
        self.assertContains(response, "Sản phẩm đơn hàng")
        self.assertNotContains(response, "Chờ xác nhận thanh toán")
        self.assertContains(response, "Lưu lại")


class UserAddressAdminPresentationTests(TestCase):
    def test_user_address_change_form_uses_styled_fields_and_preserves_actions(self):
        admin_user = get_user_model().objects.create_user(
            username="user_address_detail_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        customer = User.objects.create(
            name="Address Detail Customer",
            email="address-detail@example.com",
            phone="0123456789",
            address="Home Street",
            password="test-password",
        )
        user_address = UserAddress.objects.create(
            user=customer,
            label="Nhà riêng",
            address="123 Test Street",
            is_default=True,
        )
        self.client.force_login(admin_user)

        response = self.client.get(
            reverse("admin:store_useraddress_change", args=[user_address.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "useraddress_detail.css")
        self.assertContains(response, 'id="id_user"')
        self.assertContains(response, 'id="id_label"')
        self.assertContains(response, 'id="id_address"')
        self.assertContains(response, 'id="id_is_default"')
        self.assertContains(response, 'id="change_id_user"')
        self.assertContains(response, "123 Test Street")
        self.assertContains(response, "Lưu và tiếp tục chỉnh sửa")
        self.assertContains(response, "Xóa")


class ContactMessageAdminPresentationTests(TestCase):
    def test_contact_detail_uses_the_styled_view_and_keeps_status_controls(self):
        admin_user = get_user_model().objects.create_user(
            username="contact_detail_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        contact = ContactMessage.objects.create(
            name="Detail Customer",
            email="detail@example.com",
            phone="0123456789",
            address="Test address",
            message="Please call me about my order.",
        )
        self.client.force_login(admin_user)

        response = self.client.get(
            reverse("admin:store_contactmessage_change", args=[contact.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "contactmessage_detail.css")
        self.assertContains(response, "Please call me about my order.")
        self.assertContains(response, 'name="is_read"')
        self.assertContains(response, 'name="is_responded"')
        self.assertContains(response, 'name="_save"')

    def test_contact_changelist_shows_inbox_header_and_status_badges(self):
        admin_user = get_user_model().objects.create_user(
            username="contact_inbox_admin",
            password="admin-password",
            is_staff=True,
            is_superuser=True,
        )
        ContactMessage.objects.create(
            name="Inbox Customer",
            email="inbox@example.com",
            phone="0123456789",
            message="Please contact me",
            is_read=True,
            is_responded=False,
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:store_contactmessage_changelist"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "CHĂM SÓC KHÁCH HÀNG")
        self.assertContains(response, "Hộp thư liên hệ")
        self.assertContains(response, "1")
        self.assertContains(response, "contact-status--read")
        self.assertContains(response, "Đã xem, Chưa phản hồi")


class AdminExportReportTests(TestCase):
    def test_export_page_contains_configurable_report_form(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_export_form",
            password="adminpass123",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff_user)

        response = self.client.get(reverse("admin:export_report_page"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="from_date"')
        self.assertContains(response, 'name="to_date"')
        self.assertContains(response, "Chọn cùng khoảng ngày")
        self.assertNotContains(response, 'name="stats_date"')
        self.assertNotContains(response, "<iframe")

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

    def test_export_includes_payment_receipt_path_and_link(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_payment_export",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff_user)
        customer = User.objects.create(
            name="Payment Export Customer",
            email="payment-export@example.com",
            password="test-password",
            phone="0123456789",
        )
        order = Order.objects.create(
            user=customer,
            customer_name=customer.name,
            customer_email=customer.email,
            customer_phone=customer.phone,
            customer_address="Test address",
            total_amount=250000,
            payment_method="vietqr",
        )
        payment = PaymentTransaction.objects.create(
            order=order,
            request_id="payment-export-request",
            order_reference="PAYMENT-EXPORT-ORDER",
            amount=order.total_amount,
            status="reported",
            proof_image="payment_proofs/receipt.png",
        )

        response = self.client.get(reverse("admin:export_report"))
        workbook = load_workbook(BytesIO(response.content))
        payment_sheet = workbook["Giao dịch"]

        self.assertEqual(payment_sheet["A5"].value, payment.id)
        self.assertEqual(payment_sheet["I5"].value, 250000)
        self.assertEqual(payment_sheet["M5"].value, "payment_proofs/receipt.png")
        self.assertEqual(
            payment_sheet["M5"].hyperlink.target,
            "http://testserver/media/payment_proofs/receipt.png",
        )
        self.assertNotIn("Mã giao dịch khách cung cấp", [cell.value for cell in payment_sheet[4]])
        self.assertNotIn("Thời gian giao dịch ngân hàng", [cell.value for cell in payment_sheet[4]])

    def test_export_includes_dashboard_metrics_daily_sales_and_product_rankings(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_export_details",
            password="adminpass123",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff_user)
        report_date = timezone.localdate()
        outside_date = timezone.make_aware(
            datetime.combine(report_date - timedelta(days=3), time.min)
        )

        customer = User.objects.create(
            name="Report Customer",
            email="report-customer@example.com",
            password="password",
            phone="0123456789",
        )
        outside_user = User.objects.create(
            name="Outside Report User",
            email="outside-report-user@example.com",
            password="password",
            phone="0123456788",
        )
        User.objects.filter(pk=outside_user.pk).update(created_at=outside_date)
        product = Product.objects.create(
            name="Report Smartphone",
            category="smartphone",
            price=300000,
        )
        outside_product = Product.objects.create(
            name="Outside date product",
            category="smartphone",
            price=100000,
        )
        Product.objects.filter(pk=outside_product.pk).update(created_at=outside_date)
        order = Order.objects.create(
            user=customer,
            customer_name=customer.name,
            customer_email=customer.email,
            customer_phone=customer.phone,
            customer_address="Test address",
            total_amount=600000,
            status="completed",
        )
        order_item = OrderItem.objects.create(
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
        outside_order = Order.objects.create(
            user=customer,
            customer_name=customer.name,
            customer_email=customer.email,
            customer_phone=customer.phone,
            customer_address="Outside report period",
            total_amount=1000000,
            status="cancelled",
        )
        Order.objects.filter(pk=outside_order.pk).update(
            created_at=outside_date,
            status="completed",
        )
        OrderItem.objects.create(
            order=outside_order,
            product=outside_product,
            product_name=outside_product.name,
            price=100000,
            quantity=10,
            subtotal=1000000,
        )
        Review.objects.create(product=product, rating=5, comment="Excellent")
        UserAddress.objects.create(
            user=customer,
            label="Report delivery address",
            address="123 Export Street",
            is_default=True,
        )
        outside_address = UserAddress.objects.create(
            user=customer,
            label="Outside Report Address",
            address="456 Outside Street",
        )
        UserAddress.objects.filter(pk=outside_address.pk).update(
            created_at=outside_date
        )
        outside_review = Review.objects.create(
            product=product,
            rating=4,
            comment="Outside report period review",
        )
        Review.objects.filter(pk=outside_review.pk).update(created_at=outside_date)
        outside_coupon = Coupon.objects.create(
            code="OUTSIDE-REPORT",
            discount_value=15,
        )
        Coupon.objects.filter(pk=outside_coupon.pk).update(created_at=outside_date)
        outside_customer_coupon = CustomerCoupon.objects.create(
            user=customer,
            coupon=outside_coupon,
        )
        CustomerCoupon.objects.filter(pk=outside_customer_coupon.pk).update(
            created_at=outside_date
        )
        payment = PaymentTransaction.objects.create(
            order=order,
            request_id="report-export-request",
            order_reference="REPORT-EXPORT-ORDER",
            transaction_id="BANK-RECEIPT-123",
            amount=order.total_amount,
            status="reported",
            proof_image="payment_proofs/receipt.png",
        )
        outside_payment = PaymentTransaction.objects.create(
            order=outside_order,
            request_id="outside-report-request",
            order_reference="OUTSIDE-REPORT-ORDER",
            amount=outside_order.total_amount,
            status="successful",
        )
        PaymentTransaction.objects.filter(pk=outside_payment.pk).update(
            created_at=outside_date
        )
        Brand.objects.create(name="Report Brand", categories="smartphone")
        ContactMessage.objects.create(
            name="Report Contact",
            email="contact@example.com",
            phone="0987654321",
            message="Please contact me",
        )
        outside_contact = ContactMessage.objects.create(
            name="Outside date contact",
            email="outside-contact@example.com",
            phone="0987654322",
            message="This should not be in the selected report period",
        )
        ContactMessage.objects.filter(pk=outside_contact.pk).update(created_at=outside_date)
        ProductImage.objects.create(product=product, image="products/report-image.jpg")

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
            workbook.sheetnames[:4],
            ["Tổng quan", "Doanh thu", "Danh mục", "Giao dịch"],
        )
        for sheet_name in [
            "Mã giảm giá",
            "Ưu đãi khách hàng",
            "Giao dịch điểm",
            "Lịch sử tồn kho",
            "Địa chỉ khách",
            "Người dùng",
            "Hãng",
            "Sản phẩm",
            "Liên hệ",
            "Đánh giá",
            "Đơn hàng",
            "Chi tiết đơn",
        ]:
            self.assertIn(sheet_name, workbook.sheetnames)
        self.assertNotIn("Ảnh sản phẩm", workbook.sheetnames)
        self.assertNotIn("Ảnh-video đánh giá", workbook.sheetnames)
        self.assertNotIn("Admin - Sản phẩm", workbook.sheetnames)
        self.assertEqual(workbook.sheetnames.count("Sản phẩm"), 1)
        self.assertFalse(any(name.startswith("Admin - ") for name in workbook.sheetnames))

        full_address_sheet = workbook["Địa chỉ khách"]
        self.assertEqual(full_address_sheet.auto_filter.ref, "A4:F6")
        address_values = [
            cell.value
            for row in full_address_sheet.iter_rows(min_row=5)
            for cell in row
        ]
        self.assertIn("123 Export Street", address_values)
        self.assertIn("456 Outside Street", address_values)
        self.assertEqual(workbook["Chi tiết đơn"]["A5"].value, order_item.id)

        full_user_sheet = workbook["Người dùng"]
        self.assertNotIn("Mật khẩu", [cell.value for cell in full_user_sheet[4]])
        self.assertEqual(full_user_sheet.freeze_panes, "A5")
        self.assertTrue(full_user_sheet.auto_filter.ref.startswith("A4:"))
        self.assertEqual(full_user_sheet.max_row - 4, User.objects.count())
        self.assertIn(
            outside_user.email,
            [
                cell.value
                for row in full_user_sheet.iter_rows(min_row=5)
                for cell in row
            ],
        )
        self.assertEqual(
            {
                sheet.sheet_properties.tabColor.rgb[-6:]
                for sheet in workbook.worksheets
            },
            {"0F766E"},
        )
        workbook_values = [
            cell.value
            for worksheet in workbook.worksheets
            for row in worksheet.iter_rows()
            for cell in row
        ]
        self.assertNotIn(staff_user.password, workbook_values)
        for sheet in workbook.worksheets:
            self.assertNotIn("Các trường mật khẩu", sheet["A2"].value or "")

        summary = workbook["Tổng quan"]
        self.assertEqual(summary["B9"].value, 600000)
        self.assertEqual(summary["B10"].value, 1)
        self.assertEqual(summary["B11"].value, 2)
        self.assertEqual(summary["B12"].value, User.objects.count())
        self.assertEqual(summary["B27"].value, 1)
        self.assertEqual(summary["B28"].value, 1)
        self.assertEqual(summary["B29"].value, 2)
        summary_counts = {
            summary.cell(row=row_index, column=1).value: summary.cell(row=row_index, column=2).value
            for row_index in range(33, summary.max_row + 1)
            if summary.cell(row=row_index, column=1).value
        }
        self.assertEqual(summary_counts["Form liên hệ"], 2)
        self.assertEqual(summary_counts["Sản phẩm"], Product.objects.count())
        self.assertEqual(summary_counts["Người dùng"], User.objects.count())
        self.assertEqual(summary_counts["Đánh giá"], 2)
        self.assertEqual(summary_counts["Mã giảm giá"], 1)
        self.assertEqual(summary_counts["Ưu đãi của khách hàng"], 1)
        self.assertEqual(summary_counts["Địa chỉ giao hàng của khách"], 2)
        self.assertNotIn("Ảnh sản phẩm", summary_counts)
        self.assertNotIn("Ảnh/video đánh giá", summary_counts)

        revenue_sheet = workbook["Doanh thu"]
        self.assertEqual(revenue_sheet["A6"].value, report_date.strftime("%d/%m/%Y"))
        self.assertEqual(revenue_sheet["B6"].value, 600000)
        self.assertEqual(revenue_sheet["C6"].value, 1)
        self.assertEqual(len(revenue_sheet._charts), 1)

        category_sheet = workbook["Danh mục"]
        self.assertEqual(category_sheet["A5"].value, "Điện thoại")
        self.assertEqual(category_sheet["B5"].value, 2)

        product_sheet = workbook["Sản phẩm"]
        product_headers = {
            cell.value: cell.column
            for cell in product_sheet[4]
        }
        self.assertIn("Số lượng tồn", product_headers)
        self.assertEqual(product_sheet["B5"].value, product.name)
        self.assertEqual(product_sheet.cell(row=5, column=product_headers["Số đã bán trong kỳ"]).value, 2)
        self.assertEqual(product_sheet["B6"].value, outside_product.name)
        self.assertEqual(product_sheet.cell(row=6, column=product_headers["Số đã bán trong kỳ"]).value, 0)
        self.assertEqual(product_sheet.max_row, Product.objects.count() + 4)

        order_sheet = workbook["Đơn hàng"]
        self.assertEqual(order_sheet.max_row, 6)
        self.assertEqual(order_sheet["A5"].value, order.id)
        self.assertNotIn(outside_order.id, [cell.value for row in order_sheet.iter_rows() for cell in row])

        payment_sheet = workbook["Giao dịch"]
        self.assertEqual(payment_sheet.max_row, 5)
        self.assertEqual(payment_sheet["A5"].value, payment.id)
        self.assertEqual(payment_sheet["C5"].value, "report-export-request")
        self.assertEqual(payment_sheet["E5"].value, "BANK-RECEIPT-123")
        self.assertEqual(payment_sheet["F5"].value, "Khách báo đã chuyển - chờ đối soát")
        self.assertEqual(payment_sheet["M5"].value, "payment_proofs/receipt.png")
        self.assertEqual(
            payment_sheet["M5"].hyperlink.target,
            "http://testserver/media/payment_proofs/receipt.png",
        )

        order_item_sheet = workbook["Chi tiết đơn"]
        self.assertEqual(order_item_sheet.max_row, 6)
        self.assertEqual(order_item_sheet["F5"].value, 2)
        self.assertEqual(order_item_sheet["F5"].number_format, "#,##0")
        self.assertEqual(order_item_sheet["F6"].value, 3)

        contact_values = [
            cell.value
            for row in workbook["Liên hệ"].iter_rows(min_row=5)
            for cell in row
        ]
        self.assertEqual(workbook["Liên hệ"].max_row, 6)
        self.assertIn("Report Contact", contact_values)
        self.assertIn("Outside date contact", contact_values)
        self.assertIn(
            "Outside report period review",
            [
                cell.value
                for row in workbook["Đánh giá"].iter_rows(min_row=5)
                for cell in row
            ],
        )
        self.assertIn(
            outside_coupon.code,
            [
                cell.value
                for row in workbook["Mã giảm giá"].iter_rows()
                for cell in row
            ],
        )
        self.assertTrue(
            any(
                outside_coupon.code in str(cell.value)
                for row in workbook["Ưu đãi khách hàng"].iter_rows()
                for cell in row
            )
        )
        self.assertIn(
            "Kỳ báo cáo:",
            workbook["Đánh giá"]["A2"].value,
        )
        self.assertEqual(workbook["Hãng"]["B5"].value, "Report Brand")
        self.assertIn("Report Customer", [cell.value for row in full_user_sheet.iter_rows() for cell in row])
        self.assertIn("Excellent", [cell.value for row in workbook["Đánh giá"].iter_rows() for cell in row])
        self.assertNotIn("Ảnh sản phẩm", workbook.sheetnames)
        self.assertNotIn("Ảnh-video đánh giá", workbook.sheetnames)


class AdminDashboardProductStatsTests(TestCase):
    def setUp(self):
        super().setUp()
        self.ai_recommendations_patcher = patch(
            "store.admin.get_product_performance_recommendations",
            return_value={
                "status": "off",
                "status_label": "AI đang tắt",
                "message": "Đang hiển thị gợi ý dự phòng theo dữ liệu.",
                "source": "local",
                "analysis": "Điểm trung bình chung là 5.00/5.",
                "items": ["Tiếp tục duy trì tiêu chuẩn chất lượng."],
            },
        )
        self.ai_recommendations_mock = self.ai_recommendations_patcher.start()
        self.addCleanup(self.ai_recommendations_patcher.stop)

    def test_dashboard_export_link_keeps_applied_date_range(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_dashboard_export_range",
            password="admin-export-range-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff_user)
        from_date = timezone.localdate() - timedelta(days=4)
        to_date = timezone.localdate() - timedelta(days=1)

        response = self.client.get(
            reverse("admin:index"),
            {
                "from_date": from_date.isoformat(),
                "to_date": to_date.isoformat(),
                "stats_scope": "custom",
                "time_unit": "day",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            (
                f'{reverse("admin:export_report")}?from_date={from_date.isoformat()}'
                f'&to_date={to_date.isoformat()}'
            ),
        )

    def test_dashboard_refresh_button_posts_to_protected_ai_refresh_endpoint(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_dashboard_refresh",
            password="admin-refresh-test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="admin-refresh-test-password")

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "product-ai-refresh-button")
        self.assertContains(response, reverse("admin:refresh_product_ai"))
        self.assertContains(response, reverse("admin:admin_ai_chat"))
        self.assertContains(response, reverse("admin:admin_ai_chat_today"))
        self.assertContains(response, reverse("admin:admin_ai_chat_history"))
        self.assertContains(response, "Lịch sử trao đổi AI")
        self.assertContains(response, 'class="product-ai-chat-widget"')
        self.assertContains(response, 'class="product-ai-chat-toggle"')
        self.assertContains(response, 'id="product-ai-chat-panel"')
        self.assertContains(response, 'aria-expanded="false"')
        self.assertContains(response, "product-insights-grid")
        self.assertNotContains(response, "product-rating-total")
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertEqual(response.context["selected_mode"], "completed_revenue")
        self.assertContains(response, 'data-selected-mode="completed_revenue"')
        self.assertNotContains(response, "revenue-date-picker")
        self.assertNotContains(response, "Chọn ngày để xem doanh thu:")
        self.assertEqual(
            self.client.get(reverse("admin:refresh_product_ai")).status_code,
            405,
        )

        refresh_response = self.client.post(
            reverse("admin:refresh_product_ai"),
            {
                "return_query": "mode=products&time_unit=week&next=https%3A%2F%2Fevil.example",
            },
        )

        self.assertRedirects(
            refresh_response,
            f"{reverse('admin:index')}?mode=products&time_unit=week",
            fetch_redirect_response=False,
        )
        self.ai_recommendations_mock.assert_called_with({}, force_refresh=True)

    def test_legacy_revenue_mode_defaults_to_completed_revenue_chart(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_legacy_revenue_mode",
            password="admin-revenue-test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="admin-revenue-test-password")

        response = self.client.get(reverse("admin:index"), {"mode": "revenue"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_mode"], "completed_revenue")
        self.assertContains(response, 'data-selected-mode="completed_revenue"')
        self.assertNotContains(response, "revenue-date-picker")

    def test_dashboard_ai_refresh_returns_json_for_partial_update(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_dashboard_ai_partial",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="test-password")

        response = self.client.post(
            reverse("admin:refresh_product_ai"),
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertEqual(response.json()["analysis"], "Điểm trung bình chung là 5.00/5.")
        self.assertEqual(response.json()["items"], ["Tiếp tục duy trì tiêu chuẩn chất lượng."])
        self.assertEqual(response.json()["sources"], [])

    def test_dashboard_ai_refresh_streams_progress_events_and_final_result(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_dashboard_ai_stream",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="test-password")

        def fake_refresh(rating_counts, force_refresh, progress_callback):
            progress_callback(40, "Gemini đang phân tích", "Đang xử lý số liệu.")
            return {
                "status": "active",
                "status_label": "AI đã cập nhật",
                "message": "Hoàn tất.",
                "analysis": "Phân tích mới.",
                "items": ["Đề xuất."],
                "sources": [],
            }

        with patch("store.admin.get_product_performance_recommendations", side_effect=fake_refresh):
            response = self.client.post(
                reverse("admin:refresh_product_ai"),
                HTTP_ACCEPT="text/event-stream",
            )
            stream_content = b"".join(response.streaming_content).decode("utf-8")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/event-stream"))
        self.assertIn('"percent": 40', stream_content)
        self.assertIn('"type": "result"', stream_content)
        self.assertIn("Phân tích mới.", stream_content)

    def test_background_refresh_does_not_block_admin_chat(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_dashboard_ai_independent",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="test-password")
        refresh_started = threading.Event()
        finish_refresh = threading.Event()
        refresh_finished = threading.Event()

        def slow_refresh(rating_counts, force_refresh, progress_callback):
            refresh_started.set()
            finish_refresh.wait(timeout=5)
            refresh_finished.set()
            return {
                "status": "active",
                "status_label": "AI đã cập nhật",
                "message": "Hoàn tất.",
                "analysis": "Phân tích mới.",
                "items": ["Đề xuất."],
                "sources": [],
            }

        with patch("store.admin.get_product_performance_recommendations", side_effect=slow_refresh):
            try:
                refresh_response = self.client.post(
                    reverse("admin:refresh_product_ai"),
                    {},
                    HTTP_X_AI_REFRESH_MODE="background",
                )
                self.assertEqual(refresh_response.status_code, 202)
                self.assertTrue(refresh_started.wait(timeout=2))

                with patch(
                    "store.admin.generate_admin_ai_reply",
                    return_value={"status": "active", "reply": "Câu trả lời chat."},
                ):
                    chat_response = self.client.post(
                        reverse("admin:admin_ai_chat"),
                        data=json.dumps({"message": "Làm sao để tăng thu nhập?"}),
                        content_type="application/json",
                    )

                self.assertEqual(chat_response.status_code, 200)
                self.assertEqual(chat_response.json()["reply"], "Câu trả lời chat.")
                status_response = self.client.get(
                    reverse("admin:refresh_product_ai_status"),
                    {"job_id": refresh_response.json()["job_id"]},
                )
                self.assertEqual(status_response.status_code, 200)
                self.assertEqual(status_response.json()["state"], "running")
            finally:
                finish_refresh.set()
                self.assertTrue(refresh_finished.wait(timeout=2))

    def test_admin_ai_chat_posts_limited_history_and_aggregated_store_stats(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_ai_chat",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="test-password")
        previous_day = timezone.localdate() - timedelta(days=1)
        previous_conversation = AdminAIChatConversation.objects.create(
            user=staff_user,
            conversation_date=previous_day,
        )
        AdminAIChatTurn.objects.create(
            conversation=previous_conversation,
            question="Điểm đánh giá trước đây?",
            answer="Điểm trung bình là 4.0/5.",
        )
        rated_product = Product.objects.create(name="Rated Product", price=100000)
        Review.objects.create(product=rated_product, rating=5, comment="Great")
        Review.objects.create(product=rated_product, rating=3, comment="Okay")

        with patch(
            "store.admin.generate_admin_ai_reply",
            return_value={"status": "active", "reply": "Ưu tiên kiểm tra phản hồi 3 sao."},
        ) as chat_mock:
            response = self.client.post(
                reverse("admin:admin_ai_chat"),
                data=json.dumps({
                    "message": "Nên làm gì tiếp?",
                    "history": [{"role": "user", "text": "client-only context"}],
                }),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "reply": "Ưu tiên kiểm tra phản hồi 3 sao.",
            "date": timezone.localdate().isoformat(),
        })
        context = chat_mock.call_args.args[1]
        self.assertEqual(context["total_reviews"], 2)
        self.assertEqual(context["average_rating"], 4.0)
        self.assertEqual(context["rating_distribution"], {"3": 1, "5": 1})
        self.assertEqual(context["top_rated_products"][0]["name"], "Rated Product")
        self.assertEqual(context["total_products"], 1)
        self.assertEqual(context["products_by_category"], {"Điện thoại": 1})
        self.assertEqual(context["orders_by_status"], {})
        self.assertIsNone(context["completed_revenue"])
        self.assertEqual(
            chat_mock.call_args.args[2],
            [
                {"role": "user", "text": "Điểm đánh giá trước đây?"},
                {"role": "assistant", "text": "Điểm trung bình là 4.0/5."},
            ],
        )
        self.assertEqual(
            AdminAIChatConversation.objects.filter(
                user=staff_user,
                conversation_date=timezone.localdate(),
            ).count(),
            1,
        )
        saved_turn = AdminAIChatTurn.objects.get(
            conversation__user=staff_user,
            conversation__conversation_date=timezone.localdate(),
        )
        self.assertEqual(saved_turn.question, "Nên làm gì tiếp?")
        self.assertEqual(saved_turn.answer, "Ưu tiên kiểm tra phản hồi 3 sao.")

    def test_admin_ai_chat_answers_greeting_without_running_gemini_or_store_queries(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_ai_chat_greeting",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="test-password")

        with patch("store.admin.generate_admin_ai_reply") as chat_mock:
            response = self.client.post(
                reverse("admin:admin_ai_chat"),
                data=json.dumps({"message": "hello"}),
                content_type="application/json",
            )
            second_response = self.client.post(
                reverse("admin:admin_ai_chat"),
                data=json.dumps({"message": "Cảm ơn bạn"}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Xin chào", response.json()["reply"])
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(
            AdminAIChatConversation.objects.filter(
                user=staff_user,
                conversation_date=timezone.localdate(),
            ).count(),
            1,
        )
        self.assertEqual(
            AdminAIChatTurn.objects.filter(
                conversation__user=staff_user,
                conversation__conversation_date=timezone.localdate(),
            ).count(),
            2,
        )
        chat_mock.assert_not_called()

    def test_admin_ai_chat_history_api_returns_only_current_users_current_day(self):
        first_admin = get_user_model().objects.create_user(
            username="admin_ai_today_first",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        other_admin = get_user_model().objects.create_user(
            username="admin_ai_today_other",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        for user, date, question in (
            (first_admin, today, "Câu hỏi hôm nay"),
            (first_admin, yesterday, "Câu hỏi hôm qua"),
            (other_admin, today, "Câu hỏi của quản trị viên khác"),
        ):
            conversation = AdminAIChatConversation.objects.create(
                user=user,
                conversation_date=date,
            )
            AdminAIChatTurn.objects.create(
                conversation=conversation,
                question=question,
                answer=f"Trả lời: {question}",
            )

        self.client.login(username=first_admin.username, password="test-password")
        response = self.client.get(reverse("admin:admin_ai_chat_today"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "date": today.isoformat(),
            "turns": [{
                "question": "Câu hỏi hôm nay",
                "answer": "Trả lời: Câu hỏi hôm nay",
            }],
        })

    def test_admin_ai_chat_history_page_filters_by_selected_date(self):
        admin_user = get_user_model().objects.create_user(
            username="admin_ai_chat_history",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        today = timezone.localdate()
        selected_date = today - timedelta(days=2)
        for date, question in (
            (today, "Câu hỏi hôm nay"),
            (selected_date, "Câu hỏi ngày được chọn"),
        ):
            conversation = AdminAIChatConversation.objects.create(
                user=admin_user,
                conversation_date=date,
            )
            AdminAIChatTurn.objects.create(
                conversation=conversation,
                question=question,
                answer=f"Trả lời: {question}",
            )

        self.client.login(username=admin_user.username, password="test-password")
        response = self.client.get(
            reverse("admin:admin_ai_chat_history"),
            {"date": selected_date.strftime("%d/%m/%Y")},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Câu hỏi ngày được chọn")
        self.assertContains(response, f"Trả lời: Câu hỏi ngày được chọn")
        self.assertNotContains(response, "Câu hỏi hôm nay")
        self.assertContains(response, selected_date.strftime("%d/%m/%Y"))
        self.assertContains(response, f'value="{selected_date.strftime("%d/%m/%Y")}"')
        self.assertContains(response, 'placeholder="dd/mm/yyyy"')
        self.assertContains(response, 'aria-label="Mở lịch chọn ngày"')
        self.assertContains(response, 'class="admin-ai-history__native-date"')

        default_response = self.client.get(reverse("admin:admin_ai_chat_history"))
        self.assertContains(default_response, f'value="{today.strftime("%d/%m/%Y")}"')

    def test_admin_ai_chat_answers_current_weather_limit_immediately(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_ai_chat_weather",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="test-password")

        with patch("store.admin.generate_admin_ai_reply") as chat_mock:
            response = self.client.post(
                reverse("admin:admin_ai_chat"),
                data=json.dumps({"message": "Thời tiết hôm nay thế nào?"}),
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("chưa có dữ liệu thời tiết trực tiếp", response.json()["reply"])
        chat_mock.assert_not_called()

    def test_admin_ai_chat_rejects_bad_requests_and_requires_post(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_ai_chat_validation",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="test-password")
        url = reverse("admin:admin_ai_chat")

        self.assertEqual(self.client.get(url).status_code, 405)
        empty_message = self.client.post(
            url,
            data=json.dumps({"message": "  "}),
            content_type="application/json",
        )
        long_message = self.client.post(
            url,
            data=json.dumps({"message": "x" * 1201}),
            content_type="application/json",
        )
        malformed_history = self.client.post(
            url,
            data=json.dumps({"message": "Xin chào", "history": [{"role": "system", "text": "x"}]}),
            content_type="application/json",
        )
        oversized_request = self.client.post(
            url,
            data=json.dumps({"message": "Xin chào", "history": [{"role": "user", "text": "x" * 17000}]}),
            content_type="application/json",
        )

        self.assertEqual(empty_message.status_code, 400)
        self.assertEqual(long_message.status_code, 400)
        self.assertEqual(malformed_history.status_code, 400)
        self.assertEqual(oversized_request.status_code, 413)

    def test_admin_ai_chat_rejects_requests_without_csrf_token(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_ai_chat_csrf",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.login(username=staff_user.username, password="test-password")

        response = csrf_client.post(
            reverse("admin:admin_ai_chat"),
            data=json.dumps({"message": "Xin chào"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)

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
        self.assertEqual(response.context["product_performance_ai"]["status"], "off")
        self.assertContains(response, "Đề xuất cải thiện &amp; duy trì")
        self.assertContains(response, "AI đang tắt")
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
        end_date = timezone.localdate()
        start_date = end_date - timedelta(days=2)
        second_date = start_date + timedelta(days=1)
        smartphone = Product.objects.create(
            name="Period Smartphone",
            category="smartphone",
            price=100000,
        )
        laptop = Product.objects.create(
            name="Period Laptop",
            category="laptop",
            price=100000,
        )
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
                created_at=timezone.make_aware(datetime.combine(order_date, time(hour=12)))
            )
            product = smartphone if index == 1 else laptop
            OrderItem.objects.create(
                order=order,
                product=product,
                product_name=product.name,
                price=100000,
                quantity=index + 1,
                subtotal=(index + 1) * 100000,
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
        chart_data = json.loads(daily_response.context["chart_data_json"])
        self.assertEqual(len(chart_data["period_stats"]), 3)
        daily_breakdown = chart_data["completed_revenue"]["daily_breakdown"]
        self.assertEqual(len(daily_breakdown), 3)
        self.assertEqual(
            [point["revenue"] for point in daily_breakdown.values()],
            [100000, 200000, 0],
        )
        self.assertEqual(daily_breakdown[start_date.isoformat()]["orders"], 1)
        self.assertEqual(
            daily_breakdown[start_date.isoformat()]["categories"],
            [{"label": "Điện thoại", "quantity": 2}],
        )
        self.assertEqual(
            daily_breakdown[second_date.isoformat()]["categories"],
            [{"label": "Laptop", "quantity": 3}],
        )
        self.assertEqual(daily_breakdown[end_date.isoformat()]["categories"], [])
        self.assertEqual(chart_data["period_stats"][0]["date"], start_date.isoformat())
        self.assertEqual(
            daily_response.context["kpi_data"]["today_revenue"],
            300000,
        )
        self.assertEqual(daily_response.context["kpi_data"]["today_orders"], 2)
        self.assertEqual(daily_response.context["kpi_data"]["today_products_sold"], 5)
        self.assertEqual(daily_response.context["kpi_data"]["range_new_products"], 2)
        self.assertEqual(daily_response.context["selected_stats_scope"], "custom")
        self.assertEqual(daily_response.context["from_date_str"], start_date.isoformat())
        self.assertEqual(daily_response.context["to_date_str"], end_date.isoformat())
        self.assertEqual(chart_data["period_stats"][0]["products_sold"], 2)
        self.assertEqual(chart_data["period_stats"][1]["products_sold"], 3)
        self.assertEqual(chart_data["period_stats"][2]["products_sold"], 0)
        product_chart = chart_data["products"]
        self.assertEqual(product_chart["center"]["value"], "2")
        self.assertEqual(
            {category["label"]: category["value"] for category in product_chart["categories"]},
            {
                "Điện thoại": 1,
                "Laptop": 1,
                "Tablet": 0,
                "Phụ kiện": 0,
                "Khác": 0,
            },
        )
        self.assertEqual(
            {segment["label"]: segment["count"] for segment in product_chart["segments"]},
            {
                "Điện thoại": 1,
                "Laptop": 1,
                "Tablet": 0,
                "Phụ kiện": 0,
                "Khác": 0,
            },
        )
        sales_chart = chart_data["phones"]
        self.assertEqual(
            {category["label"]: category["value"] for category in sales_chart["categories"]},
            {"Điện thoại": 2, "Laptop": 3, "Tablet": 0, "Phụ kiện di động": 0, "Khác": 0},
        )
        self.assertEqual(
            sum(segment["value"] for segment in chart_data["users"]["segments"]),
            daily_response.context["total_users"],
        )
        self.assertEqual(len(weekly_response.context["period_stats"]), 1)
        self.assertEqual(weekly_response.context["period_stats"][0]["orders"], 2)
        self.assertEqual(weekly_response.context["period_stats"][0]["revenue"], 300000)
        self.assertEqual(weekly_response.context["kpi_data"]["today_products_sold"], 5)
        self.assertEqual(weekly_response.context["kpi_data"]["range_new_products"], 2)
        self.assertEqual(len(monthly_response.context["period_stats"]), 1)
        self.assertEqual(monthly_response.context["kpi_data"]["today_products_sold"], 5)
        self.assertEqual(monthly_response.context["kpi_data"]["range_new_products"], 2)
        self.assertEqual(
            monthly_response.context["period_stats"][0]["label"],
            start_date.strftime("Tháng %m/%Y"),
        )

    def test_dashboard_quick_periods_use_rolling_day_week_and_month_ranges(self):
        staff_user = get_user_model().objects.create_user(
            username="admin_quick_periods",
            password="test-password",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username=staff_user.username, password="test-password")
        today = timezone.localdate()
        previous_month_end = today.replace(day=1) - timedelta(days=1)
        month_start = previous_month_end.replace(day=min(today.day, previous_month_end.day))

        for time_unit, expected_start in (
            ("day", today),
            ("week", today - timedelta(days=7)),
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
                self.assertTrue(response.context["period_stats"])
                chart_data = json.loads(response.context["chart_data_json"])
                expected_days = (today - expected_start).days + 1
                self.assertEqual(
                    len(chart_data["completed_revenue"]["daily_breakdown"]),
                    expected_days,
                )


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
    def setUp(self):
        self.chat_user = User.objects.create(
            name="Khách test",
            email="chatbot-test@example.com",
            password="test-password",
            phone="0900000000",
        )
        session = self.client.session
        session["user_id"] = self.chat_user.pk
        session["user_name"] = self.chat_user.name
        session.save()

    def test_logged_in_customer_sees_chatbot_widget_on_homepage(self):
        response = self.client.get(reverse("index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="customer-ai-chat-widget"')
        self.assertContains(response, 'class="customer-ai-chat-toggle"')
        self.assertContains(response, 'id="customer-ai-chat-panel"')
        self.assertContains(response, 'customer_ai_chat.js')
        self.assertContains(response, 'customer_ai_chat.css')

    def test_anonymous_customer_sees_login_prompt_in_chatbot_widget(self):
        session = self.client.session
        session.clear()
        session.save()

        response = self.client.get(reverse("index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="customer-ai-chat-widget"')
        self.assertContains(response, 'data-authenticated="false"')
        self.assertContains(response, 'đăng nhập')

    def test_chatbot_requires_logged_in_customer(self):
        session = self.client.session
        session.clear()
        session.save()

        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Xin chào"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 401)
        self.assertIn("đăng nhập", response.json()["reply"])

    def test_chatbot_accepts_valid_csrf_header_for_logged_in_customer(self):
        csrf_client = Client(enforce_csrf_checks=True)
        session = csrf_client.session
        session["user_id"] = self.chat_user.pk
        session["user_name"] = self.chat_user.name
        session.save()

        csrf_client.get(reverse("index"))
        csrf_token = csrf_client.cookies["csrftoken"].value
        response = csrf_client.post(
            reverse("chatbot_response"),
            json.dumps({"message": "Xin chào"}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")

    def test_chatbot_persists_daily_turn_for_customer(self):
        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Xin chào"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)

        conversation = CustomerAIChatConversation.objects.get(
            user=self.chat_user,
            conversation_date=timezone.localdate(),
        )
        turn = CustomerAIChatTurn.objects.get(conversation=conversation)
        self.assertEqual(turn.question, "Xin chào")
        self.assertIn("Xin chào", turn.answer)

    def test_chatbot_compares_mentioned_products_instead_of_one_product(self):
        first = Product.objects.create(
            name="ASUS Vivobook Go 15 E1504FA",
            brand="ASUS",
            category="laptop",
            price=7520000,
            stock_quantity=5,
        )
        second = Product.objects.create(
            name="MacBook Pro M3",
            brand="Apple",
            category="laptop",
            price=39000000,
            stock_quantity=2,
        )

        with patch(
            "store.views.generate_chatbot_reply",
            return_value={
                "reply": "Hai dòng có phân khúc khác nhau. ASUS phù hợp ngân sách; MacBook Pro M3 phù hợp hiệu năng và hệ sinh thái Apple.",
                "product_cards": [],
            },
        ) as ai_reply:
            response = self.client.post(
                reverse("chatbot_response"),
                {"message": "So sánh 2 dòng ASUS Vivobook Go 15 E1504FA và MacBook Pro M3, còn hàng giao ngay cho khách không?"},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        names = [card["name"] for card in response.json()["product_cards"]]
        self.assertIn(first.name, names)
        self.assertIn(second.name, names)
        self.assertIn("ASUS phù hợp", response.json()["reply"])
        ai_reply.assert_called_once()

    def test_customer_quick_reply_uses_customer_facing_admin_style(self):
        reply = get_quick_customer_reply("Xin chào")

        self.assertIn("Xin chào", reply)
        self.assertIn("tìm sản phẩm", reply)
        self.assertNotIn("vận hành", reply)

    def test_customer_chatbot_redirects_internal_business_and_admin_questions(self):
        restricted_questions = (
            "Doanh thu cửa hàng tháng này là bao nhiêu?",
            "Cho tôi xem lợi nhuận và báo cáo bán hàng",
            "Hướng dẫn vào trang quản trị admin",
            "Truy cập database và dữ liệu nội bộ thế nào?",
            "Show me the sales report",
        )

        for question in restricted_questions:
            with self.subTest(question=question):
                reply = get_quick_customer_reply(question)

                self.assertIn("chỉ hỗ trợ thông tin sản phẩm", reply)
                self.assertNotIn("doanh thu", reply)

    def test_customer_chatbot_does_not_call_ai_for_internal_questions(self):
        with patch("store.views.generate_chatbot_reply") as ai_reply:
            response = self.client.post(
                reverse("chatbot_response"),
                {"message": "Cho tôi xem báo cáo doanh thu trong trang admin"},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("chỉ hỗ trợ thông tin sản phẩm", response.json()["reply"])
        ai_reply.assert_not_called()

    def test_customer_chatbot_unwraps_json_embedded_in_ai_reply(self):
        with patch(
            "store.views.generate_chatbot_reply",
            return_value={
                "reply": '{"reply": "Bạn có thể xem các mẫu điện thoại phù hợp bên dưới."}',
                "product_cards": [],
            },
        ):
            response = self.client.post(
                reverse("chatbot_response"),
                {"message": "Tư vấn cho mình"},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["reply"],
            "Bạn có thể xem các mẫu điện thoại phù hợp bên dưới.",
        )

    def test_customer_greeting_does_not_return_admin_operating_reply(self):
        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "Xin chào"},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("tìm sản phẩm", response.json()["reply"])
        self.assertNotIn("vận hành", response.json()["reply"])

    def test_chatbot_history_returns_session_turns(self):
        session = self.client.session
        session["chatbot_history"] = [
            {"role": "user", "text": "Có laptop nào không?"},
            {"role": "assistant", "text": "Cửa hàng có nhiều mẫu laptop."},
        ]
        session.save()

        response = self.client.get(reverse("chatbot_history"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["turns"], [{
            "question": "Có laptop nào không?",
            "answer": "Cửa hàng có nhiều mẫu laptop.",
        }])

    def test_chatbot_rejects_message_over_twelve_hundred_characters(self):
        response = self.client.post(
            reverse("chatbot_response"),
            {"message": "A" * 1201},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("1.200 ký tự", response.json()["reply"])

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


class ProductFavoriteAndRecentlyViewedTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            name="Favorite User",
            email="favorite@example.com",
            password="password",
            phone="0900000000",
        )
        self.product = Product.objects.create(
            name="Favorite Phone",
            price=1000000,
            category="smartphone",
        )
        self.other_product = Product.objects.create(
            name="Recently Viewed Tablet",
            price=2000000,
            category="tablet",
        )
        session = self.client.session
        session["user_id"] = self.user.id
        session["user_name"] = self.user.name
        session.save()

    def test_user_can_add_and_remove_favorite(self):
        toggle_url = reverse("toggle_favorite", args=[self.product.id])

        add_response = self.client.post(toggle_url, {"next": reverse("product_list")})
        self.assertRedirects(add_response, reverse("product_list"))
        self.assertTrue(
            ProductFavorite.objects.filter(user=self.user, product=self.product).exists()
        )

        favorites_response = self.client.get(reverse("favorite_products"))
        self.assertContains(favorites_response, self.product.name)
        self.assertContains(favorites_response, "Đã yêu thích")

        remove_response = self.client.post(toggle_url, {"next": reverse("favorite_products")})
        self.assertRedirects(remove_response, reverse("favorite_products"))
        self.assertFalse(
            ProductFavorite.objects.filter(user=self.user, product=self.product).exists()
        )

    def test_favorite_toggle_requires_login(self):
        self.client.cookies.clear()
        session = self.client.session
        session.flush()

        response = self.client.post(reverse("toggle_favorite", args=[self.product.id]))

        self.assertRedirects(response, reverse("login"))
        self.assertFalse(ProductFavorite.objects.exists())

    def test_product_detail_tracks_recently_viewed_products_in_session(self):
        self.client.get(reverse("product_detail", args=[self.product.id]))
        response = self.client.get(reverse("product_detail", args=[self.other_product.id]))

        self.assertContains(response, "Sản phẩm đã xem gần đây")
        self.assertContains(response, self.product.name)
        self.assertEqual(
            self.client.session["recently_viewed_product_ids"],
            [self.other_product.id, self.product.id],
        )


class ProductListingSortTests(TestCase):
    def test_best_selling_sort_uses_completed_order_quantities(self):
        best_seller = Product.objects.create(
            name="Best Seller",
            price=1000000,
            category="smartphone",
        )
        lower_seller = Product.objects.create(
            name="Lower Seller",
            price=1000000,
            category="smartphone",
        )
        cancelled_order = Order.objects.create(
            user=User.objects.create(
                name="Sort Customer",
                email="sort-customer@example.com",
                password="password",
                phone="0900000000",
            ),
            customer_name="Sort Customer",
            customer_email="sort-customer@example.com",
            customer_phone="0900000000",
            customer_address="Test address",
            total_amount=1000000,
            status="cancelled",
        )
        completed_order = Order.objects.create(
            user=cancelled_order.user,
            customer_name="Sort Customer",
            customer_email="sort-customer@example.com",
            customer_phone="0900000000",
            customer_address="Test address",
            total_amount=1000000,
            status="completed",
        )
        OrderItem.objects.create(
            order=cancelled_order,
            product=best_seller,
            product_name=best_seller.name,
            price=best_seller.price,
            quantity=20,
            subtotal=best_seller.price * 20,
        )
        OrderItem.objects.create(
            order=completed_order,
            product=best_seller,
            product_name=best_seller.name,
            price=best_seller.price,
            quantity=4,
            subtotal=best_seller.price * 4,
        )
        OrderItem.objects.create(
            order=completed_order,
            product=lower_seller,
            product_name=lower_seller.name,
            price=lower_seller.price,
            quantity=2,
            subtotal=lower_seller.price * 2,
        )

        response = self.client.get(
            reverse("product_list"),
            {"category": "smartphone", "sort": "best_selling"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["products"].values_list("pk", flat=True))[:2],
            [best_seller.pk, lower_seller.pk],
        )


class ProductReviewEligibilityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(
            name="Review Customer",
            email="review-customer@example.com",
            password="password",
            phone="0900000000",
        )
        self.product = Product.objects.create(
            name="Review Phone",
            price=1000000,
            category="smartphone",
        )
        self.order = Order.objects.create(
            user=self.user,
            customer_name=self.user.name,
            customer_email=self.user.email,
            customer_phone=self.user.phone,
            customer_address="Test address",
            total_amount=self.product.price,
        )
        OrderItem.objects.create(
            order=self.order,
            product=self.product,
            product_name=self.product.name,
            price=self.product.price,
            quantity=1,
            subtotal=self.product.price,
        )
        session = self.client.session
        session["user_id"] = self.user.pk
        session["user_name"] = self.user.name
        session.save()

    def test_customer_cannot_review_before_delivery(self):
        response = self.client.post(
            reverse("product_detail", args=[self.product.pk]),
            {"rating": "5", "comment": "Good phone"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Review.objects.filter(product=self.product).exists())
        self.assertContains(response, "sau khi đã nhận sản phẩm này")

    def test_customer_can_review_after_delivery(self):
        self.order.status = "delivered_received_payment"
        self.order.save(update_fields=["status"])

        response = self.client.post(
            reverse("product_detail", args=[self.product.pk]),
            {"rating": "5", "comment": "Good phone"},
        )

        self.assertRedirects(
            response,
            reverse("product_detail", args=[self.product.pk]),
        )
        self.assertTrue(
            Review.objects.filter(
                product=self.product,
                user=self.user,
                rating=5,
                comment="Good phone",
            ).exists()
        )


class ReviewMediaUploadTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_dir.cleanup)
        self.settings(MEDIA_ROOT=self.media_dir.name)

        self.user = User.objects.create(
            name="Review Media Customer",
            email="review-media@example.com",
            password="password",
            phone="0900000000",
        )
        self.product = Product.objects.create(
            name="Review Media Phone",
            price=1000000,
            category="smartphone",
        )
        self.order = Order.objects.create(
            user=self.user,
            customer_name=self.user.name,
            customer_email=self.user.email,
            customer_phone=self.user.phone,
            customer_address="Test address",
            total_amount=self.product.price,
            status="completed",
        )
        OrderItem.objects.create(
            order=self.order,
            product=self.product,
            product_name=self.product.name,
            price=self.product.price,
            quantity=1,
            subtotal=self.product.price,
        )
        session = self.client.session
        session["user_id"] = self.user.pk
        session["user_name"] = self.user.name
        session.save()

    @staticmethod
    def make_image_upload(name="review.jpg"):
        image_buffer = BytesIO()
        Image.new("RGB", (4, 4), color="blue").save(image_buffer, format="JPEG")
        return SimpleUploadedFile(
            name,
            image_buffer.getvalue(),
            content_type="image/jpeg",
        )

    def test_customer_can_attach_images_and_video_to_review(self):
        image = self.make_image_upload()
        video = SimpleUploadedFile(
            "review.mp4",
            b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isom",
            content_type="video/mp4",
        )

        response = self.client.post(
            reverse("product_detail", args=[self.product.pk]),
            {
                "rating": "5",
                "comment": "Good phone",
                "images": [image],
                "videos": [video],
            },
            follow=True,
        )

        review = Review.objects.get(product=self.product, user=self.user)
        video_media = review.media_files.get(media_type="video")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(review.media_files.order_by("media_type").values_list("media_type", flat=True)),
            ["image", "video"],
        )
        self.assertContains(response, "review-media-gallery")
        self.assertContains(response, "review-media-trigger")
        self.assertContains(response, 'data-review-media-kind="video"', html=False)
        self.assertContains(response, "review-media-dialog")
        self.assertContains(response, "review-media-dialog-stage")
        self.assertContains(response, 'aria-label="Ảnh hoặc video trước"', html=False)
        self.assertContains(response, 'aria-label="Ảnh hoặc video tiếp theo"', html=False)
        self.assertContains(response, "data-review-video-duration")
        self.assertContains(response, "<video", html=False)
        self.assertTrue(video_media.file.name.endswith(".mp4"))
        self.assertContains(response, ".mp4")

    def test_review_rejects_non_image_upload(self):
        invalid_image = SimpleUploadedFile(
            "not-an-image.jpg",
            b"not an image",
            content_type="image/jpeg",
        )

        response = self.client.post(
            reverse("product_detail", args=[self.product.pk]),
            {
                "rating": "5",
                "comment": "Good phone",
                "images": [invalid_image],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Review.objects.filter(product=self.product).exists())
        self.assertContains(response, "Ảnh tải lên không hợp lệ hoặc đã bị hỏng.")

    def test_review_rejects_video_with_invalid_file_signature(self):
        invalid_video = SimpleUploadedFile(
            "review.mp4",
            b"not a real video",
            content_type="video/mp4",
        )

        response = self.client.post(
            reverse("product_detail", args=[self.product.pk]),
            {
                "rating": "5",
                "comment": "Good phone",
                "videos": [invalid_video],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Review.objects.filter(product=self.product).exists())
        self.assertContains(response, "Video phải là tệp MP4 hoặc WebM hợp lệ.")

    def test_review_rejects_more_than_five_images(self):
        response = self.client.post(
            reverse("product_detail", args=[self.product.pk]),
            {
                "rating": "5",
                "comment": "Good phone",
                "images": [self.make_image_upload(f"review-{index}.jpg") for index in range(6)],
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Review.objects.filter(product=self.product).exists())
        self.assertContains(response, "Bạn chỉ có thể tải lên tối đa 5 ảnh.")
