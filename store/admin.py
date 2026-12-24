from datetime import datetime, time, timedelta
import json
import logging
import queue
import threading
import time as time_module
import uuid

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from django import forms
from django.contrib import admin, messages
from django.contrib.admin import AdminSite
from django.core.exceptions import RequestDataTooBig, ValidationError
from django.db import close_old_connections, transaction
from django.db.models import Avg, Count, F, Q, Sum
from django.http import HttpResponse, JsonResponse, QueryDict, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import escape, format_html, format_html_join
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_GET, require_POST
from urllib.parse import urlencode

from .models import (
    CATEGORY_CHOICES,
    AdminAIChatConversation,
    AdminAIChatTurn,
    Brand,
    ContactMessage,
    Coupon,
    CustomerCoupon,
    InventoryMovement,
    LoyaltyPointTransaction,
    Order,
    OrderItem,
    PaymentTransaction,
    Product,
    ProductImage,
    Review,
    ReviewMedia,
    User,
    UserAddress,
)
from .services.order_payments import (
    PAYMENT_TIMEOUT_REASON,
    VIETQR_PAYMENT_EXPIRED_REASON,
    VIETQR_RETRY_EXPIRED_REASON,
    expire_unpaid_online_orders,
)
from .services.inventory import (
    InsufficientStock,
    adjust_product_stock,
    finalize_order_stock,
    release_order_stock,
    reserve_order_stock,
)
from .services.chatbot_ai import (
    generate_admin_ai_reply,
    get_quick_admin_reply,
    get_product_performance_recommendations,
)
from .services.admin_ai_analytics import (
    InvalidAdminReportingPeriod,
    build_admin_ai_performance_context,
    get_recent_customer_order_reply,
    get_recent_customer_registration_reply,
)

logger = logging.getLogger(__name__)

_PRODUCT_AI_REFRESH_JOBS = {}
_PRODUCT_AI_REFRESH_JOBS_LOCK = threading.Lock()
_PRODUCT_AI_REFRESH_JOB_TTL = 1800


class InventoryAdjustmentForm(forms.Form):
    quantity_change = forms.IntegerField(
        label="Số lượng thay đổi",
        help_text="Số dương để nhập thêm; số âm để giảm tồn cho từng sản phẩm đã chọn.",
    )
    products = forms.ModelMultipleChoiceField(
        queryset=Product.objects.order_by("name"),
        label="Sản phẩm áp dụng",
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "Hãy chọn ít nhất một sản phẩm."},
    )

    def clean_quantity_change(self):
        quantity_change = self.cleaned_data["quantity_change"]
        if quantity_change == 0:
            raise forms.ValidationError("Số lượng thay đổi phải khác 0.")
        return quantity_change


class AdminAIChatHistoryFilterForm(forms.Form):
    date = forms.DateField(
        input_formats=["%d/%m/%Y"],
        label="Chọn ngày",
        widget=forms.DateInput(
            attrs={
                "type": "text",
                "inputmode": "numeric",
                "placeholder": "dd/mm/yyyy",
                "autocomplete": "off",
            },
            format="%d/%m/%Y",
        ),
    )


