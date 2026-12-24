import re
import unicodedata
from calendar import monthrange
from datetime import date, datetime, time, timedelta

from django.db.models import Avg, Count, F, Q, Sum
from django.utils import timezone

from store.models import (
    CATEGORY_CHOICES,
    ContactMessage,
    Order,
    OrderItem,
    Product,
    Review,
    User,
)


class InvalidAdminReportingPeriod(ValueError):
    pass


def normalize_admin_question(text):
    normalized = unicodedata.normalize("NFD", text.lower().strip())
    normalized = "".join(
        character
        for character in normalized
        if unicodedata.category(character) != "Mn"
    )
    normalized = normalized.replace("đ", "d")
    return re.sub(r"\s+", " ", normalized)


def _make_period(start_date, end_date, mode):
    if start_date > end_date:
        start_date, end_date = end_date, start_date

    if mode == "today":
        label = f"hôm nay ({start_date:%d/%m/%Y})"
    elif mode == "yesterday":
        label = f"hôm qua ({start_date:%d/%m/%Y})"
    elif start_date == end_date:
        label = start_date.strftime("%d/%m/%Y")
    else:
        label = f"từ {start_date:%d/%m/%Y} đến {end_date:%d/%m/%Y}"

    return {
        "mode": mode,
        "start_date": start_date,
        "end_date": end_date,
        "label": label,
        "is_date_scoped": True,
    }


def resolve_admin_reporting_period(question, today=None):
    today = today or timezone.localdate()
    normalized = normalize_admin_question(question)

    iso_range = re.search(
        r"\b(\d{4})-(\d{1,2})-(\d{1,2})\s+(?:den|toi)\s+(?:ngay\s+)?"
        r"(\d{4})-(\d{1,2})-(\d{1,2})\b",
        normalized,
    )
    if iso_range:
        try:
            start_date = date(*(int(value) for value in iso_range.groups()[:3]))
            end_date = date(*(int(value) for value in iso_range.groups()[3:]))
        except ValueError as error:
            raise InvalidAdminReportingPeriod(
                "Ngày trong khoảng lọc không hợp lệ. Hãy dùng định dạng YYYY-MM-DD."
            ) from error
        return _make_period(start_date, end_date, "custom")

    vietnamese_range = re.search(
        r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\s+(?:den|toi)\s+(?:ngay\s+)?"
        r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b",
        normalized,
    )
    if vietnamese_range:
        values = [int(value) for value in vietnamese_range.groups()]
        try:
            start_date = date(values[2], values[1], values[0])
            end_date = date(values[5], values[4], values[3])
        except ValueError as error:
            raise InvalidAdminReportingPeriod(
                "Ngày trong khoảng lọc không hợp lệ. Hãy dùng định dạng DD/MM/YYYY."
            ) from error
        return _make_period(start_date, end_date, "custom")

    start_until_today = re.search(
        r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\s+(?:den|toi)\s+"
        r"(?:ngay\s+)?(?:nay|hom nay|hien tai)\b",
        normalized,
    )
    if start_until_today:
        day, month, year = (int(value) for value in start_until_today.groups())
        try:
            return _make_period(date(year, month, day), today, "custom")
        except ValueError as error:
            raise InvalidAdminReportingPeriod(
                "Ngày bắt đầu không hợp lệ. Hãy dùng định dạng DD/MM/YYYY."
            ) from error

    iso_date = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", normalized)
    if iso_date:
        try:
            selected_date = date(*(int(value) for value in iso_date.groups()))
        except ValueError as error:
            raise InvalidAdminReportingPeriod(
                "Ngày trong câu hỏi không hợp lệ. Hãy dùng định dạng YYYY-MM-DD."
            ) from error
        return _make_period(selected_date, selected_date, "custom")

    vietnamese_date = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", normalized)
    if vietnamese_date:
        day, month, year = (int(value) for value in vietnamese_date.groups())
        try:
            selected_date = date(year, month, day)
        except ValueError as error:
            raise InvalidAdminReportingPeriod(
                "Ngày trong câu hỏi không hợp lệ. Hãy dùng định dạng DD/MM/YYYY."
            ) from error
        return _make_period(selected_date, selected_date, "custom")

    rolling_days = re.search(r"\b(\d{1,4})\s+ngay\s+(?:qua|gan day|gan nhat)\b", normalized)
    if rolling_days:
        days = max(1, int(rolling_days.group(1)))
        return _make_period(today - timedelta(days=days - 1), today, "rolling_days")

    if any(term in normalized for term in ("hom qua", "ngay qua")):
        yesterday = today - timedelta(days=1)
        return _make_period(yesterday, yesterday, "yesterday")

    if any(term in normalized for term in ("tuan truoc", "tuan qua")):
        this_monday = today - timedelta(days=today.weekday())
        return _make_period(
            this_monday - timedelta(days=7),
            this_monday - timedelta(days=1),
            "previous_week",
        )

    if "tuan nay" in normalized:
        return _make_period(
            today - timedelta(days=today.weekday()),
            today,
            "this_week",
        )

    if "thang truoc" in normalized:
        this_month_start = today.replace(day=1)
        previous_month_end = this_month_start - timedelta(days=1)
        return _make_period(
            previous_month_end.replace(day=1),
            previous_month_end,
            "previous_month",
        )

    explicit_month = re.search(
        r"\bthang\s+(\d{1,2})(?:\s+(?:nam\s+)?|/|-)?(\d{4})?\b",
        normalized,
    )
    if explicit_month:
        month = int(explicit_month.group(1))
        year = int(explicit_month.group(2) or today.year)
        if not 1 <= month <= 12:
            raise InvalidAdminReportingPeriod(
                "Tháng trong câu hỏi phải nằm trong khoảng từ 1 đến 12."
            )
        month_end = date(year, month, monthrange(year, month)[1])
        end_date = min(month_end, today) if (year, month) == (today.year, today.month) else month_end
        return _make_period(date(year, month, 1), end_date, "custom")

    if "thang nay" in normalized:
        return _make_period(today.replace(day=1), today, "this_month")

    explicit_quarter = re.search(r"\bquy\s+([1-4])(?:\s+nam\s+(\d{4}))?\b", normalized)
    if explicit_quarter:
        quarter = int(explicit_quarter.group(1))
        year = int(explicit_quarter.group(2) or today.year)
        first_month = (quarter - 1) * 3 + 1
        last_month = first_month + 2
        quarter_end = date(year, last_month, monthrange(year, last_month)[1])
        end_date = min(quarter_end, today) if (year, quarter) == (
            today.year,
            (today.month - 1) // 3 + 1,
        ) else quarter_end
        return _make_period(date(year, first_month, 1), end_date, "custom")

    if "quy truoc" in normalized:
        current_quarter = (today.month - 1) // 3
        if current_quarter == 0:
            year, quarter = today.year - 1, 4
        else:
            year, quarter = today.year, current_quarter
        first_month = (quarter - 1) * 3 + 1
        last_month = first_month + 2
        return _make_period(
            date(year, first_month, 1),
            date(year, last_month, monthrange(year, last_month)[1]),
            "previous_quarter",
        )

    if "quy nay" in normalized:
        first_month = ((today.month - 1) // 3) * 3 + 1
        return _make_period(date(today.year, first_month, 1), today, "this_quarter")

    if "nam ngoai" in normalized:
        return _make_period(
            date(today.year - 1, 1, 1),
            date(today.year - 1, 12, 31),
            "previous_year",
        )

    if "nam nay" in normalized:
        return _make_period(date(today.year, 1, 1), today, "this_year")

    explicit_year = re.search(r"\bnam\s+(\d{4})\b", normalized)
    if explicit_year:
        year = int(explicit_year.group(1))
        end_date = min(date(year, 12, 31), today) if year == today.year else date(year, 12, 31)
        return _make_period(date(year, 1, 1), end_date, "custom")

    if any(term in normalized for term in (
        "hom nay", "ngay nay", "trong ngay", "tinh den hien tai",
        "tinh toi thoi diem hien tai", "den bay gio", "tinh toi bay gio",
    )):
        return _make_period(today, today, "today")

    return {
        "mode": "all_time",
        "start_date": None,
        "end_date": None,
        "label": "toàn thời gian",
        "is_date_scoped": False,
    }


def _period_bounds(period):
    if not period["is_date_scoped"]:
        return None, None

    start = timezone.make_aware(
        datetime.combine(period["start_date"], time.min)
    )
    end = timezone.make_aware(
        datetime.combine(period["end_date"] + timedelta(days=1), time.min)
    )
    return start, end


def get_recent_customer_registration_reply(question, limit=5):
    normalized = normalize_admin_question(question)
    asks_about_user = any(
        phrase in normalized
        for phrase in ("nguoi dung", "tai khoan", "khach hang", "user")
    )
    asks_about_registration = any(
        phrase in normalized
        for phrase in (
            "tao tai khoan",
            "tao tk",
            "tao nguoi dung",
            "dang ky",
            "tai khoan moi",
            "nguoi dung moi",
            "user moi",
            "moi tao",
            "vua tao",
            "moi dang ky",
            "vua dang ky",
            "gan nhat",
            "moi nhat",
            "gan day",
        )
    )
    if not asks_about_user or not asks_about_registration:
        return None

    period = resolve_admin_reporting_period(question)
    start, end = _period_bounds(period)
    users = (
        User.objects.exclude(role__iexact="admin")
        .exclude(role__iexact="staff")
    )
    if start is not None:
        users = users.filter(created_at__gte=start, created_at__lt=end)
    users = users.order_by("-created_at", "-id")

    if any(phrase in normalized for phrase in ("bao nhieu", "so luong")):
        return f"Có {users.count()} tài khoản được tạo trong {period['label']}."

    wants_list = any(
        phrase in normalized
        for phrase in ("danh sach", "liet ke", "nhung tai khoan", "cac tai khoan")
    )
    result_limit = limit if wants_list else 1
    recent_users = list(users[:result_limit])
    if not recent_users:
        return f"Không tìm thấy tài khoản người dùng nào được tạo trong {period['label']}."

    user_summaries = [
        f"{user.name or 'Chưa có tên'} (ID #{user.pk}), tạo lúc "
        f"{timezone.localtime(user.created_at).strftime('%d/%m/%Y %H:%M')}"
        for user in recent_users
    ]
    if wants_list:
        return (
            f"{len(recent_users)} tài khoản mới nhất trong {period['label']}: "
            + "; ".join(user_summaries)
            + "."
        )
    return f"Tài khoản mới nhất trong {period['label']}: {user_summaries[0]}."


def get_recent_customer_order_reply(question, limit=5):
    normalized = normalize_admin_question(question)
    asks_who = any(
        phrase in normalized
        for phrase in (
            "nguoi dung nao",
            "nguoi nao",
            "khach hang nao",
            "khach nao",
            "ten khach hang",
            "nguoi dat hang",
            "khach dat hang",
            "ten nguoi",
        )
    ) or bool(re.search(r"\bai\b.*\b(dat|mua)\b", normalized))
    asks_about_order = any(
        phrase in normalized
        for phrase in (
            "dat hang",
            "dat don",
            "don hang",
            "mua hang",
            "mua don",
            "dat san pham",
            "mua san pham",
        )
    ) or (
        bool(re.search(r"\b(dat|mua)\b", normalized))
        and not any(phrase in normalized for phrase in ("dat lich", "dat hen"))
    )
    if not asks_who or not asks_about_order:
        return None

    orders = Order.objects.prefetch_related("items").order_by("-created_at", "-id")
    period = resolve_admin_reporting_period(question)
    start, end = _period_bounds(period)
    if start is not None:
        orders = orders.filter(created_at__gte=start, created_at__lt=end)

    if any(
        phrase in normalized
        for phrase in ("don hoan thanh", "don da hoan thanh", "hoan thanh don", "hoan tat don")
    ):
        orders = orders.filter(status="completed")
        heading = "Các đơn hoàn thành gần nhất"
        order_description = "đơn hoàn thành"
    elif any(
        phrase in normalized
        for phrase in ("thanh toan thanh cong", "da thanh toan", "don da thanh toan")
    ):
        orders = orders.filter(payment_status="paid")
        heading = "Các đơn đã thanh toán gần nhất"
        order_description = "đơn đã thanh toán"
    elif "thanh cong" in normalized:
        orders = orders.exclude(status="cancelled")
        heading = "Các đơn đặt thành công gần nhất (không gồm đơn đã hủy)"
        order_description = "đơn đặt thành công (không gồm đơn đã hủy)"
    else:
        heading = "Các đơn hàng gần nhất"
        order_description = "đơn hàng"

    asks_who_has_no_orders = any(
        phrase in normalized
        for phrase in (
            "chua dat don hang",
            "chua dat hang",
            "chua dat don",
            "chua tung dat",
            "chua bao gio dat",
            "chua co don",
            "khong dat hang",
            "khong dat don",
            "khong co don",
            "chua mua hang",
            "chua tung mua",
            "khong mua hang",
        )
    )
    if asks_who_has_no_orders:
        customers = (
            User.objects.exclude(role__iexact="admin")
            .exclude(role__iexact="staff")
            .exclude(id__in=orders.values("user_id"))
            .order_by("name", "id")
        )
        total_customers = customers.count()
        customer_rows = list(customers.values_list("name", "id")[:10])
        if not customer_rows:
            return f"Không có người dùng nào chưa có {order_description} trong {period['label']}."

        customer_names = ", ".join(
            f"{name or 'Chưa có tên'} (ID #{user_id})"
            for name, user_id in customer_rows
        )
        more_count = total_customers - len(customer_rows)
        if more_count:
            customer_names += f" và {more_count} người dùng khác"
        return (
            f"Có {total_customers} người dùng chưa có {order_description} "
            f"trong {period['label']}: {customer_names}."
        )

    recent_orders = list(orders[:limit])
    if not recent_orders:
        return f"Không tìm thấy đơn hàng phù hợp trong {period['label']}."

    summaries = []
    for order in recent_orders:
        customer_name = order.customer_name or (
            order.user.name if order.user_id else "Chưa có tên khách hàng"
        )
        products = ", ".join(
            f"{item.product_name} × {item.quantity}"
            for item in order.items.all()
        ) or "Chưa có chi tiết sản phẩm"
        created_at = timezone.localtime(order.created_at).strftime("%d/%m/%Y %H:%M")
        summaries.append(
            f"{created_at}: {customer_name} — {products}; "
            f"đơn {order.get_status_display()}, thanh toán {order.get_payment_status_display()}"
        )
    return f"{heading} ({period['label']}): " + "; ".join(summaries) + "."


def build_admin_ai_performance_context(question, today=None):
    period = resolve_admin_reporting_period(question, today=today)
    start, end = _period_bounds(period)

    orders = Order.objects.all()
    reviews = Review.objects.all()
    new_products = Product.objects.all()
    new_users = User.objects.all()
    contacts = ContactMessage.objects.all()
    if start is not None:
        orders = orders.filter(created_at__gte=start, created_at__lt=end)
        reviews = reviews.filter(created_at__gte=start, created_at__lt=end)
        new_products = new_products.filter(created_at__gte=start, created_at__lt=end)
        new_users = new_users.filter(created_at__gte=start, created_at__lt=end)
        contacts = contacts.filter(created_at__gte=start, created_at__lt=end)

    rating_counts = {
        str(item["rating"]): item["count"]
        for item in reviews.values("rating").annotate(count=Count("id"))
    }
    review_stats = reviews.aggregate(
        average_rating=Avg("rating"),
        total_reviews=Count("id"),
    )
    review_filter = Q()
    if start is not None:
        review_filter = Q(reviews__created_at__gte=start, reviews__created_at__lt=end)
    top_rated = list(
        Product.objects.annotate(
            average_rating=Avg("reviews__rating", filter=review_filter),
            review_count=Count("reviews", filter=review_filter),
        )
        .filter(review_count__gt=0)
        .order_by("-average_rating", "-review_count", "name")
        .values("name", "average_rating", "review_count")[:5]
    )

    completed_orders = orders.filter(status="completed")
    completed_revenue = completed_orders.aggregate(total=Sum("total_amount"))["total"]
    completed_items = OrderItem.objects.filter(order__status="completed")
    paid_orders = Order.objects.filter(payment_status="paid", paid_at__isnull=False)
    if start is not None:
        completed_items = completed_items.filter(
            order__created_at__gte=start,
            order__created_at__lt=end,
        )
        paid_orders = paid_orders.filter(paid_at__gte=start, paid_at__lt=end)

    best_selling = list(
        completed_items.values("product_name")
        .annotate(units_sold=Sum("quantity"))
        .order_by("-units_sold", "product_name")[:5]
    )
    products_sold = completed_items.aggregate(total=Sum("quantity"))["total"] or 0
    category_labels = dict(CATEGORY_CHOICES)
    products_sold_by_category = {
        category_labels.get(item["product__category"], "Khác"): item["quantity"]
        for item in completed_items.values("product__category").annotate(
            quantity=Sum("quantity")
        )
    }
    products_by_category = {
        category_labels.get(item["category"], item["category"]): item["count"]
        for item in Product.objects.values("category").annotate(count=Count("id"))
    }
    orders_by_status = {
        dict(Order.STATUS_CHOICES).get(item["status"], item["status"]): item["count"]
        for item in orders.values("status").annotate(count=Count("id"))
    }
    orders_by_payment_method = {
        dict(Order.PAYMENT_METHOD_CHOICES).get(
            item["payment_method"],
            item["payment_method"],
        ): item["count"]
        for item in orders.values("payment_method").annotate(count=Count("id"))
    }
    orders_by_payment_status = {
        dict(Order.PAYMENT_STATUS_CHOICES).get(
            item["payment_status"],
            item["payment_status"],
        ): item["count"]
        for item in orders.values("payment_status").annotate(count=Count("id"))
    }
    paid_revenue = paid_orders.aggregate(total=Sum("total_amount"))["total"]
    inventory = Product.objects.aggregate(
        total_units=Sum("stock_quantity"),
        low_stock_products=Count(
            "id",
            filter=Q(stock_quantity__gt=0, stock_quantity__lte=F("low_stock_threshold")),
        ),
        out_of_stock_products=Count("id", filter=Q(stock_quantity=0)),
    )
    new_products_list = list(
        new_products.order_by("-created_at", "-id").values_list("name", flat=True)[:5]
    )
    completed_order_count = completed_orders.count()

    return {
        "reporting_period": {
            "label": period["label"],
            "mode": period["mode"],
            "from_date": (
                period["start_date"].isoformat()
                if period["start_date"] is not None
                else None
            ),
            "to_date": (
                period["end_date"].isoformat()
                if period["end_date"] is not None
                else None
            ),
            "is_date_scoped": period["is_date_scoped"],
        },
        "data_basis": {
            "orders_and_completed_revenue": (
                "Lọc theo ngày tạo đơn; doanh thu chỉ tính đơn hiện có trạng thái Hoàn thành."
            ),
            "paid_revenue": "Lọc theo thời điểm thanh toán paid_at.",
            "completion_time_available": False,
            "inventory": "Tồn kho hiện tại, không phải ảnh chụp lịch sử.",
        },
        "total_reviews": review_stats["total_reviews"],
        "average_rating": (
            round(float(review_stats["average_rating"]), 2)
            if review_stats["average_rating"] is not None
            else None
        ),
        "rating_distribution": rating_counts,
        "top_rated_products": [
            {
                "name": item["name"],
                "average_rating": round(float(item["average_rating"]), 2),
                "review_count": item["review_count"],
            }
            for item in top_rated
        ],
        "best_selling_products": [
            {
                "name": item["product_name"],
                "units_sold": item["units_sold"],
            }
            for item in best_selling
        ],
        "products_sold": products_sold,
        "products_sold_by_category": products_sold_by_category,
        "new_products_count": new_products.count(),
        "new_products": new_products_list,
        "total_products": Product.objects.count(),
        "products_by_category": products_by_category,
        "inventory": {
            "total_units": inventory["total_units"] or 0,
            "low_stock_products": inventory["low_stock_products"],
            "out_of_stock_products": inventory["out_of_stock_products"],
        },
        "total_orders": orders.count(),
        "completed_order_count": completed_order_count,
        "orders_by_status": orders_by_status,
        "orders_by_payment_method": orders_by_payment_method,
        "orders_by_payment_status": orders_by_payment_status,
        "completed_revenue": (
            float(completed_revenue) if completed_revenue is not None else None
        ),
        "paid_order_count": paid_orders.count(),
        "paid_revenue": float(paid_revenue) if paid_revenue is not None else None,
        "new_users_count": new_users.count(),
        "contacts_received_count": contacts.count(),
    }