class HuyPhatAdminSite(AdminSite):
    site_header = "HUY PHAT STORE - B\u1ea3ng \u0111i\u1ec1u khi\u1ec3n qu\u1ea3n tr\u1ecb"
    site_title = "HUY PHAT STORE Admin"
    index_title = "T\u1ed5ng quan qu\u1ea3n tr\u1ecb"

    def each_context(self, request):
        context = super().each_context(request)
        context["site_header"] = self.site_header
        context["site_title"] = self.site_title
        return context

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path("export-report-page/", self.admin_view(self.export_report_page), name="export_report_page"),
            path("export-report/", self.admin_view(self.export_report), name="export_report"),
            path("refresh-product-ai/", self.admin_view(require_POST(self.refresh_product_ai)), name="refresh_product_ai"),
            path("refresh-product-ai/status/", self.admin_view(require_GET(self.product_ai_refresh_status)), name="refresh_product_ai_status"),
            path("admin-ai-chat/", self.admin_view(require_POST(self.admin_ai_chat)), name="admin_ai_chat"),
            path("admin-ai-chat/today/", self.admin_view(require_GET(self.admin_ai_chat_today)), name="admin_ai_chat_today"),
            path("admin-ai-chat-history/", self.admin_view(require_GET(self.admin_ai_chat_history)), name="admin_ai_chat_history"),
            path("inventory/", self.admin_view(self.inventory_adjustment), name="inventory_adjustment"),
        ]
        return custom_urls + urls

    def inventory_adjustment(self, request):
        form = InventoryAdjustmentForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            change = form.cleaned_data["quantity_change"]
            products = form.cleaned_data["products"]
            reason = (
                "Nhập hàng loạt từ trang quản lý tồn kho"
                if change > 0
                else "Giảm tồn hàng loạt từ trang quản lý tồn kho"
            )
            try:
                with transaction.atomic():
                    updated_products = [
                        adjust_product_stock(
                            product_id=product.pk,
                            quantity_change=change,
                            reason=reason,
                            actor=request.user,
                        )
                        for product in products
                    ]
            except InsufficientStock as error:
                form.add_error("quantity_change", str(error))
            except Product.DoesNotExist:
                form.add_error("products", "Có sản phẩm không còn tồn tại. Vui lòng tải lại trang.")
            else:
                messages.success(
                    request,
                    f"Đã {'tăng' if change > 0 else 'giảm'} tồn {abs(change)} sản phẩm "
                    f"cho {len(updated_products)} mặt hàng.",
                )
                return redirect("admin:inventory_adjustment")

        products = Product.objects.order_by("stock_quantity", "name")
        low_stock_products = products.filter(
            stock_quantity__gt=0,
            stock_quantity__lte=F("low_stock_threshold"),
        )
        out_of_stock_products = products.filter(stock_quantity=0)
        context = {
            **self.each_context(request),
            "title": "Quản lý tồn kho",
            "form": form,
            "total_products": products.count(),
            "total_units": products.aggregate(total=Sum("stock_quantity"))["total"] or 0,
            "low_stock_count": low_stock_products.count(),
            "out_of_stock_count": out_of_stock_products.count(),
            "low_stock_products": low_stock_products[:10],
            "out_of_stock_products": out_of_stock_products[:10],
            "recent_movements": InventoryMovement.objects.select_related(
                "product", "order", "created_by"
            )[:20],
        }
        return render(request, "admin/inventory_adjustment.html", context)

    def admin_ai_chat_today(self, request):
        today = timezone.localdate()
        conversation = (
            AdminAIChatConversation.objects.filter(
                user=request.user,
                conversation_date=today,
            )
            .prefetch_related("turns")
            .first()
        )
        turns = [
            {"question": turn.question, "answer": turn.answer}
            for turn in conversation.turns.all()
        ] if conversation else []
        return JsonResponse({"date": today.isoformat(), "turns": turns})

    def admin_ai_chat_history(self, request):
        today = timezone.localdate()
        form = AdminAIChatHistoryFilterForm(
            request.GET or None,
            initial={"date": today},
        )
        if form.is_bound:
            selected_date = form.cleaned_data["date"] if form.is_valid() else None
        else:
            selected_date = today

        conversations = []
        total_turns = 0
        if selected_date:
            conversations = list(
                AdminAIChatConversation.objects.filter(
                    conversation_date=selected_date,
                )
                .select_related("user")
                .prefetch_related("turns")
                .order_by("user__username", "user_id")
            )
            total_turns = sum(
                len(conversation.turns.all())
                for conversation in conversations
            )

        context = {
            **self.each_context(request),
            "title": "Lịch sử trao đổi AI",
            "form": form,
            "selected_date": selected_date,
            "conversations": conversations,
            "total_turns": total_turns,
        }
        return render(request, "admin/admin_ai_chat_history.html", context)

    def save_admin_ai_chat_turn(self, user, question, answer):
        today = timezone.localdate()
        with transaction.atomic():
            conversation, _ = AdminAIChatConversation.objects.get_or_create(
                user=user,
                conversation_date=today,
            )
            AdminAIChatTurn.objects.create(
                conversation=conversation,
                question=question,
                answer=answer,
            )
            conversation.save(update_fields=("updated_at",))
        return JsonResponse({"reply": answer, "date": today.isoformat()})

    def admin_ai_chat(self, request):
        try:
            request_body = request.body
        except RequestDataTooBig:
            return JsonResponse({"error": "Tin nhắn gửi lên quá lớn."}, status=413)

        if len(request_body) > 16000:
            return JsonResponse({"error": "Tin nhắn gửi lên quá lớn."}, status=413)

        try:
            payload = json.loads(request_body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"error": "Dữ liệu gửi lên không hợp lệ."}, status=400)

        if not isinstance(payload, dict):
            return JsonResponse({"error": "Dữ liệu gửi lên không hợp lệ."}, status=400)

        message = payload.get("message")
        if not isinstance(message, str) or not message.strip() or len(message) > 1200:
            return JsonResponse(
                {"error": "Tin nhắn phải có nội dung và không quá 1.200 ký tự."},
                status=400,
            )

        raw_history = payload.get("history", [])
        if not isinstance(raw_history, list):
            return JsonResponse({"error": "Lịch sử hội thoại không hợp lệ."}, status=400)

        for turn in raw_history[-8:]:
            if not isinstance(turn, dict):
                return JsonResponse({"error": "Lịch sử hội thoại không hợp lệ."}, status=400)
            role = turn.get("role")
            text = turn.get("text")
            if role not in {"user", "assistant"} or not isinstance(text, str):
                return JsonResponse({"error": "Lịch sử hội thoại không hợp lệ."}, status=400)

        message = message.strip()
        quick_reply = get_quick_admin_reply(message)
        if quick_reply:
            return self.save_admin_ai_chat_turn(request.user, message, quick_reply)

        try:
            recent_registration_reply = get_recent_customer_registration_reply(message)
            if recent_registration_reply:
                return self.save_admin_ai_chat_turn(
                    request.user,
                    message,
                    recent_registration_reply,
                )
            recent_order_reply = get_recent_customer_order_reply(message)
        except InvalidAdminReportingPeriod as error:
            return JsonResponse({"error": str(error)}, status=400)
        if recent_order_reply:
            return self.save_admin_ai_chat_turn(
                request.user,
                message,
                recent_order_reply,
            )

        try:
            performance_context = build_admin_ai_performance_context(message)
        except InvalidAdminReportingPeriod as error:
            return JsonResponse({"error": str(error)}, status=400)
        recent_turns = list(
            AdminAIChatTurn.objects.filter(conversation__user=request.user)
            .order_by("-created_at", "-id")[:8]
        )
        conversation_history = []
        for turn in reversed(recent_turns):
            conversation_history.extend(
                (
                    {"role": "user", "text": turn.question[:800]},
                    {"role": "assistant", "text": turn.answer[:800]},
                )
            )
        result = generate_admin_ai_reply(
            message,
            performance_context,
            conversation_history,
        )
        if result.get("status") != "active":
            return JsonResponse(
                {"error": result.get("error", "AI chưa thể trả lời lúc này.")},
                status=503,
            )
        return self.save_admin_ai_chat_turn(request.user, message, result["reply"])

    def refresh_product_ai(self, request):
        rating_counts = {
            item["rating"]: item["count"]
            for item in Review.objects.values("rating").annotate(count=Count("id"))
        }
        if request.headers.get("X-AI-Refresh-Mode") == "background":
            job_id = uuid.uuid4().hex
            now = time_module.monotonic()
            with _PRODUCT_AI_REFRESH_JOBS_LOCK:
                expired_jobs = [
                    key
                    for key, job in _PRODUCT_AI_REFRESH_JOBS.items()
                    if now - job["created_at"] > _PRODUCT_AI_REFRESH_JOB_TTL
                ]
                for key in expired_jobs:
                    del _PRODUCT_AI_REFRESH_JOBS[key]
                _PRODUCT_AI_REFRESH_JOBS[job_id] = {
                    "owner_id": request.user.pk,
                    "created_at": now,
                    "state": "running",
                    "progress": {
                        "percent": 0,
                        "title": "Đang gửi yêu cầu",
                        "detail": "Gemini đang phân tích số liệu đánh giá tổng hợp.",
                    },
                    "result": None,
                }

            worker = threading.Thread(
                target=self.run_product_ai_refresh_job,
                args=(job_id, rating_counts),
                daemon=True,
            )
            worker.start()
            return JsonResponse({"job_id": job_id, "state": "running"}, status=202)

        if request.headers.get("Accept", "").startswith("text/event-stream"):
            return self.stream_product_ai_refresh(rating_counts)

        result = get_product_performance_recommendations(rating_counts, force_refresh=True)
        if request.headers.get("Accept", "").startswith("application/json"):
            result.setdefault("items", [])
            result.setdefault("sources", [])
            return JsonResponse(result)

        if result["source"] == "gemini":
            messages.success(
                request,
                "Gemini đã tạo đề xuất mới từ số liệu đánh giá.",
            )
        else:
            messages.warning(request, result["message"])

        requested_query = QueryDict(request.POST.get("return_query", ""))
        allowed_parameters = ("mode", "stats_date", "time_unit", "stats_scope", "from_date", "to_date")
        query_parameters = {
            key: requested_query.get(key)
            for key in allowed_parameters
            if requested_query.get(key)
        }
        redirect_url = reverse("admin:index")
        if query_parameters:
            redirect_url += "?" + urlencode(query_parameters)
        return redirect(redirect_url)

    def product_ai_refresh_status(self, request):
        job_id = request.GET.get("job_id", "")
        with _PRODUCT_AI_REFRESH_JOBS_LOCK:
            job = _PRODUCT_AI_REFRESH_JOBS.get(job_id)
            if (
                not job
                or time_module.monotonic() - job["created_at"] > _PRODUCT_AI_REFRESH_JOB_TTL
                or job["owner_id"] != request.user.pk
            ):
                return JsonResponse({"error": "Không tìm thấy yêu cầu làm mới này."}, status=404)
            response_data = {
                "state": job["state"],
                "progress": job["progress"],
                "result": job["result"],
            }
        return JsonResponse(response_data)

    def run_product_ai_refresh_job(self, job_id, rating_counts):
        close_old_connections()

        def report_progress(percent, title, detail):
            with _PRODUCT_AI_REFRESH_JOBS_LOCK:
                job = _PRODUCT_AI_REFRESH_JOBS.get(job_id)
                if job:
                    job["progress"] = {
                        "percent": percent,
                        "title": title,
                        "detail": detail,
                    }

        try:
            result = get_product_performance_recommendations(
                rating_counts,
                force_refresh=True,
                progress_callback=report_progress,
            )
        except Exception:
            logger.exception("Background product AI refresh failed unexpectedly.")
            result = {
                "status": "error",
                "status_label": "Cập nhật chưa thành công",
                "message": "Không thể hoàn tất yêu cầu AI. Vui lòng kiểm tra log máy chủ.",
                "source": "local",
                "analysis": "",
                "items": [],
                "sources": [],
            }
        finally:
            close_old_connections()

        with _PRODUCT_AI_REFRESH_JOBS_LOCK:
            job = _PRODUCT_AI_REFRESH_JOBS.get(job_id)
            if job:
                job["result"] = result
                job["state"] = "complete"

    def stream_product_ai_refresh(self, rating_counts):
        events = queue.Queue()

        def report_progress(percent, title, detail):
            events.put({
                "type": "progress",
                "percent": percent,
                "title": title,
                "detail": detail,
            })

        def run_refresh():
            try:
                result = get_product_performance_recommendations(
                    rating_counts,
                    force_refresh=True,
                    progress_callback=report_progress,
                )
            except Exception:
                logger.exception("Streaming product AI refresh failed unexpectedly.")
                result = {
                    "status": "error",
                    "status_label": "Cập nhật chưa thành công",
                    "message": "Không thể hoàn tất yêu cầu AI. Vui lòng kiểm tra log máy chủ.",
                    "source": "local",
                    "analysis": "",
                    "items": [],
                    "sources": [],
                }
            events.put({"type": "result", "data": result})
            events.put(None)

        worker = threading.Thread(target=run_refresh, daemon=True)
        worker.start()

        def stream_events():
            while True:
                try:
                    event = events.get(timeout=15)
                except queue.Empty:
                    yield ": keep-alive\n\n"
                    continue
                if event is None:
                    break
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        response = StreamingHttpResponse(
            stream_events(),
            content_type="text/event-stream; charset=utf-8",
        )
        response["Cache-Control"] = "no-cache, no-transform"
        response["X-Accel-Buffering"] = "no"
        return response

    def export_report_page(self, request):
        today = timezone.localdate().isoformat()
        return render(request, "admin/export_report.html", {
            "export_url": reverse("admin:export_report"),
            "admin_url": reverse("admin:index"),
            "from_date": request.GET.get("from_date") or today,
            "to_date": request.GET.get("to_date") or today,
        })

    def app_index(self, request, app_label=None, extra_context=None):
        return redirect("admin:index")

    def export_report(self, request):
        today = timezone.localdate()
        from_date_str = request.GET.get("from_date", today.isoformat())
        to_date_str = request.GET.get("to_date", today.isoformat())

        try:
            from_date = datetime.strptime(from_date_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            from_date = today
            from_date_str = today.isoformat()

        try:
            to_date = datetime.strptime(to_date_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            to_date = today
            to_date_str = today.isoformat()

        if from_date > to_date:
            from_date, to_date = to_date, from_date
            from_date_str = from_date.isoformat()
            to_date_str = to_date.isoformat()

        selected_date_str = request.GET.get("stats_date", today.isoformat())
        try:
            selected_date = datetime.strptime(selected_date_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            selected_date = to_date
        if selected_date < from_date or selected_date > to_date:
            selected_date = to_date

        selected_mode = request.GET.get("mode", "revenue")
        mode_labels = {
            "revenue": "Doanh thu",
            "completed_revenue": "Doanh thu",
            "users": "Người dùng",
            "products": "Sản phẩm",
            "orders": "Đơn hàng",
            "phones": "Sản phẩm bán",
        }
        admin_export_models = dict(self._registry)
        for model_admin in self._registry.values():
            for inline_admin in getattr(model_admin, "inlines", ()):
                admin_export_models.setdefault(inline_admin.model, None)
        excluded_export_models = {ProductImage, ReviewMedia}
        admin_export_models = sorted(
            (
                model
                for model in admin_export_models
                if model not in excluded_export_models
            ),
            key=lambda model: (
                str(model._meta.verbose_name_plural).casefold(),
                model._meta.model_name,
            ),
        )

        current_timezone = timezone.get_current_timezone()

        def local_day_bounds(target_date):
            start = timezone.make_aware(
                datetime.combine(target_date, time.min),
                current_timezone,
            )
            end = timezone.make_aware(
                datetime.combine(target_date + timedelta(days=1), time.min),
                current_timezone,
            )
            return start, end

        report_start, _ = local_day_bounds(from_date)
        _, report_end = local_day_bounds(to_date)

        def report_period_queryset(model):
            queryset = model._default_manager.all()
            if model is OrderItem:
                return queryset.filter(
                    order__created_at__gte=report_start,
                    order__created_at__lt=report_end,
                )
            if model is Product:
                sold_product_ids = (
                    OrderItem.objects.filter(
                        order__status="completed",
                        order__created_at__gte=report_start,
                        order__created_at__lt=report_end,
                    )
                    .exclude(product_id__isnull=True)
                    .values("product_id")
                )
                return queryset.filter(
                    Q(created_at__gte=report_start, created_at__lt=report_end)
                    | Q(pk__in=sold_product_ids)
                ).distinct()

            created_at_field = next(
                (field for field in model._meta.fields if field.name == "created_at"),
                None,
            )
            if created_at_field is None:
                return queryset
            if created_at_field.get_internal_type() == "DateField":
                return queryset.filter(created_at__gte=from_date, created_at__lte=to_date)
            return queryset.filter(
                created_at__gte=report_start,
                created_at__lt=report_end,
            )

        all_records_models = {
            ContactMessage,
            Coupon,
            CustomerCoupon,
            Product,
            Review,
            User,
            UserAddress,
        }

        def admin_export_queryset(model):
            if model in all_records_models:
                return model._default_manager.all()
            return report_period_queryset(model)

        completed_orders = Order.objects.filter(
            status="completed",
            created_at__gte=report_start,
            created_at__lt=report_end,
        )
        revenue = completed_orders.aggregate(total=Sum("total_amount"))["total"] or 0
        order_count = completed_orders.count()
        selected_day_start, selected_day_end = local_day_bounds(selected_date)
        previous_day_start, _ = local_day_bounds(selected_date - timedelta(days=1))
        phones_sold = (
            OrderItem.objects.filter(
                order__status="completed",
                order__created_at__gte=report_start,
                order__created_at__lt=report_end,
                product__category="smartphone",
            )
            .aggregate(total=Sum("quantity"))["total"]
            or 0
        )

        selected_day_orders = Order.objects.filter(
            status="completed",
            created_at__gte=selected_day_start,
            created_at__lt=selected_day_end,
        )
        selected_day_revenue = selected_day_orders.aggregate(total=Sum("total_amount"))["total"] or 0
        selected_day_order_count = selected_day_orders.count()
        previous_day_revenue = (
            Order.objects.filter(
                status="completed",
                created_at__gte=previous_day_start,
                created_at__lt=selected_day_start,
            )
            .aggregate(total=Sum("total_amount"))["total"]
            or 0
        )
        revenue_change_percent = (
            ((selected_day_revenue - previous_day_revenue) / previous_day_revenue) * 100
            if previous_day_revenue
            else (100 if selected_day_revenue else 0)
        )

        total_products = Product.objects.count()
        total_users = User.objects.count()

        daily_totals = {}
        for created_at, amount in completed_orders.values_list("created_at", "total_amount").iterator():
            report_date = (
                timezone.localtime(created_at).date()
                if timezone.is_aware(created_at)
                else created_at.date()
            )
            day_data = daily_totals.setdefault(
                report_date,
                {"revenue": 0, "orders": 0},
            )
            day_data["revenue"] += amount
            day_data["orders"] += 1
        daily_rows = []
        current_date = from_date
        while current_date <= to_date:
            day_data = daily_totals.get(current_date)
            daily_rows.append((
                current_date.strftime("%d/%m/%Y"),
                int(day_data["revenue"]) if day_data else 0,
                day_data["orders"] if day_data else 0,
            ))
            current_date += timedelta(days=1)

        period_order_items = OrderItem.objects.filter(
            order__status="completed",
            order__created_at__gte=report_start,
            order__created_at__lt=report_end,
        )
        category_sales_counts = {
            item["product__category"] or "other": item["quantity"]
            for item in period_order_items.values("product__category").annotate(
                quantity=Sum("quantity")
            )
        }
        total_units_sold = sum(category_sales_counts.values())

        products = list(admin_export_queryset(Product).order_by("id"))
        review_stats = {
            product_id: (average_rating, review_count)
            for product_id, average_rating, review_count in report_period_queryset(
                Review
            ).values("product_id")
            .annotate(average_rating=Avg("rating"), review_count=Count("id"))
            .values_list("product_id", "average_rating", "review_count")
        }
        sales_stats = {
            product_id: units_sold
            for product_id, units_sold in period_order_items
            .exclude(product_id__isnull=True)
            .values("product_id")
            .annotate(units_sold=Sum("quantity"))
            .values_list("product_id", "units_sold")
        }
        image_counts = {
            product_id: image_count
            for product_id, image_count in report_period_queryset(ProductImage)
            .values("product_id")
            .annotate(image_count=Count("id"))
            .values_list("product_id", "image_count")
        }
        orders = list(report_period_queryset(Order).order_by("created_at", "id"))
        order_items = list(
            report_period_queryset(OrderItem)
            .select_related("order", "product")
            .order_by("order_id", "id")
        )
        payment_transactions = list(
            PaymentTransaction.objects.filter(
                created_at__gte=report_start,
                created_at__lt=report_end,
            )
            .select_related("order")
            .order_by("created_at", "id")
        )
        contacts = list(
            admin_export_queryset(ContactMessage).order_by("created_at", "id")
        )
        brands = list(report_period_queryset(Brand).order_by("name", "id"))
        users = list(User.objects.order_by("id"))
        reviews = list(
            admin_export_queryset(Review)
            .select_related("product", "user")
            .order_by("created_at", "id")
        )
        order_status_counts = {}
        for order in orders:
            order_status_counts[order.status] = order_status_counts.get(order.status, 0) + 1

        workbook = Workbook()
        workbook.properties.title = "Báo cáo thống kê HUY PHAT STORE"
        workbook.properties.subject = "Tổng quan kinh doanh và sản phẩm"
        workbook.properties.creator = "HUY PHAT STORE"

        title_fill = PatternFill("solid", fgColor="172554")
        header_fill = PatternFill("solid", fgColor="1D4ED8")
        alternate_fill = PatternFill("solid", fgColor="EFF6FF")
        white_fill = PatternFill("solid", fgColor="FFFFFF")
        thin_border = Border(
            left=Side(style="thin", color="D1D5DB"),
            right=Side(style="thin", color="D1D5DB"),
            top=Side(style="thin", color="D1D5DB"),
            bottom=Side(style="thin", color="D1D5DB"),
        )

        def prepare_sheet(sheet, title, subtitle, column_count):
            sheet.sheet_view.showGridLines = False
            sheet.sheet_properties.tabColor = "0F766E"
            sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=column_count)
            title_cell = sheet.cell(row=1, column=1, value=title)
            title_cell.font = Font(size=16, bold=True, color="FFFFFF")
            title_cell.fill = title_fill
            title_cell.alignment = Alignment(horizontal="left", vertical="center")
            title_cell.border = thin_border
            sheet.row_dimensions[1].height = 32
            sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=column_count)
            subtitle_cell = sheet.cell(row=2, column=1, value=subtitle)
            subtitle_cell.font = Font(size=10, italic=True, color="475569")
            subtitle_cell.alignment = Alignment(vertical="center")
            sheet.row_dimensions[2].height = 22

        def write_table(sheet, header_row, headers, rows, currency_columns=(), percent_columns=()):
            for column_index, label in enumerate(headers, start=1):
                cell = sheet.cell(row=header_row, column=column_index, value=label)
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.border = thin_border

            for row_index, values in enumerate(rows, start=header_row + 1):
                row_fill = alternate_fill if (row_index - header_row) % 2 else white_fill
                for column_index, value in enumerate(values, start=1):
                    cell = sheet.cell(row=row_index, column=column_index, value=value)
                    cell.fill = row_fill
                    cell.border = thin_border
                    cell.alignment = Alignment(vertical="center")
                    if column_index in currency_columns:
                        cell.number_format = '#,##0 "₫";[Red]-#,##0 "₫";–'
                    elif column_index in percent_columns:
                        cell.number_format = "0.0%"
                    elif isinstance(value, int):
                        cell.number_format = "#,##0"
                    elif isinstance(value, float):
                        cell.number_format = "#,##0.##"
            sheet.row_dimensions[header_row].height = 26
            return header_row + len(rows)

        def finish_sheet(sheet, widths):
            for column, width in widths.items():
                sheet.column_dimensions[column].width = width
            sheet.sheet_properties.pageSetUpPr.fitToPage = True
            sheet.page_setup.fitToWidth = 1
            sheet.page_setup.fitToHeight = 0
            sheet.page_setup.orientation = "landscape"
            sheet.print_title_rows = "1:4"

        def add_detail_sheet(title, subtitle, headers, rows, widths, currency_columns=()):
            sheet = workbook.create_sheet(title)
            prepare_sheet(sheet, title.upper(), subtitle, len(headers))
            last_row = write_table(
                sheet,
                4,
                headers,
                rows,
                currency_columns=currency_columns,
            )
            sheet.freeze_panes = "A5"
            sheet.auto_filter.ref = f"A4:{sheet.cell(row=4, column=len(headers)).column_letter}{max(last_row, 4)}"
            finish_sheet(sheet, widths)
            return sheet

        summary = workbook.active
        summary.title = "Tổng quan"
        summary.freeze_panes = "A9"
        prepare_sheet(
            summary,
            "BÁO CÁO THỐNG KÊ HUY PHAT STORE",
            f"Kỳ báo cáo: {from_date.strftime('%d/%m/%Y')} - {to_date.strftime('%d/%m/%Y')}  |  Xuất lúc: {timezone.localtime():%d/%m/%Y %H:%M}",
            3,
        )
        summary["A4"] = "Chế độ đang xem"
        summary["B4"] = mode_labels.get(selected_mode, "Doanh thu")
        summary["A5"] = "Ngày thống kê biểu đồ doanh thu"
        summary["B5"] = selected_date.strftime("%d/%m/%Y")
        for cell in (summary["A4"], summary["A5"]):
            cell.font = Font(bold=True, color="172554")
        for cell in (summary["B4"], summary["B5"]):
            cell.font = Font(color="1D4ED8")

        revenue_target_percent = min(1, selected_day_revenue / 50000000) if selected_day_revenue else 0
        order_target_percent = min(1, order_count / 20)
        phone_target_percent = min(1, phones_sold / 20)
        summary_rows = [
            ("Doanh thu đơn hoàn thành", int(revenue), f"Trong kỳ {from_date.strftime('%d/%m/%Y')} - {to_date.strftime('%d/%m/%Y')}"),
            ("Số đơn hoàn thành", order_count, "Trong kỳ báo cáo"),
            ("Điện thoại đã bán", int(phones_sold), "Trong kỳ báo cáo"),
            ("Tổng sản phẩm", total_products, "Tồn kho hiện tại"),
            ("Tổng người dùng", total_users, "Tài khoản hiện tại"),
            ("Doanh thu ngày thống kê", int(selected_day_revenue), selected_date.strftime("%d/%m/%Y")),
            ("Đơn hoàn thành ngày thống kê", selected_day_order_count, selected_date.strftime("%d/%m/%Y")),
            ("Doanh thu so với ngày trước", revenue_change_percent / 100, "So với ngày liền trước"),
            ("Tiến độ mục tiêu doanh thu ngày", revenue_target_percent, "Mục tiêu 50.000.000 đ"),
            ("Tiến độ mục tiêu đơn hoàn thành", order_target_percent, "Mục tiêu 20 đơn trong kỳ"),
            ("Tiến độ mục tiêu điện thoại", phone_target_percent, "Mục tiêu 20 máy trong kỳ"),
        ]
        write_table(summary, 8, ["Chỉ số", "Giá trị", "Phạm vi / ghi chú"], summary_rows,
                    currency_columns=(2,), percent_columns=(2,))
        for row_index in (9, 14):
            summary.cell(row=row_index, column=2).number_format = '#,##0 "₫"'
        for row_index in (10, 11, 12, 13, 15):
            summary.cell(row=row_index, column=2).number_format = "#,##0"
        for row_index in (16, 17, 18, 19):
            summary.cell(row=row_index, column=2).number_format = "0.0%"

        status_rows = [
            (status_label, order_status_counts.get(status_key, 0),
             order_status_counts.get(status_key, 0) / len(orders) if orders else 0)
            for status_key, status_label in Order.STATUS_CHOICES
        ]
        status_end = write_table(
            summary,
            22,
            ["Trạng thái đơn hàng", "Số đơn", "Tỷ trọng"],
            status_rows,
            percent_columns=(3,),
        )
        summary.cell(row=status_end + 1, column=1, value="Tổng đơn hàng")
        summary.cell(row=status_end + 1, column=2, value=len(orders))
        for cell in summary[status_end + 1][:3]:
            cell.font = Font(bold=True, color="172554")
            cell.fill = PatternFill("solid", fgColor="DBEAFE")
            cell.border = thin_border
        summary.cell(row=status_end + 1, column=2).number_format = "#,##0"

        module_counts = [
            ("Form liên hệ", len(contacts), "Toàn bộ bản ghi hiện có"),
            ("Hãng", len(brands), "Danh mục hiện tại"),
            ("Người dùng", len(users), "Toàn bộ tài khoản hiện có"),
            ("Sản phẩm", len(products), "Toàn bộ sản phẩm hiện có"),
            ("Đánh giá", len(reviews), "Toàn bộ bản ghi hiện có"),
            ("Đơn hàng", len(orders), "Phát sinh trong kỳ"),
            ("Chi tiết đơn hàng", len(order_items), "Theo đơn hàng trong kỳ"),
            ("Giao dịch thanh toán", len(payment_transactions), "Phát sinh trong kỳ"),
        ]
        fixed_count_models = {
            ContactMessage,
            Brand,
            User,
            Product,
            Review,
            Order,
            OrderItem,
            PaymentTransaction,
        }
        module_counts.extend(
            (
                str(model._meta.verbose_name_plural),
                admin_export_queryset(model).count(),
                "Toàn bộ bản ghi hiện có"
                if model in all_records_models
                else "Bản ghi trong kỳ",
            )
            for model in admin_export_models
            if model not in fixed_count_models
        )
        module_end = write_table(
            summary,
            32,
            ["Dữ liệu quản trị", "Số bản ghi", "Ghi chú"],
            module_counts,
        )
        summary.auto_filter.ref = f"A32:C{module_end}"
        finish_sheet(summary, {"A": 38, "B": 24, "C": 48})

        revenue_sheet = workbook.create_sheet("Doanh thu")
        prepare_sheet(
            revenue_sheet,
            "DOANH THU THEO NGÀY",
            "Chỉ tính đơn hàng có trạng thái Hoàn thành; ngày không phát sinh được ghi nhận bằng 0.",
            3,
        )
        revenue_data_end = write_table(
            revenue_sheet,
            5,
            ["Ngày", "Doanh thu", "Đơn hoàn thành"],
            daily_rows,
            currency_columns=(2,),
        )
        total_row = revenue_data_end + 1
        revenue_sheet.cell(row=total_row, column=1, value="TỔNG CỘNG")
        revenue_sheet.cell(row=total_row, column=2, value=int(revenue))
        revenue_sheet.cell(row=total_row, column=3, value=order_count)
        for cell in revenue_sheet[total_row][:3]:
            cell.font = Font(bold=True, color="172554")
            cell.fill = PatternFill("solid", fgColor="DBEAFE")
            cell.border = thin_border
        revenue_sheet.cell(row=total_row, column=2).number_format = '#,##0 "₫"'
        revenue_sheet.auto_filter.ref = f"A5:C{revenue_data_end}"
        revenue_sheet.freeze_panes = "A6"
        finish_sheet(revenue_sheet, {"A": 18, "B": 22, "C": 20, "D": 4})

        chart = BarChart()
        chart.type = "col"
        chart.style = 10
        chart.title = "Doanh thu hoàn thành theo ngày"
        chart.y_axis.title = "Doanh thu (₫)"
        chart.x_axis.title = "Ngày"
        chart.height = 8
        chart.width = 18
        if daily_rows:
            chart.add_data(Reference(revenue_sheet, min_col=2, min_row=5, max_row=revenue_data_end), titles_from_data=True)
            chart.set_categories(Reference(revenue_sheet, min_col=1, min_row=6, max_row=revenue_data_end))
            revenue_sheet.add_chart(chart, "E5")

        category_sheet = workbook.create_sheet("Danh mục")
        prepare_sheet(
            category_sheet,
            "SẢN PHẨM ĐÃ BÁN THEO DANH MỤC",
            f"Số lượng sản phẩm trong đơn hoàn thành từ {from_date:%d/%m/%Y} đến {to_date:%d/%m/%Y}.",
            3,
        )
        category_rows = [
            (
                "Phụ kiện di động" if category_key == "accessory" else category_name,
                category_sales_counts.get(category_key, 0),
                category_sales_counts.get(category_key, 0) / total_units_sold
                if total_units_sold else 0,
            )
            for category_key, category_name in CATEGORY_CHOICES
        ]
        category_rows.append(
            ("Tổng cộng", total_units_sold, 1 if total_units_sold else 0)
        )
        category_end = write_table(
            category_sheet,
            4,
            ["Danh mục", "Số lượng bán", "Tỷ trọng"],
            category_rows,
            percent_columns=(3,),
        )
        for cell in category_sheet[category_end][:3]:
            cell.font = Font(bold=True, color="172554")
            cell.fill = PatternFill("solid", fgColor="DBEAFE")
            cell.border = thin_border
        category_sheet.freeze_panes = "A5"
        category_sheet.auto_filter.ref = f"A4:C{category_end - 1}"
        finish_sheet(category_sheet, {"A": 28, "B": 20, "C": 18})

        payment_rows = [
            (
                payment.id,
                payment.order_id,
                payment.request_id,
                payment.order_reference,
                payment.transaction_id,
                payment.get_status_display(),
                payment.result_code,
                payment.failure_reason,
                payment.amount,
                timezone.localtime(payment.created_at).strftime("%d/%m/%Y %H:%M"),
                timezone.localtime(payment.reported_at).strftime("%d/%m/%Y %H:%M")
                if payment.reported_at else "",
                timezone.localtime(payment.completed_at).strftime("%d/%m/%Y %H:%M")
                if payment.completed_at else "",
                payment.proof_image.name if payment.proof_image else "",
            )
            for payment in payment_transactions
        ]
        payment_sheet = add_detail_sheet(
            "Giao dịch",
            (
                "Các lần thanh toán phát sinh trong kỳ; không xuất URL checkout nội bộ. "
                "Ảnh chứng từ là đường dẫn lưu trữ."
            ),
            [
                "Mã giao dịch", "Mã đơn", "Mã yêu cầu", "Mã đơn tại cổng",
                "Mã giao dịch tại cổng", "Trạng thái", "Mã kết quả", "Lý do thất bại",
                "Số tiền", "Ngày tạo", "Ngày khách báo", "Ngày hoàn tất", "Ảnh chứng từ",
            ],
            payment_rows,
            {
                "A": 16, "B": 14, "C": 28, "D": 28, "E": 24, "F": 30, "G": 16,
                "H": 48, "I": 20, "J": 20, "K": 20, "L": 20, "M": 52,
            },
            currency_columns=(9,),
        )
        for row_index, payment in enumerate(payment_transactions, start=5):
            if payment.proof_image:
                proof_url = payment.proof_image.url
                if not proof_url.startswith(("http://", "https://", "//")):
                    proof_url = "/" + proof_url.lstrip("/")
                payment_sheet.cell(row=row_index, column=13).hyperlink = request.build_absolute_uri(proof_url)

        admin_sheet_names = {
            "coupon": "Mã giảm giá",
            "customercoupon": "Ưu đãi khách hàng",
            "loyaltypointtransaction": "Giao dịch điểm",
            "inventorymovement": "Lịch sử tồn kho",
            "useraddress": "Địa chỉ khách",
            "user": "Người dùng",
            "brand": "Hãng",
            "product": "Sản phẩm",
            "contactmessage": "Liên hệ",
            "productimage": "Ảnh sản phẩm",
            "review": "Đánh giá",
            "order": "Đơn hàng",
            "orderitem": "Chi tiết đơn",
        }
        sensitive_field_names = ("password", "token", "secret", "api_key", "credential")
        product_metric_headers = [
            "Số đã bán trong kỳ",
            "Điểm đánh giá trong kỳ",
            "Lượt đánh giá trong kỳ",
            "Ảnh tải lên trong kỳ",
        ]

        def is_sensitive_field(field):
            field_name = field.name.casefold()
            return any(sensitive_name in field_name for sensitive_name in sensitive_field_names)

        def export_field_value(record, field):
            if field.many_to_many:
                related_records = getattr(record, field.name).all()
                value = "; ".join(f"{related.pk}: {related}" for related in related_records)
            elif field.is_relation:
                related = getattr(record, field.name)
                value = f"{related.pk}: {related}" if related is not None else ""
            else:
                value = getattr(record, field.name)
                if field.choices:
                    value = getattr(record, f"get_{field.name}_display")()
                elif field.get_internal_type() in {"FileField", "ImageField"}:
                    value = value.name if value else ""
                elif isinstance(value, datetime) and timezone.is_aware(value):
                    value = timezone.localtime(value).replace(tzinfo=None)
                elif isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False, default=str)

            if isinstance(value, str):
                value = value[:32767]
                if value.lstrip().startswith(("=", "+", "-", "@")):
                    value = f"'{value}"
            return value

        for model in admin_export_models:
            fields = [
                field
                for field in list(model._meta.fields) + list(model._meta.many_to_many)
                if not is_sensitive_field(field)
            ]
            headers = []
            for field in fields:
                header = str(field.verbose_name)
                if header in headers:
                    header = f"{header} ({field.name})"
                headers.append(header)
            if model is Product:
                headers.extend(product_metric_headers)

            related_field_names = [
                field.name
                for field in fields
                if field.is_relation and (field.many_to_one or field.one_to_one)
            ]
            many_to_many_names = [field.name for field in fields if field.many_to_many]
            queryset = admin_export_queryset(model).order_by(model._meta.pk.name)
            if related_field_names:
                queryset = queryset.select_related(*related_field_names)
            if many_to_many_names:
                queryset = queryset.prefetch_related(*many_to_many_names)

            export_rows = []
            for record in queryset:
                row = tuple(export_field_value(record, field) for field in fields)
                if model is Product:
                    average_rating, review_count = review_stats.get(record.pk, (None, 0))
                    row += (
                        sales_stats.get(record.pk, 0),
                        round(float(average_rating), 1) if average_rating is not None else None,
                        review_count,
                        image_counts.get(record.pk, 0),
                    )
                export_rows.append(row)
            widths = {}
            for column_index, header in enumerate(headers, start=1):
                sample_lengths = [
                    len(str(row[column_index - 1]))
                    for row in export_rows[:50]
                    if row[column_index - 1] is not None
                ]
                widths[get_column_letter(column_index)] = min(
                    max(12, max([len(header), *sample_lengths], default=12) + 2),
                    48,
                )

            sheet_name = admin_sheet_names.get(
                model._meta.model_name,
                str(model._meta.verbose_name_plural)[:31],
            )
            has_created_at = any(
                field.name == "created_at" for field in model._meta.fields
            )
            if model is Product:
                sheet_subtitle = (
                    "Toàn bộ sản phẩm hiện có; chỉ số theo kỳ báo cáo "
                    f"{from_date:%d/%m/%Y} - {to_date:%d/%m/%Y}."
                )
            elif model in all_records_models:
                sheet_subtitle = (
                    f"Kỳ báo cáo: {from_date:%d/%m/%Y} - {to_date:%d/%m/%Y}; "
                    "toàn bộ bản ghi hiện có."
                )
            elif has_created_at:
                sheet_subtitle = (
                    f"Dữ liệu phát sinh từ {from_date:%d/%m/%Y} đến {to_date:%d/%m/%Y} "
                    f"của {model._meta.verbose_name_plural}."
                )
            else:
                sheet_subtitle = (
                    f"Kỳ báo cáo: {from_date:%d/%m/%Y} - {to_date:%d/%m/%Y}; "
                    f"danh mục hiện tại của {model._meta.verbose_name_plural}."
                )
            sheet = add_detail_sheet(
                sheet_name,
                sheet_subtitle,
                headers,
                export_rows,
                widths,
            )
            for row_index in range(5, sheet.max_row + 1):
                has_long_text = False
                for column_index in range(1, len(headers) + 1):
                    cell = sheet.cell(row=row_index, column=column_index)
                    if isinstance(cell.value, str) and len(cell.value) > 40:
                        cell.alignment = Alignment(vertical="top", wrap_text=True)
                        has_long_text = True
                if has_long_text:
                    sheet.row_dimensions[row_index].height = 30

            for column_index, field in enumerate(fields, start=1):
                internal_type = field.get_internal_type()
                if internal_type == "DateTimeField":
                    number_format = "dd/mm/yyyy hh:mm"
                elif internal_type == "DateField":
                    number_format = "dd/mm/yyyy"
                elif internal_type == "TimeField":
                    number_format = "hh:mm:ss"
                elif internal_type in {"DecimalField", "FloatField"}:
                    money_field = any(
                        keyword in field.name.casefold()
                        for keyword in ("price", "amount", "cost", "balance", "revenue", "subtotal")
                    )
                    number_format = '#,##0.## "₫"' if money_field else "#,##0.##"
                else:
                    continue
                for row_index in range(5, sheet.max_row + 1):
                    sheet.cell(row=row_index, column=column_index).number_format = number_format

        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        filename_from_date = from_date.strftime("%d-%m-%Y")
        filename_to_date = to_date.strftime("%d-%m-%Y")
        response["Content-Disposition"] = (
            f'attachment; filename="bao-cao-thong-ke-{filename_from_date}-to-{filename_to_date}.xlsx"'
        )
        workbook.save(response)
        return response

    def index(self, request, extra_context=None):
        extra_context = extra_context or {}
        today = timezone.localdate()
        total_products = Product.objects.count()
        total_users = User.objects.count()
        selected_date_str = request.GET.get("stats_date", today.isoformat())
        selected_mode = request.GET.get("mode", "completed_revenue")
        if selected_mode == "revenue":
            selected_mode = "completed_revenue"
        selected_time_unit = request.GET.get("time_unit", "day")
        if selected_time_unit not in {"day", "week", "month"}:
            selected_time_unit = "day"
        stats_scope = request.GET.get("stats_scope", "quick")
        if stats_scope not in {"quick", "custom"}:
            stats_scope = "quick"

        try:
            selected_date = datetime.strptime(selected_date_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            selected_date = today
            selected_date_str = today.isoformat()

        # Date range filtering
        from_date_str = request.GET.get("from_date", today.isoformat())
        to_date_str = request.GET.get("to_date", today.isoformat())
        
        try:
            from_date = datetime.strptime(from_date_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            from_date = today
            from_date_str = today.isoformat()
        
        try:
            to_date = datetime.strptime(to_date_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            to_date = today
            to_date_str = today.isoformat()

        # Ensure from_date <= to_date
        if from_date > to_date:
            from_date, to_date = to_date, from_date
            from_date_str = from_date.isoformat()
            to_date_str = to_date.isoformat()

        if stats_scope == "quick":
            to_date = today
            if selected_time_unit == "week":
                from_date = today - timedelta(days=7)
            elif selected_time_unit == "month":
                previous_month_end = today.replace(day=1) - timedelta(days=1)
                from_date = previous_month_end.replace(day=min(today.day, previous_month_end.day))
            else:
                from_date = today
            from_date_str = from_date.isoformat()
            to_date_str = to_date.isoformat()
            selected_date = today
            selected_date_str = today.isoformat()

        range_start = timezone.make_aware(datetime.combine(from_date, time.min))
        range_end = timezone.make_aware(datetime.combine(to_date + timedelta(days=1), time.min))
        # Calculate range statistics
        completed_orders_range = Order.objects.filter(
            status="completed",
            created_at__gte=range_start,
            created_at__lt=range_end,
        )
        range_revenue = completed_orders_range.aggregate(total=Sum("total_amount"))["total"] or 0
        range_orders = completed_orders_range.count()
        range_products_sold = (
            OrderItem.objects.filter(
                order__status="completed",
                order__created_at__gte=range_start,
                order__created_at__lt=range_end,
            )
            .aggregate(total=Sum("quantity"))["total"]
            or 0
        )
        range_new_products = Product.objects.filter(
            created_at__gte=range_start,
            created_at__lt=range_end,
        ).count()
        category_sales_counts = {}
        for item in OrderItem.objects.filter(
            order__status="completed",
            order__created_at__gte=range_start,
            order__created_at__lt=range_end,
        ).values("product__category").annotate(quantity=Sum("quantity")):
            category = item["product__category"] or "other"
            category_sales_counts[category] = category_sales_counts.get(category, 0) + item["quantity"]
        category_sales = [
            {
                "label": "Phụ kiện di động" if key == "accessory" else label,
                "value": category_sales_counts.get(key, 0),
            }
            for key, label in CATEGORY_CHOICES
        ]

        def period_start(value):
            if selected_time_unit == "week":
                elapsed_days = (value - from_date).days
                return from_date + timedelta(days=(elapsed_days // 7) * 7)
            if selected_time_unit == "month":
                return value.replace(day=1)
            return value

        revenue_by_period = {}
        revenue_by_day = {}
        for created_at, amount in completed_orders_range.values_list("created_at", "total_amount").iterator(
            chunk_size=2000
        ):
            created_date = timezone.localtime(created_at).date()
            key = period_start(created_date)
            period_data = revenue_by_period.setdefault(key, {"revenue": 0, "orders": 0})
            period_data["revenue"] += amount
            period_data["orders"] += 1
            day_data = revenue_by_day.setdefault(created_date, {"revenue": 0, "orders": 0})
            day_data["revenue"] += amount
            day_data["orders"] += 1

        products_sold_by_period = {}
        for created_at, quantity in OrderItem.objects.filter(
                order__status="completed",
                order__created_at__gte=range_start,
                order__created_at__lt=range_end,
            ).values_list("order__created_at", "quantity").iterator(chunk_size=2000):
            key = period_start(timezone.localtime(created_at).date())
            products_sold_by_period[key] = products_sold_by_period.get(key, 0) + quantity

        users_by_period = {}
        for created_at in User.objects.filter(
            created_at__gte=range_start,
            created_at__lt=range_end,
        ).values_list("created_at", flat=True).iterator(chunk_size=2000):
            key = period_start(timezone.localtime(created_at).date())
            users_by_period[key] = users_by_period.get(key, 0) + 1

        products_by_period = {}
        for created_at in Product.objects.filter(
            created_at__gte=range_start,
            created_at__lt=range_end,
        ).values_list("created_at", flat=True).iterator(chunk_size=2000):
            key = period_start(timezone.localtime(created_at).date())
            products_by_period[key] = products_by_period.get(key, 0) + 1

        period_stats = []
        current_period = period_start(from_date)
        last_period = period_start(to_date)
        while current_period <= last_period:
            if selected_time_unit == "day":
                next_period = current_period + timedelta(days=1)
                period_label = current_period.strftime("%d/%m/%Y")
            elif selected_time_unit == "week":
                period_end = current_period + timedelta(days=6)
                next_period = current_period + timedelta(days=7)
                period_label = (
                    f"{max(current_period, from_date).strftime('%d/%m/%Y')} - "
                    f"{min(period_end, to_date).strftime('%d/%m/%Y')}"
                )
            else:
                next_period = (current_period.replace(day=28) + timedelta(days=4)).replace(day=1)
                period_label = current_period.strftime("Tháng %m/%Y")

            order_data = revenue_by_period.get(current_period, {})
            period_stats.append({
                "date": current_period.isoformat(),
                "label": period_label,
                "revenue": int(order_data.get("revenue") or 0),
                "orders": order_data.get("orders", 0),
                "products_sold": products_sold_by_period.get(current_period, 0) or 0,
                "new_users": users_by_period.get(current_period, 0),
                "new_products": products_by_period.get(current_period, 0),
            })
            current_period = next_period

        selected_day_start = timezone.make_aware(datetime.combine(selected_date, time.min))
        selected_day_end = timezone.make_aware(datetime.combine(selected_date + timedelta(days=1), time.min))
        completed_orders_today = Order.objects.filter(
            status="completed",
            created_at__gte=selected_day_start,
            created_at__lt=selected_day_end,
        )
        today_revenue = completed_orders_today.aggregate(total=Sum("total_amount"))["total"] or 0
        today_orders = completed_orders_today.count()

        target_revenue = 50000000
        # Tính revenue_percent dựa trên ngày hiện tại
        today_revenue_percent = int(min(100, (today_revenue / target_revenue * 100) if target_revenue else 0))
        today_revenue_status = "success" if today_revenue_percent >= 80 else "warning" if today_revenue_percent >= 50 else "danger"
        
        revenue_percent = int(min(100, (range_revenue / target_revenue * 100) if target_revenue else 0))
        revenue_status = "success" if revenue_percent >= 80 else "warning" if revenue_percent >= 50 else "danger"

        period_days = (to_date - from_date).days + 1
        previous_period_start = from_date - timedelta(days=period_days)
        previous_period_start_datetime = timezone.make_aware(
            datetime.combine(previous_period_start, time.min)
        )
        previous_period_revenue = Order.objects.filter(
            status="completed",
            created_at__gte=previous_period_start_datetime,
            created_at__lt=range_start,
        ).aggregate(total=Sum("total_amount"))["total"] or 0
        if previous_period_revenue > 0:
            revenue_change_percent = ((range_revenue - previous_period_revenue) / previous_period_revenue) * 100
        else:
            revenue_change_percent = 100 if range_revenue > 0 else 0

        # Tính doanh thu từng ngày trong khoảng
        category_labels = {key: label for key, label in CATEGORY_CHOICES}
        daily_product_breakdown = {}
        for created_at, quantity, category in OrderItem.objects.filter(
            order__status="completed",
            order__created_at__gte=range_start,
            order__created_at__lt=range_end,
        ).values_list(
            "order__created_at",
            "quantity",
            "product__category",
        ).iterator(chunk_size=2000):
            created_date = timezone.localtime(created_at).date()
            day_breakdown = daily_product_breakdown.setdefault(
                created_date,
                {"categories": {}},
            )
            category_label = category_labels.get(category, category_labels.get("other", "Khác"))
            day_breakdown["categories"][category_label] = (
                day_breakdown["categories"].get(category_label, 0) + quantity
            )

        daily_revenue_data = {}
        current_date = from_date
        while current_date <= to_date:
            day_data = revenue_by_day.get(current_date, {})
            product_breakdown = daily_product_breakdown.get(
                current_date,
                {"categories": {}},
            )
            daily_revenue_data[current_date.isoformat()] = {
                "date": current_date.strftime("%d/%m/%Y"),
                "revenue": int(day_data.get("revenue") or 0),
                "orders": day_data.get("orders", 0),
                "categories": [
                    {"label": label, "quantity": quantity}
                    for label, quantity in sorted(product_breakdown["categories"].items())
                ],
            }
            current_date += timedelta(days=1)

        category_colors = {
            "smartphone": "#EF4444",
            "laptop": "#22C55E",
            "tablet": "#3B82F6",
            "accessory": "#F59E0B",
            "other": "#8B5CF6",
        }

        category_order = ["laptop", "smartphone", "tablet", "accessory", "other"]
        category_counts = {item["category"]: item["count"] for item in Product.objects.values("category").annotate(count=Count("id"))}
        product_categories = []
        for key in category_order:
            count = category_counts.get(key, 0)
            if count <= 0:
                continue
            product_categories.append({
                "key": key,
                "label": category_labels.get(key, key),
                "count": count,
                "percent": round(count * 100 / total_products, 1) if total_products else 0,
                "color": category_colors.get(key, "#9CA3AF"),
            })
        range_product_category_counts = {
            item["category"]: item["count"]
            for item in Product.objects.filter(
                created_at__gte=range_start,
                created_at__lt=range_end,
            )
            .values("category")
            .annotate(count=Count("id"))
        }
        range_product_categories = [
            {
                "key": key,
                "label": category_labels.get(key, key),
                "count": range_product_category_counts.get(key, 0),
                "percent": round(
                    range_product_category_counts.get(key, 0) * 100 / range_new_products,
                    1,
                ) if range_new_products else 0,
                "color": category_colors.get(key, "#9CA3AF"),
            }
            for key in category_order
        ]

        top_rated_products = list(
            Product.objects.annotate(
                average_rating=Avg("reviews__rating"),
                review_count=Count("reviews"),
            )
            .filter(review_count__gt=0)
            .order_by("-average_rating", "-review_count", "name")[:5]
        )
        for product in top_rated_products:
            product.rating_percent = round(float(product.average_rating) * 20)
        rating_counts = {
            item["rating"]: item["count"]
            for item in Review.objects.values("rating").annotate(count=Count("id"))
        }
        total_review_count = sum(rating_counts.values())
        rating_distribution = [
            {
                "rating": rating,
                "count": rating_counts.get(rating, 0),
                "percent": round(rating_counts.get(rating, 0) * 100 / total_review_count)
                if total_review_count
                else 0,
            }
            for rating in range(5, 0, -1)
        ]
        product_performance_ai = get_product_performance_recommendations(rating_counts)
        best_selling_products = list(
            Product.objects.filter(orderitem__order__status="completed")
            .annotate(units_sold=Sum("orderitem__quantity"))
            .order_by("-units_sold", "name")[:5]
        )
        max_units_sold = max(
            (product.units_sold for product in best_selling_products),
            default=0,
        )
        for product in best_selling_products:
            product.sales_percent = round(product.units_sold * 100 / max_units_sold) if max_units_sold else 0

        order_target = 20

        order_percent = int(min(100, (range_orders / order_target * 100) if order_target else 0))

        new_users_in_range = sum(period["new_users"] for period in period_stats)
        chart_data = {
            "period_stats": period_stats,
            "selected_time_unit": selected_time_unit,
            "revenue": {
                "title": "Doanh thu",
                "subtitle": f"Doanh thu theo thời gian đã chọn",
                "segments": [
                    {
                        "label": "Đã hoàn thành",
                        "value": today_revenue_percent,
                        "color": today_revenue_status == "success" and "#22C55E" or today_revenue_status == "warning" and "#F59E0B" or "#EF4444",
                        "count": today_orders,
                    },
                    {
                        "label": "Còn lại đến mục tiêu",
                        "value": max(0, 100 - today_revenue_percent),
                        "color": "#E5E7EB",
                    },
                ],
                "center": {
                    "value": f"{int(today_revenue):,d} đ",
                    "label": f"{today_orders} đơn hoàn thành",
                    "note": "Mục tiêu: 50.000.000 đ",
                    "status": today_revenue_status,
                },
            },
            "orders": {
                "title": "Số đơn hoàn thành",
                "subtitle": f"Mức độ hoàn thành mục tiêu từ {from_date.strftime('%d/%m/%Y')} đến {to_date.strftime('%d/%m/%Y')}",
                "target": order_target,
                "segments": [
                    {
                        "label": "Hoàn thành",
                        "value": order_percent,
                        "color": "#3B82F6",
                        "count": range_orders,
                    },
                    {
                        "label": "Còn lại đến mục tiêu",
                        "value": max(0, 100 - order_percent),
                        "color": "#E5E7EB",
                    },
                ],
                "center": {
                    "value": str(range_orders),
                    "label": "Đơn hoàn thành",
                    "note": f"Mục tiêu: {order_target} đơn",
                },
            },
            "phones": {
                "title": "Số sản phẩm bán",
                "subtitle": f"Số lượng sản phẩm bán theo danh mục từ {from_date.strftime('%d/%m/%Y')} đến {to_date.strftime('%d/%m/%Y')}",
                "categories": category_sales,
                "total": int(range_products_sold),
            },
            "users": {
                "title": "Người dùng",
                "subtitle": "Cơ cấu tài khoản mới và tài khoản hiện có",
                "segments": [
                    {
                        "label": "Đăng ký trong khoảng thời gian",
                        "value": new_users_in_range,
                        "color": "#3B82F6",
                        "count": new_users_in_range,
                    },
                    {
                        "label": "Tài khoản hiện có trước đó",
                        "value": max(0, total_users - new_users_in_range),
                        "color": "#A855F7",
                        "count": max(0, total_users - new_users_in_range),
                    },
                ],
                "center": {
                    "value": str(total_users),
                    "label": "Tài khoản đã đăng ký",
                    "note": "",
                },
            },
            "products": {
                "title": "Sản phẩm mới trong kỳ",
                "subtitle": f"Sản phẩm được tạo từ {from_date.strftime('%d/%m/%Y')} đến {to_date.strftime('%d/%m/%Y')}",
                "categories": [
                    {
                        "label": label,
                        "value": range_product_category_counts.get(key, 0),
                        "color": category_colors.get(key, "#9CA3AF"),
                    }
                    for key, label in CATEGORY_CHOICES
                ],
                "segments": [
                    {
                        "label": item["label"],
                        "value": item["percent"],
                        "color": item["color"],
                        "count": item["count"],
                    }
                    for item in range_product_categories
                ],
                "center": {
                    "value": str(range_new_products),
                    "label": "Sản phẩm mới",
                    "note": "",
                },
            },
            "completed_revenue": {
                "title": "Doanh thu đơn hoàn thành",
                "subtitle": f"Tổng doanh thu đơn hoàn thành từ {from_date.strftime('%d/%m/%Y')} đến {to_date.strftime('%d/%m/%Y')}",
                "segments": [
                    {
                        "label": "Doanh thu hoàn thành",
                        "value": 100,
                        "color": "#22C55E",
                        "count": range_orders,
                    },
                ],
                "center": {
                    "value": f"{int(range_revenue):,d} đ",
                    "label": f"{range_orders} đơn hoàn thành",
                    "note": f"Từ {from_date.strftime('%d/%m/%Y')} đến {to_date.strftime('%d/%m/%Y')}",
                },
                "daily_breakdown": daily_revenue_data,
            },
        }

        kpi_data = {
            "today_revenue": int(range_revenue),
            "today_revenue_display": f"{int(range_revenue):,d} đ",
            "today_orders": range_orders,
            "today_products_sold": int(range_products_sold),
            "range_new_products": range_new_products,
            "revenue_change_percent": round(revenue_change_percent, 1),
            "revenue_change_type": "increase" if revenue_change_percent > 0 else "decrease" if revenue_change_percent < 0 else "neutral",
            "revenue_status": revenue_status,
        }

        extra_context.update({
            "kpi_data": kpi_data,
            "chart_data_json": json.dumps(chart_data),
            "total_products": total_products,
            "total_users": total_users,
            "from_date_str": from_date_str,
            "to_date_str": to_date_str,
            "selected_date_str": selected_date_str,
            "from_date_display": from_date.strftime('%d/%m/%Y'),
            "to_date_display": to_date.strftime('%d/%m/%Y'),
            "selected_mode": selected_mode,
            "selected_time_unit": selected_time_unit,
            "selected_stats_scope": stats_scope,
            "period_stats": period_stats,
            "product_categories": product_categories,
            "top_rated_products": top_rated_products,
            "rating_distribution": rating_distribution,
            "total_review_count": total_review_count,
            "product_performance_ai": product_performance_ai,
            "best_selling_products": best_selling_products,
            "inventory_low_stock_count": Product.objects.filter(
                stock_quantity__gt=0,
                stock_quantity__lte=F("low_stock_threshold"),
            ).count(),
            "inventory_out_of_stock_count": Product.objects.filter(stock_quantity=0).count(),
        })
        return super().index(request, extra_context=extra_context)


admin_site = HuyPhatAdminSite(name="admin")


@admin.register(Coupon, site=admin_site)
class CouponAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Thông tin mã giảm giá", {
            "fields": ("code", "title", "description"),
            "description": "Thông tin nhận diện và nội dung hiển thị của mã giảm giá.",
            "classes": ("coupon-section", "coupon-section--details"),
        }),
        ("Voucher gợi ý sản phẩm", {
            "fields": ("is_recommendation_voucher", "recommendation_product"),
            "description": "Bật tùy chọn để gắn voucher với một sản phẩm cụ thể.",
            "classes": ("coupon-section", "coupon-section--recommendation"),
        }),
        ("Thiết lập giảm giá và giới hạn", {
            "fields": (
                "discount_type",
                "discount_value",
                "maximum_discount_amount",
                "minimum_order_amount",
                "applicable_category",
                "usage_limit",
                "points_cost",
                "exchange_limit",
                "max_exchange_per_user",
            ),
            "description": "Cấu hình mức ưu đãi, điều kiện áp dụng và giới hạn sử dụng/đổi mã.",
            "classes": ("coupon-section", "coupon-section--discount"),
        }),
        ("Thời gian áp dụng", {
            "fields": ("starts_at", "ends_at"),
            "classes": ("coupon-section", "coupon-section--schedule"),
        }),
        ("Trạng thái và thống kê", {
            "fields": ("is_active", "uses_count", "exchanged_count", "created_at"),
            "classes": ("coupon-section", "coupon-section--status"),
        }),
    )
    list_display = (
        "code",
        "title",
        "is_recommendation_voucher",
        "recommendation_product",
        "discount_type",
        "discount_value",
        "applicable_category",
        "points_cost",
        "exchanged_count",
        "exchange_limit",
        "max_exchange_per_user",
        "minimum_order_amount",
        "uses_count",
        "usage_limit",
        "is_active",
        "ends_at",
    )
    list_filter = (
        "is_active",
        "is_recommendation_voucher",
        "discount_type",
        "starts_at",
        "ends_at",
    )
    search_fields = ("code", "title", "description", "recommendation_product__name")
    readonly_fields = ("uses_count", "exchanged_count", "created_at")
    list_per_page = 50

    class Media:
        js = ("js/coupon_admin_form.js",)


@admin.register(CustomerCoupon, site=admin_site)
class CustomerCouponAdmin(admin.ModelAdmin):
    list_display = ("user", "coupon", "recommendation_product", "status", "expires_at", "created_at")
    list_filter = ("status", "coupon")
    search_fields = ("user__name", "user__email", "coupon__code")
    list_select_related = ("user", "coupon")
    readonly_fields = (
        "user",
        "coupon",
        "recommendation_product",
        "status",
        "expires_at",
        "created_at",
    )
    list_per_page = 50

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LoyaltyPointTransaction, site=admin_site)
class LoyaltyPointTransactionAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "user",
        "order",
        "customer_coupon",
        "transaction_type",
        "points",
        "qualifying_amount",
    )
    search_fields = (
        "user__name",
        "user__email",
        "order__id",
        "customer_coupon__coupon__code",
    )
    list_select_related = ("user", "order", "customer_coupon__coupon")
    readonly_fields = (
        "user",
        "order",
        "customer_coupon",
        "points",
        "qualifying_amount",
        "created_at",
    )
    list_per_page = 50

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(InventoryMovement, site=admin_site)
class InventoryMovementAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "product",
        "movement_type",
        "quantity_change_display",
        "stock_after",
        "order",
        "created_by",
        "reason",
    )
    list_filter = ("movement_type",)
    list_display_links = None
    search_fields = ("product__name", "reason", "order__id")
    list_select_related = ("product", "order", "created_by")
    list_per_page = 50

    @admin.display(description="Thay đổi")
    def quantity_change_display(self, obj):
        color = "#15803d" if obj.quantity_change > 0 else "#b91c1c"
        return format_html(
            '<strong style="color:{};">{}</strong>',
            color,
            f"{obj.quantity_change:+d}",
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(UserAddress, site=admin_site)
class UserAddressAdmin(admin.ModelAdmin):
    list_display = ("user", "label_display", "address_preview", "default_status_display", "created_at")
    list_filter = ("is_default", "created_at")
    search_fields = ("user__name", "user__email", "label", "address")
    list_select_related = ("user",)
    readonly_fields = ("created_at",)
    list_per_page = 25

    @admin.display(description="Tên địa chỉ", ordering="label")
    def label_display(self, obj):
        return obj.label or "Địa chỉ"

    @admin.display(description="Địa chỉ")
    def address_preview(self, obj):
        address = obj.address if len(obj.address) <= 120 else f"{obj.address[:117]}..."
        return format_html('<span class="saved-address-preview">{}</span>', address)

    @admin.display(description="Địa chỉ mặc định", ordering="is_default")
    def default_status_display(self, obj):
        status_class = "default" if obj.is_default else "other"
        label = "Mặc định" if obj.is_default else "Địa chỉ phụ"
        return format_html(
            '<span class="saved-address-status saved-address-status--{}">{}</span>',
            status_class,
            label,
        )


class UserAdminForm(forms.ModelForm):
    password = forms.CharField(
        widget=forms.TextInput(attrs={"type": "text"}),
        required=False,
        label="Mật khẩu",
        help_text="Nhập mật khẩu mới cho người dùng hoặc để trống để giữ nguyên.",
    )

    class Meta:
        model = User
        fields = "__all__"

    def clean_password(self):
        password = self.cleaned_data.get('password')
        if self.instance and self.instance.pk and password == '':
            return self.instance.password
        return password


@admin.register(User, site=admin_site)
class UserAdmin(admin.ModelAdmin):
    form = UserAdminForm
    list_display = ("id", "name", "email", "phone", "role_display", "created_at_formatted")
    list_display_links = ("id", "name")
    search_fields = ("email", "name", "phone")
    list_filter = ("role", "created_at")
    readonly_fields = ("created_at", "formatted_created_at")
    list_per_page = 25

    def has_add_permission(self, request):
        return False

    fieldsets = (
        ("Th\u00f4ng tin c\u01a1 b\u1ea3n", {
            "fields": ("name", "email", "password", "phone"),
            "description": "Nh\u1eadp th\u00f4ng tin li\u00ean h\u1ec7 c\u1ee7a ng\u01b0\u1eddi d\u00f9ng.",
        }),
        ("Vai tr\u00f2 v\u00e0 ph\u00e2n quy\u1ec1n", {
            "fields": ("role",),
        }),
        ("Th\u00f4ng tin h\u1ec7 th\u1ed1ng", {
            "fields": ("created_at", "formatted_created_at"),
            "classes": ("collapse",),
            "description": "Th\u00f4ng tin \u0111\u01b0\u1ee3c h\u1ec7 th\u1ed1ng t\u1ef1 \u0111\u1ed9ng ghi nh\u1eadn.",
        }),
    )

    def created_at_formatted(self, obj):
        return obj.created_at.strftime("%d/%m/%Y %H:%M") if obj.created_at else "-"
    created_at_formatted.short_description = "Ng\u00e0y t\u1ea1o"

    @admin.display(description="Vai trò", ordering="role")
    def role_display(self, obj):
        role_class = "admin" if obj.role.lower() in {"admin", "staff"} else "customer"
        role_label = "Quản trị viên" if role_class == "admin" else obj.role or "Khách hàng"
        return format_html(
            '<span class="user-role-badge user-role-badge--{}">{}</span>',
            role_class,
            role_label,
        )

    def formatted_created_at(self, obj):
        return obj.created_at.strftime("%d/%m/%Y %H:%M:%S") if obj.created_at else "-"
    formatted_created_at.short_description = "Ng\u00e0y t\u1ea1o chi ti\u1ebft"
    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        if change:
            context['show_save_and_continue'] = False
        return super().render_change_form(request, context, add, change, form_url, obj)

    def change_view(self, request, object_id, form_url='', extra_context=None):
        extra_context = extra_context or {}
        extra_context['title'] = "Thay đổi thông tin người dùng"
        return super().change_view(request, object_id, form_url, extra_context=extra_context)

class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1
    fields = ("image", "created_at")
    readonly_fields = ("created_at",)
    can_delete = True
    verbose_name = "Ảnh sản phẩm"
    verbose_name_plural = "Ảnh sản phẩm"


class BrandAdminForm(forms.ModelForm):
    categories = forms.MultipleChoiceField(
        choices=CATEGORY_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Danh mục",
        help_text="Chọn danh mục mà hãng này thuộc.",
    )

    class Meta:
        model = Brand
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields['categories'].initial = self.instance.get_category_list()

    def clean_categories(self):
        categories = self.cleaned_data.get('categories', [])
        return ",".join(categories)


@admin.register(Brand, site=admin_site)
class BrandAdmin(admin.ModelAdmin):
    form = BrandAdminForm
    save_on_top = False
    save_as = False
    list_display = ("name", "categories_display", "product_count_display")
    search_fields = ("name",)
    ordering = ("name",)
    list_per_page = 25
    fieldsets = (
        ("Thông tin hãng", {
            "fields": ("name", "categories"),
            "description": "Quản lý tên hãng và danh mục tương ứng.",
        }),
    )

    @admin.display(description="Danh mục", ordering="categories")
    def categories_display(self, obj):
        labels = dict(CATEGORY_CHOICES)
        categories = obj.get_category_list()
        if not categories:
            return format_html('<span class="brand-category-empty">Chưa phân loại</span>')
        return format_html_join(
            "",
            '<span class="brand-category-chip">{}</span>',
            ((labels.get(category, category),) for category in categories),
        )

    @admin.display(description="Sản phẩm", ordering="product_count")
    def product_count_display(self, obj):
        count = obj.product_count or 0
        return format_html(
            '<span class="brand-product-count">'
            '<strong>{}</strong><span>{}</span></span>',
            count,
            "sản phẩm" if count else "chưa có sản phẩm",
        )

    def changelist_view(self, request, extra_context=None):
        response = super().changelist_view(request, extra_context=extra_context)
        changelist = getattr(response, "context_data", {}).get("cl")
        if changelist is not None:
            product_counts = dict(
                Product.objects.values("brand")
                .annotate(total=Count("pk"))
                .values_list("brand", "total")
            )
            for brand in changelist.result_list:
                brand.product_count = product_counts.get(brand.name, 0)
        return response

    def get_categories_display(self, obj):
        return obj.get_categories_display()
    get_categories_display.short_description = "Danh mục"

    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        if add or change:
            context['show_save_and_continue'] = False
            context['show_save_and_add_another'] = False
            context['show_save_as_new'] = False
        return super().render_change_form(request, context, add, change, form_url, obj)


class ProductAdminForm(forms.ModelForm):
    brand = forms.ChoiceField(
        required=False,
        label="Hãng",
        widget=forms.Select(attrs={"class": "vSelect"}),
        help_text="Chọn hãng đã được thiết lập theo danh mục.",
    )

    class Meta:
        model = Product
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        category_value = None
        if self.data.get('category'):
            category_value = self.data.get('category')
        elif self.initial.get('category'):
            category_value = self.initial.get('category')
        elif self.instance and self.instance.pk:
            category_value = self.instance.category
        else:
            category_value = Product._meta.get_field('category').default

        brand_qs = Brand.objects.order_by('name')
        brands_by_category = {
            category: [brand.name for brand in brand_qs if category in brand.get_category_list()]
            for category, _ in CATEGORY_CHOICES
        }

        self.fields['brand'].widget.attrs['data-brand-options'] = json.dumps(
            brands_by_category, ensure_ascii=False
        )

        selected_brand = self.data.get('brand') or self.initial.get('brand') or (
            self.instance.brand if self.instance and self.instance.pk else ''
        )
        brand_choices = brands_by_category.get(category_value, [])
        choices = [('', '--- Chọn hãng ---')] + [(brand, brand) for brand in brand_choices]

        if selected_brand and selected_brand not in brand_choices:
            choices.append((selected_brand, selected_brand))

        self.fields['brand'].choices = choices
        self.fields['brand'].initial = selected_brand


class StockStatusFilter(admin.SimpleListFilter):
    title = "tình trạng tồn kho"
    parameter_name = "stock_status"

    def lookups(self, request, model_admin):
        return (
            ("out", "Hết hàng"),
            ("low", "Sắp hết"),
            ("available", "Còn hàng"),
        )

    def queryset(self, request, queryset):
        if self.value() == "out":
            return queryset.filter(stock_quantity=0)
        if self.value() == "low":
            return queryset.filter(
                stock_quantity__gt=0,
                stock_quantity__lte=F("low_stock_threshold"),
            )
        if self.value() == "available":
            return queryset.filter(stock_quantity__gt=F("low_stock_threshold"))
        return queryset


@admin.register(Product, site=admin_site)
class ProductAdmin(admin.ModelAdmin):
    form = ProductAdminForm
    save_on_top = False
    save_as = False

    list_display = (
        "id",
        "name",
        "brand",
        "category_display",
        "price_display",
        "original_price_display",
        "discount_display",
        "stock_quantity",
        "stock_status_display",
        "review_count",
        "average_rating",
        "created_at_formatted",
    )
    list_display_links = ("id", "name")
    search_fields = ("name", "brand", "category", "description")
    list_filter = ("category", "brand", StockStatusFilter, "created_at")
    readonly_fields = (
        "stock_quantity",
        "created_at",
        "updated_at",
        "formatted_created_at",
        "formatted_updated_at",
        "review_count",
        "average_rating",
        "rating_distribution",
    )
    inlines = [ProductImageInline]
    actions = ("mark_as_featured",)
    list_per_page = 20

    fieldsets = (
        ("Th\u00f4ng tin s\u1ea3n ph\u1ea9m", {
            "fields": ("name", "category", "brand", "description"),
            "description": "Nh\u1eadp t\u00ean, danh m\u1ee5c v\u00e0 m\u00f4 t\u1ea3 s\u1ea3n ph\u1ea9m.",
        }),
        ("Gi\u00e1 b\u00e1n v\u00e0 khuy\u1ebfn m\u00e3i", {
            "fields": ("price", "original_price", "discount_percent"),
            "description": "C\u1ea5u h\u00ecnh gi\u00e1 b\u00e1n, gi\u00e1 g\u1ed1c v\u00e0 ph\u1ea7n tr\u0103m gi\u1ea3m gi\u00e1.",
        }),
        ("Qu\u1ea3n l\u00fd t\u1ed3n kho", {
            "fields": ("stock_quantity", "low_stock_threshold"),
            "description": "Điều chỉnh số lượng tại trang Quản lý tồn kho để lưu đầy đủ lịch sử nhập, xuất và kiểm kê.",
        }),
        ("\u1ea2nh ch\u00ednh", {
            "fields": ("image",),
        }),
        ("Th\u00f4ng tin h\u1ec7 th\u1ed1ng", {
            "fields": ("created_at", "formatted_created_at", "updated_at", "formatted_updated_at"),
            "classes": ("collapse",),
            "description": "Th\u00f4ng tin th\u1eddi gian \u0111\u01b0\u1ee3c h\u1ec7 th\u1ed1ng t\u1ef1 \u0111\u1ed9ng qu\u1ea3n l\u00fd.",
        }),
    )

    def price_display(self, obj):
        value = f"{obj.price:,.0f} đ" if obj.price else "-"
        return format_html('<span class="product-price">{}</span>', value)
    price_display.short_description = "Giá bán"

    def original_price_display(self, obj):
        value = f"{obj.original_price:,.0f} đ" if obj.original_price else "-"
        return format_html('<span class="product-original-price">{}</span>', value)
    original_price_display.short_description = "Giá gốc"

    def discount_display(self, obj):
        discount = obj.discount_percent or 0
        badge_class = "active" if discount > 0 else "none"
        return format_html(
            '<span class="product-discount product-discount--{}">{}%</span>',
            badge_class,
            discount,
        )
    discount_display.short_description = "Chiết khấu"

    @admin.display(description="Tồn kho", ordering="stock_quantity")
    def stock_status_display(self, obj):
        if obj.stock_quantity == 0:
            label, color, background = "Hết hàng", "#991b1b", "#fee2e2"
        elif obj.is_low_stock:
            label, color, background = "Sắp hết", "#92400e", "#fef3c7"
        else:
            label, color, background = "Còn hàng", "#166534", "#dcfce7"
        return format_html(
            '<span style="display:inline-block;padding:4px 9px;border-radius:999px;'
            'font-weight:700;color:{};background:{};">{}</span>',
            color,
            background,
            label,
        )

    @admin.display(description="Danh mục", ordering="category")
    def category_display(self, obj):
        labels = dict(CATEGORY_CHOICES)
        return format_html(
            '<span class="product-category-chip">{}</span>',
            labels.get(obj.category, obj.category),
        )

    def created_at_formatted(self, obj):
        return obj.created_at.strftime("%d/%m/%Y %H:%M") if obj.created_at else "-"
    created_at_formatted.short_description = "Ng\u00e0y t\u1ea1o"

    def formatted_created_at(self, obj):
        return obj.created_at.strftime("%d/%m/%Y %H:%M:%S") if obj.created_at else "-"
    formatted_created_at.short_description = "Ng\u00e0y t\u1ea1o chi ti\u1ebft"

    def formatted_updated_at(self, obj):
        return obj.updated_at.strftime("%d/%m/%Y %H:%M:%S") if obj.updated_at else "-"
    formatted_updated_at.short_description = "Ng\u00e0y c\u1eadp nh\u1eadt chi ti\u1ebft"

    def mark_as_featured(self, request, queryset):
        count = queryset.update(discount_percent=50)
        self.message_user(request, f"\u0110\u00e3 c\u1eadp nh\u1eadt {count} s\u1ea3n ph\u1ea9m th\u00e0nh m\u1ee9c gi\u1ea3m 50%.")
    mark_as_featured.short_description = "\u0110\u00e1nh d\u1ea5u n\u1ed5i b\u1eadt (gi\u1ea3m 50 ph\u1ea7n tr\u0103m)"

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            review_count=Count("reviews"),
            average_rating=Avg("reviews__rating"),
        )

    def review_count(self, obj):
        return format_html(
            '<span class="product-review-count">{}</span>',
            obj.review_count or 0,
        )
    review_count.short_description = "Số đánh giá"

    def average_rating(self, obj):
        if obj.average_rating is not None:
            return format_html(
                '<span class="product-rating">★ {}</span>',
                f"{obj.average_rating:.2f}",
            )
        return format_html('<span class="product-rating-empty">{}</span>', "Chưa có")
    average_rating.short_description = "Điểm trung bình"

    def rating_distribution(self, obj):
        ratings = Review.objects.filter(product=obj).values("rating").annotate(count=Count("id"))
        counts = {item["rating"]: item["count"] for item in ratings}
        bars = []
        for star in range(5, 0, -1):
            count = counts.get(star, 0)
            bars.append(f"{star} sao: {count}")
        return "\n".join(bars)
    rating_distribution.short_description = "Phân bố điểm"

    def save_model(self, request, obj, form, change):
        """Automatically calculate selling price based on original price and discount"""
        if obj.original_price and obj.discount_percent >= 0:
            # Calculate: price = original_price * (100 - discount%) / 100
            obj.price = obj.original_price * (100 - obj.discount_percent) // 100
        super().save_model(request, obj, form, change)

    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        if add or change:
            context['show_save_and_continue'] = False
            context['show_save_and_add_another'] = False
            context['show_save_as_new'] = False
        return super().render_change_form(request, context, add, change, form_url, obj)

    class Media:
        js = ('js/admin_brand_filter.js', 'js/admin_product.js',)


class ContactStatusFilter(admin.SimpleListFilter):
    """Custom filter to organize contacts by status"""
    title = "Trạng thái liên hệ"
    parameter_name = "status"

    def lookups(self, request, model_admin):
        return (
            ("viewed_responded", "✓ Đã xem, Đã phản hồi"),
            ("viewed_not_responded", "✓ Đã xem, Chưa phản hồi"),
            ("not_viewed_not_responded", "✗ Chưa xem, Chưa phản hồi"),
        )

    def queryset(self, request, queryset):
        if self.value() == "viewed_responded":
            return queryset.filter(is_read=True, is_responded=True)
        elif self.value() == "viewed_not_responded":
            return queryset.filter(is_read=True, is_responded=False)
        elif self.value() == "not_viewed_not_responded":
            return queryset.filter(is_read=False, is_responded=False)
        return queryset


@admin.register(ContactMessage, site=admin_site)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = (
        "sequence_number",
        "name",
        "email",
        "phone",
        "status_display",
        "created_at_formatted",
    )
    list_display_links = ("sequence_number", "name")
    search_fields = ("name", "email", "phone", "message")
    list_filter = (ContactStatusFilter, "created_at")
    readonly_fields = ("created_at", "name", "email", "phone", "address", "message")
    list_per_page = 25

    fieldsets = (
        ("Thông tin liên hệ", {
            "fields": ("name", "email", "phone", "address", "message"),
            "description": "Thông tin liên hệ từ khách hàng (chỉ xem)",
        }),
        ("Trạng thái", {
            "fields": ("is_read", "is_responded", "created_at"),
            "description": "Đánh dấu trạng thái xem và phản hồi",
        }),
    )

    def changelist_view(self, request, extra_context=None):
        """Override to change the title of the changelist page"""
        extra_context = extra_context or {}
        extra_context['title'] = "Tất cả form liên hệ"
        return super().changelist_view(request, extra_context=extra_context)

    def sequence_number(self, obj):
        """Display sequence number instead of ID"""
        # Get all IDs in the current list view order
        all_ids = list(ContactMessage.objects.values_list('id', flat=True))
        return all_ids.index(obj.id) + 1
    sequence_number.short_description = "STT"
    sequence_number.admin_order_field = "id"

    def status_display(self, obj):
        """Display contact status as a compact, accessible badge."""
        if obj.is_read and obj.is_responded:
            status_class = "responded"
            status_text = "Đã xem, Đã phản hồi"
        elif obj.is_read and not obj.is_responded:
            status_class = "read"
            status_text = "Đã xem, Chưa phản hồi"
        else:
            status_class = "unread"
            status_text = "Chưa xem, Chưa phản hồi"

        return format_html(
            '<span class="contact-status contact-status--{}">'
            '<span class="contact-status__dot" aria-hidden="true"></span>{}</span>',
            status_class,
            status_text
        )
    status_display.short_description = "Trạng thái"

    def created_at_formatted(self, obj):
        return obj.created_at.strftime("%d/%m/%Y %H:%M") if obj.created_at else "-"
    created_at_formatted.short_description = "Ngày gửi"

    def change_view(self, request, object_id, form_url='', extra_context=None):
        """Automatically mark as read when viewing details and set the page title"""
        obj = self.get_object(request, object_id)
        if obj and not obj.is_read:
            obj.is_read = True
            obj.save()

        extra_context = extra_context or {}
        extra_context['title'] = "Xem nội dung liên hệ"
        return super().change_view(request, object_id, form_url, extra_context)

    def response_change(self, request, obj):
        """Override to change button text from 'Save and continue' to 'Update'"""
        response = super().response_change(request, obj)
        return response

    def has_add_permission(self, request):
        """Disable adding new contact messages"""
        return False

    def has_delete_permission(self, request, obj=None):
        """Allow deletion of contact messages"""
        return True


@admin.register(ProductImage, site=admin_site)
class ProductImageAdmin(admin.ModelAdmin):
    save_on_top = False
    save_as = False
    list_display = ("id", "product", "image_status", "created_at_formatted")
    list_display_links = ("id", "product")
    search_fields = ("product__name",)
    list_filter = ("created_at", "product__category")
    readonly_fields = ("created_at", "image_preview", "formatted_created_at")
    list_per_page = 25

    fieldsets = (
        ("Thông tin ảnh", {
            "fields": ("product", "image", "image_preview"),
        }),
        ("Thông tin hệ thống", {
            "fields": ("created_at", "formatted_created_at"),
            "classes": ("collapse",),
        }),
    )

    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        if add or change:
            context['show_save_and_continue'] = False
            context['show_save_and_add_another'] = False
            context['show_save_as_new'] = False
        return super().render_change_form(request, context, add, change, form_url, obj)

    def image_status(self, obj):
        status_class = "available" if obj.image else "missing"
        label = "Có ảnh" if obj.image else "Chưa có ảnh"
        return format_html(
            '<span class="product-image-status product-image-status--{}">{}</span>',
            status_class,
            label,
        )
    image_status.short_description = "Trạng thái ảnh"

    def image_preview(self, obj):
        if obj.image:
            return format_html(
                '<img src="{}" style="max-width: 300px; max-height: 300px; border-radius: 8px; box-shadow: 0 8px 22px rgba(15, 23, 42, 0.16);">',
                obj.image.url,
            )
        return "Ch\u01b0a c\u00f3 \u1ea3nh"
    image_preview.short_description = "Xem tr\u01b0\u1edbc"

    def created_at_formatted(self, obj):
        return obj.created_at.strftime("%d/%m/%Y %H:%M") if obj.created_at else "-"
    created_at_formatted.short_description = "Ng\u00e0y t\u1ea1o"

    def formatted_created_at(self, obj):
        return obj.created_at.strftime("%d/%m/%Y %H:%M:%S") if obj.created_at else "-"
    formatted_created_at.short_description = "Ng\u00e0y t\u1ea1o chi ti\u1ebft"


class ReviewMediaInline(admin.TabularInline):
    model = ReviewMedia
    fields = ("media_type", "file", "media_preview")
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="Xem trước")
    def media_preview(self, obj):
        if not obj or not obj.file:
            return "-"
        if obj.media_type == "image":
            return format_html(
                '<a href="{}" target="_blank" rel="noopener noreferrer">'
                '<img src="{}" style="max-width:180px;max-height:140px;"></a>',
                obj.file.url,
                obj.file.url,
            )
        return format_html(
            '<video controls preload="metadata" style="max-width:240px;">'
            '<source src="{}" type="{}"></video>',
            obj.file.url,
            "video/webm" if obj.is_webm else "video/mp4",
        )


@admin.register(Review, site=admin_site)
class ReviewAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "product",
        "user",
        "rating_display",
        "short_comment",
        "created_at_formatted",
    )
    list_display_links = ("id", "product")
    search_fields = ("product__name", "user__name", "comment")
    list_filter = ("rating", "created_at")
    readonly_fields = ("product", "user", "rating", "comment", "created_at")
    inlines = [ReviewMediaInline]
    save_on_top = False
    save_as = False
    list_per_page = 25

    def has_add_permission(self, request):
        return False

    def has_view_permission(self, request, obj=None):
        return True

    def has_change_permission(self, request, obj=None):
        return False

    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        if change:
            context['show_save_and_continue'] = False
            context['show_save_and_add_another'] = False
            context['show_save_as_new'] = False
        return super().render_change_form(request, context, add, change, form_url, obj)

    fieldsets = (
        ("Thông tin đánh giá", {
            "fields": ("product", "user", "rating", "comment"),
        }),
        ("Th\u00f4ng tin h\u1ec7 th\u1ed1ng", {
            "fields": ("created_at",),
            "classes": ("collapse",),
        }),
    )

    def short_comment(self, obj):
        comment = obj.comment[:120] + ("..." if len(obj.comment) > 120 else "")
        return format_html('<span class="review-comment">{}</span>', comment)
    short_comment.short_description = "B\u00ecnh luận"

    @admin.display(description="Số sao", ordering="rating")
    def rating_display(self, obj):
        return format_html(
            '<span class="review-rating-badge">★ {}</span>',
            obj.rating,
        )

    def created_at_formatted(self, obj):
        return obj.created_at.strftime("%d/%m/%Y %H:%M") if obj.created_at else ""
    created_at_formatted.short_description = "Ng\u00e0y t\u1ea1o"


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ("product", "product_name", "price", "quantity", "subtotal", "created_at")
    can_delete = False
    show_change_link = True


@admin.register(Order, site=admin_site)
class OrderAdmin(admin.ModelAdmin):
    class OrderForm(forms.ModelForm):
        class Meta:
            model = Order
            fields = "__all__"

        def clean_status(self):
            status = self.cleaned_data["status"]
            if (
                self.instance.pk
                and self.instance.status == "cancelled"
                and status != "cancelled"
            ):
                raise ValidationError(
                    "Không thể mở lại đơn đã hủy bằng cách sửa trạng thái. "
                    "Hãy dùng thao tác xác nhận thanh toán nếu đã đối soát được tiền."
                )
            return status

    form = OrderForm
    list_display = (
        "id",
        "customer_name",
        "customer_email",
        "total_amount_display",
        "payment_method_display",
        "payment_status_display",
        "order_status_display",
        "created_at_formatted",
    )
    list_display_links = ("id", "customer_name")
    search_fields = ("customer_name", "customer_email", "customer_phone", "customer_address")
    list_filter = ("status", "payment_method", "payment_status", "created_at")
    readonly_fields = (
        "user",
        "customer_name",
        "customer_email",
        "customer_phone",
        "customer_address",
        "subtotal_amount",
        "rank_discount_percent",
        "rank_discount_amount",
        "coupon",
        "customer_coupon",
        "coupon_discount_amount",
        "points_redeemed",
        "points_discount_amount",
        "customer_confirmation_status",
        "paid_at",
        "created_at",
        "updated_at",
    )
    list_per_page = 25
    actions = ['mark_payment_paid', 'mark_payment_unpaid']
    inlines = [OrderItemInline]

    def has_add_permission(self, request):
        return False

    def save_model(self, request, obj, form, change):
        previous_status = (
            Order.objects.filter(pk=obj.pk).values_list("status", flat=True).first()
            if change
            else None
        )
        with transaction.atomic():
            super().save_model(request, obj, form, change)
            if obj.status == "cancelled" and previous_status != "cancelled":
                release_order_stock(
                    obj.pk,
                    obj.cancel_reason or f"Đơn #{obj.pk} bị hủy bởi quản trị viên.",
                )
            elif (
                obj.status in {"delivered_received_payment", "completed"}
                and previous_status != obj.status
            ):
                finalize_order_stock(obj.pk)

    fieldsets = (
        ("Thông tin khách hàng", {
            "fields": ("user", "customer_name", "customer_email", "customer_phone", "customer_address"),
        }),
        ("Thanh toán và trạng thái", {
            "fields": (
                "subtotal_amount",
                "rank_discount_percent",
                "rank_discount_amount",
                "coupon",
                "customer_coupon",
                "coupon_discount_amount",
                "points_redeemed",
                "points_discount_amount",
                "payment_method",
                "payment_status",
                "status",
                "customer_confirmation_status",
                "total_amount",
                "paid_at",
                "cancel_reason",
            ),
        }),
        ("Thông tin thời gian", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )

    def total_amount_display(self, obj):
        value = f"{obj.total_amount:,.0f} đ" if obj.total_amount else "-"
        return format_html('<span class="order-total-amount">{}</span>', value)
    total_amount_display.short_description = "Tổng tiền"

    def payment_method_display(self, obj):
        method_classes = {
            "COD": "cod",
            "vietqr": "vietqr",
            "momo": "legacy",
            "vnpay": "legacy",
            "transfer": "transfer",
        }
        method_class = method_classes.get(obj.payment_method, "legacy")
        label = obj.get_payment_method_display_name()
        return format_html(
            '<span class="order-payment-method order-payment-method--{}">{}</span>',
            method_class,
            label
        )
    payment_method_display.short_description = "Phương thức thanh toán"

    def payment_status_display(self, obj):
        status_class = "paid" if obj.payment_status == "paid" else "unpaid"
        label = dict(obj.PAYMENT_STATUS_CHOICES).get(obj.payment_status, obj.payment_status)
        return format_html(
            '<span class="order-payment-status order-payment-status--{}">{}</span>',
            status_class,
            label
        )
    payment_status_display.short_description = "Trạng thái thanh toán"

    @admin.display(description="Trạng thái đơn hàng", ordering="status")
    def order_status_display(self, obj):
        status_classes = {
            "processing": "processing",
            "received_order": "received",
            "delivering": "delivering",
            "delivered_received_payment": "delivered",
            "completed": "completed",
            "cancelled": "cancelled",
        }
        status_class = status_classes.get(obj.status, "processing")
        label = dict(Order.STATUS_CHOICES).get(obj.status, obj.status)
        return format_html(
            '<span class="order-status-badge order-status-badge--{}">{}</span>',
            status_class,
            label,
        )

    def customer_confirmation_status(self, obj):
        label = "Đã xác nhận" if obj.customer_confirmed else "Chưa nhận xác nhận"
        color = "#198754" if obj.customer_confirmed else "#dc3545"
        return format_html(
            '<span id="id_customer_confirmation_status" data-confirmed="{}" style="color: {}; font-weight: 700;">{}</span>',
            str(obj.customer_confirmed).lower(),
            color,
            label,
        )
    customer_confirmation_status.short_description = "Xác nhận nhận hàng"

    def mark_payment_paid(self, request, queryset):
        expire_unpaid_online_orders()
        updated = 0
        stock_errors = 0
        now = timezone.now()
        for order in queryset.filter(payment_status='unpaid'):
            try:
                with transaction.atomic():
                    if order.status == 'cancelled' and order.cancel_reason in {
                        PAYMENT_TIMEOUT_REASON,
                        VIETQR_PAYMENT_EXPIRED_REASON,
                        VIETQR_RETRY_EXPIRED_REASON,
                    }:
                        reserve_order_stock(order.pk, actor=request.user)
                        order.refresh_from_db(fields=["stock_reserved"])
                        order.status = 'processing'
                        order.cancel_reason = ''

                    order.payment_status = 'paid'
                    order.paid_at = now
                    update_fields = {'payment_status', 'paid_at', 'updated_at'}
                    if order.status == 'processing' and order.cancel_reason == '':
                        update_fields.update({'status', 'cancel_reason'})
                    order.save(update_fields=update_fields)
                    latest_payment = order.payment_transactions.order_by('-created_at', '-pk').first()
                    if latest_payment and latest_payment.status != 'successful':
                        latest_payment.status = 'successful'
                        latest_payment.failure_reason = 'Đã được cửa hàng đối soát và xác nhận.'
                        latest_payment.result_code = 'MANUAL'
                        latest_payment.completed_at = now
                        latest_payment.save(update_fields=[
                            'status',
                            'failure_reason',
                            'result_code',
                            'completed_at',
                        ])
                    updated += 1
            except (InsufficientStock, ValueError, Product.DoesNotExist) as error:
                stock_errors += 1
                self.message_user(request, f"Không thể xác nhận đơn #{order.pk}: {error}", level=messages.ERROR)
        self.message_user(
            request,
            f'{updated} đơn hàng đã được đánh dấu là đã thanh toán.'
            + (f' {stock_errors} đơn không cập nhật được vì không đủ tồn kho.' if stock_errors else ''),
            level=messages.SUCCESS if not stock_errors else messages.WARNING,
        )
    mark_payment_paid.short_description = "Đánh dấu: Đã thanh toán"

    def mark_payment_unpaid(self, request, queryset):
        updated = queryset.filter(payment_status='paid').update(
            payment_status='unpaid',
            paid_at=None,
        )
        self.message_user(request, f'{updated} đơn hàng đã được đánh dấu là chưa thanh toán.')
    mark_payment_unpaid.short_description = "Đánh dấu: Chưa thanh toán"

    def created_at_formatted(self, obj):
        return obj.created_at.strftime("%d/%m/%Y %H:%M") if obj.created_at else ""
    created_at_formatted.short_description = "Ngày tạo"
