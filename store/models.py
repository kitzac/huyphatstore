from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Sum
from django.utils import timezone

CATEGORY_CHOICES = (
    ("smartphone", "Điện thoại"),
    ("laptop", "Laptop"),
    ("tablet", "Tablet"),
    ("accessory", "Phụ kiện"),
    ("other", "Khác"),
)


class Brand(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name="Tên hãng")
    categories = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Danh mục",
        help_text="Chọn 1 hoặc nhiều danh mục, cách nhau bằng dấu phẩy.",
    )

    def __str__(self):
        return self.name

    def get_category_list(self):
        return [category.strip() for category in self.categories.split(',') if category.strip()]

    def get_categories_display(self):
        labels = {key: label for key, label in CATEGORY_CHOICES}
        return ', '.join(labels.get(category, category) for category in self.get_category_list())

    class Meta:
        verbose_name = "Hãng"
        verbose_name_plural = "Hãng"
        ordering = ["name"]


class User(models.Model):
    id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=100, verbose_name="T\u00ean")
    email = models.EmailField(unique=True, verbose_name="Email")
    password = models.CharField(max_length=128, verbose_name="M\u1eadt kh\u1ea9u")
    phone = models.CharField(max_length=20, verbose_name="\u0110i\u1ec7n tho\u1ea1i")
    address = models.TextField(blank=True, default="", verbose_name="\u0110\u1ecba ch\u1ec9")
    role = models.CharField(max_length=50, default="user", verbose_name="Vai tr\u00f2")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ng\u00e0y t\u1ea1o")

    def __str__(self):
        return self.email

    class Meta:
        verbose_name = "Ng\u01b0\u1eddi d\u00f9ng"
        verbose_name_plural = "Ng\u01b0\u1eddi d\u00f9ng"
        ordering = ["-created_at"]


class UserAddress(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="saved_addresses",
        verbose_name="Người dùng",
    )
    label = models.CharField(max_length=80, blank=True, verbose_name="Tên địa chỉ")
    address = models.TextField(verbose_name="Địa chỉ")
    is_default = models.BooleanField(default=False, verbose_name="Địa chỉ mặc định")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ngày lưu")

    def __str__(self):
        return self.label or self.address

    class Meta:
        verbose_name = "Địa chỉ giao hàng của khách"
        verbose_name_plural = "Địa chỉ giao hàng của khách"
        ordering = ["-is_default", "created_at", "id"]


class Product(models.Model):

    id = models.AutoField(primary_key=True)
    name = models.CharField(max_length=200, verbose_name="T\u00ean s\u1ea3n ph\u1ea9m")
    brand = models.CharField(max_length=100, blank=True, default="", verbose_name="Hãng")
    category = models.CharField(
        max_length=50,
        choices=CATEGORY_CHOICES,
        default="smartphone",
        verbose_name="Danh m\u1ee5c",
    )
    price = models.DecimalField(max_digits=12, decimal_places=0, verbose_name="Gi\u00e1 b\u00e1n")
    original_price = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        null=True,
        blank=True,
        verbose_name="Gi\u00e1 g\u1ed1c",
    )
    image = models.ImageField(upload_to="products/", null=True, blank=True, verbose_name="\u1ea2nh ch\u00ednh")
    description = models.TextField(blank=True, verbose_name="M\u00f4 t\u1ea3")
    discount_percent = models.IntegerField(default=0, verbose_name="Chi\u1ebft kh\u1ea5u (%)")
    stock_quantity = models.PositiveIntegerField(default=0, verbose_name="S\u1ed1 l\u01b0\u1ee3ng t\u1ed3n")
    low_stock_threshold = models.PositiveIntegerField(default=5, verbose_name="Ng\u01b0\u1ee1ng s\u1eafp h\u1ebft")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ng\u00e0y t\u1ea1o")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Ng\u00e0y c\u1eadp nh\u1eadt")

    def __str__(self):
        return self.name

    @property
    def is_out_of_stock(self):
        return self.stock_quantity == 0

    @property
    def is_low_stock(self):
        return 0 < self.stock_quantity <= self.low_stock_threshold

    @property
    def sold_quantity(self):
        total = OrderItem.objects.filter(product_id=self.pk, order__status='completed').aggregate(total=Sum('quantity'))['total']
        return total or 0

    class Meta:
        verbose_name = "S\u1ea3n ph\u1ea9m"
        verbose_name_plural = "S\u1ea3n ph\u1ea9m"
        ordering = ["-created_at"]


class ProductFavorite(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="favorite_products",
        verbose_name="Người dùng",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="favorited_by",
        verbose_name="Sản phẩm",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ngày thêm")

    def __str__(self):
        return f"{self.user} - {self.product}"

    class Meta:
        verbose_name = "Sản phẩm yêu thích"
        verbose_name_plural = "Sản phẩm yêu thích"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "product"],
                name="unique_user_favorite_product",
            )
        ]


class ProductView(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="product_views",
        verbose_name="Người dùng",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="user_views",
        verbose_name="Sản phẩm",
    )
    view_count = models.PositiveIntegerField(default=1, verbose_name="Số lượt xem")
    recommendation_view_count = models.PositiveIntegerField(
        default=0,
        verbose_name="Lượt xem dùng để xếp gợi ý",
    )
    last_viewed_at = models.DateTimeField(default=timezone.now, verbose_name="Xem lần cuối")

    def __str__(self):
        return f"{self.user} - {self.product} ({self.view_count} lượt)"

    class Meta:
        verbose_name = "Lượt xem sản phẩm"
        verbose_name_plural = "Lượt xem sản phẩm"
        ordering = ["-last_viewed_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=("user", "product"),
                name="unique_user_product_view",
            )
        ]


class ProductImage(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="images",
        verbose_name="S\u1ea3n ph\u1ea9m",
    )
    image = models.ImageField(upload_to="products/", verbose_name="\u1ea2nh")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ng\u00e0y t\u1ea1o")

    def __str__(self):
        return f"\u1ea2nh cho {self.product.name}"

    class Meta:
        verbose_name = "\u1ea2nh s\u1ea3n ph\u1ea9m"
        verbose_name_plural = "\u1ea2nh s\u1ea3n ph\u1ea9m"
        ordering = ["created_at"]


class Review(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="reviews",
        verbose_name="S\u1ea3n ph\u1ea9m",
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviews",
        verbose_name="Ng\u01b0\u1eddi \u0111\u00e1nh gi\u00e1",
    )
    rating = models.PositiveSmallIntegerField(
        choices=[(i, str(i)) for i in range(1, 6)],
        default=5,
        verbose_name="S\u1ed1 sao",
    )
    comment = models.TextField(verbose_name="B\u00ecnh luận")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ng\u00e0y tạo")

    def __str__(self):
        user_name = self.user.name if self.user else "Khách"
        return f"Đánh giá {self.rating} sao cho {self.product.name} bởi {user_name}"

    class Meta:
        verbose_name = "Đánh giá"
        verbose_name_plural = "Đánh giá"
        ordering = ["-created_at"]


class ReviewMedia(models.Model):
    MEDIA_TYPE_CHOICES = (
        ("image", "Ảnh"),
        ("video", "Video"),
    )

    review = models.ForeignKey(
        Review,
        on_delete=models.CASCADE,
        related_name="media_files",
        verbose_name="Đánh giá",
    )
    file = models.FileField(upload_to="reviews/%Y/%m/", verbose_name="Tệp")
    media_type = models.CharField(
        max_length=10,
        choices=MEDIA_TYPE_CHOICES,
        verbose_name="Loại tệp",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ngày tải lên")

    def __str__(self):
        return f"{self.get_media_type_display()} của đánh giá #{self.review_id}"

    @property
    def is_webm(self):
        return self.file.name.lower().endswith(".webm")

    class Meta:
        verbose_name = "Ảnh/video đánh giá"
        verbose_name_plural = "Ảnh/video đánh giá"
        ordering = ["created_at", "id"]


class ContactMessage(models.Model):
    name = models.CharField(max_length=200, verbose_name="Họ và tên")
    email = models.EmailField(verbose_name="Email")
    phone = models.CharField(max_length=20, verbose_name="Số điện thoại")
    address = models.CharField(max_length=300, blank=True, verbose_name="Địa chỉ")
    message = models.TextField(verbose_name="Nội dung liên hệ")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ngày gửi")
    is_read = models.BooleanField(default=False, verbose_name="Đã xem")
    is_responded = models.BooleanField(default=False, verbose_name="Đã phản hồi")

    def __str__(self):
        return f"Liên hệ từ {self.name} - {self.email}"

    class Meta:
        verbose_name = "Nội dung liên hệ"
        verbose_name_plural = "Form Liên hệ"
        ordering = ["-created_at"]


class Coupon(models.Model):
    DISCOUNT_TYPES = (
        ("percent", "Phần trăm"),
        ("fixed", "Số tiền"),
    )

    code = models.CharField(max_length=40, unique=True, verbose_name="Mã giảm giá")
    title = models.CharField(max_length=100, blank=True, verbose_name="Tên ưu đãi")
    description = models.TextField(blank=True, verbose_name="Mô tả ưu đãi")
    is_recommendation_voucher = models.BooleanField(
        default=False,
        verbose_name="Voucher gợi ý sản phẩm",
    )
    recommendation_product = models.OneToOneField(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recommendation_voucher",
        verbose_name="Sản phẩm gợi ý áp dụng",
    )
    discount_type = models.CharField(
        max_length=10,
        choices=DISCOUNT_TYPES,
        default="percent",
        verbose_name="Loại giảm giá",
    )
    discount_value = models.PositiveIntegerField(verbose_name="Mức giảm")
    minimum_order_amount = models.DecimalField(
        max_digits=14,
        decimal_places=0,
        default=0,
        verbose_name="Giá trị đơn tối thiểu",
        help_text="Nếu chọn danh mục áp dụng, giá trị tối thiểu được tính riêng trên các sản phẩm thuộc danh mục đó.",
    )
    applicable_category = models.CharField(
        max_length=50,
        choices=(("", "Tất cả danh mục"),) + CATEGORY_CHOICES,
        blank=True,
        default="",
        verbose_name="Danh mục áp dụng",
        help_text="Để trống để áp dụng cho tất cả danh mục.",
    )
    maximum_discount_amount = models.DecimalField(
        max_digits=14,
        decimal_places=0,
        null=True,
        blank=True,
        verbose_name="Giảm tối đa",
    )
    starts_at = models.DateTimeField(null=True, blank=True, verbose_name="Bắt đầu")
    ends_at = models.DateTimeField(null=True, blank=True, verbose_name="Kết thúc")
    usage_limit = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name="Giới hạn lượt sử dụng",
    )
    uses_count = models.PositiveIntegerField(default=0, verbose_name="Đã sử dụng")
    points_cost = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name="Điểm cần đổi",
        help_text="Để trống nếu đây là mã giảm giá thông thường.",
    )
    exchange_limit = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name="Tổng lượt đổi tối đa",
    )
    exchanged_count = models.PositiveIntegerField(default=0, verbose_name="Đã đổi")
    max_exchange_per_user = models.PositiveIntegerField(
        default=1,
        verbose_name="Số lượt sử dụng tối đa mỗi khách",
        help_text="Tổng số lần tài khoản này có thể sử dụng mã giảm giá trong các đơn chưa hủy.",
    )
    is_active = models.BooleanField(default=True, verbose_name="Đang hoạt động")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ngày tạo")

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        self.code = self.code.strip().upper()
        if self.is_recommendation_voucher and not self.recommendation_product_id:
            raise ValidationError(
                {"recommendation_product": "Voucher gợi ý phải gắn với một sản phẩm."}
            )
        if self.discount_value < 1:
            raise ValidationError({"discount_value": "Mức giảm phải lớn hơn 0."})
        if self.discount_type == "percent" and self.discount_value > 100:
            raise ValidationError(
                {"discount_value": "Mức giảm phần trăm không được vượt quá 100%."}
            )
        if self.ends_at and self.starts_at and self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": "Thời điểm kết thúc phải sau thời điểm bắt đầu."})
        if self.usage_limit is not None and self.usage_limit < self.uses_count:
            raise ValidationError({"usage_limit": "Giới hạn lượt dùng không được nhỏ hơn số lượt đã sử dụng."})
        if self.points_cost is not None and self.points_cost < 1:
            raise ValidationError({"points_cost": "Điểm đổi phải lớn hơn 0."})
        if self.exchange_limit is not None and self.exchange_limit < self.exchanged_count:
            raise ValidationError(
                {"exchange_limit": "Giới hạn lượt đổi không được nhỏ hơn số lượt đã đổi."}
            )
        if self.max_exchange_per_user < 1:
            raise ValidationError(
                {"max_exchange_per_user": "Mỗi khách phải có ít nhất 1 lượt sử dụng."}
            )

    def __str__(self):
        return self.code

    class Meta:
        verbose_name = "Mã giảm giá"
        verbose_name_plural = "Mã giảm giá"
        ordering = ["-created_at"]


class CustomerCoupon(models.Model):
    STATUS_CHOICES = (
        ("available", "Có thể sử dụng"),
        ("redeemed", "Đã sử dụng"),
        ("expired", "Hết hạn"),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="reward_coupons",
        verbose_name="Khách hàng",
    )
    coupon = models.ForeignKey(
        Coupon,
        on_delete=models.PROTECT,
        related_name="customer_coupons",
        verbose_name="Ưu đãi",
    )
    recommendation_product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recommendation_coupon_claims",
        verbose_name="Sản phẩm gợi ý",
    )
    status = models.CharField(
        max_length=12,
        choices=STATUS_CHOICES,
        default="available",
        verbose_name="Trạng thái",
    )
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Hết hạn lúc",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ngày đổi")

    def __str__(self):
        return f"{self.user.email} - {self.coupon.code} ({self.get_status_display()})"

    class Meta:
        verbose_name = "Ưu đãi của khách hàng"
        verbose_name_plural = "Ưu đãi của khách hàng"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=("user", "recommendation_product"),
                name="unique_user_recommendation_claim",
            )
        ]


class Order(models.Model):
    STATUS_CHOICES = (
        ("processing", "Đang xử lý"),
        ("received_order", "Đã nhận đơn"),
        ("delivering", "Đang giao hàng"),
        ("delivered_received_payment", "Đã giao hàng và nhận tiền"),
        ("completed", "Hoàn thành"),
        ("cancelled", "Đã hủy"),
    )
    PAYMENT_METHOD_CHOICES = (
        ("COD", "Tiền mặt khi nhận hàng"),
        ("vietqr", "Chuyển khoản ngân hàng (Quét mã QR)"),
        ("momo", "MoMo (đơn hàng cũ)"),
        ("vnpay", "VNPay (đơn hàng cũ)"),
        ("transfer", "Chuyển khoản (đơn hàng cũ)"),
    )
    PAYMENT_STATUS_CHOICES = (
        ("unpaid", "Chưa thanh toán"),
        ("paid", "Đã thanh toán"),
    )

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="orders", verbose_name="Khách hàng")
    subtotal_amount = models.DecimalField(
        max_digits=14,
        decimal_places=0,
        default=0,
        verbose_name="Tiền hàng trước ưu đãi",
    )
    rank_discount_percent = models.PositiveSmallIntegerField(
        default=0,
        verbose_name="Ưu đãi hạng (%)",
    )
    rank_discount_amount = models.DecimalField(
        max_digits=14,
        decimal_places=0,
        default=0,
        verbose_name="Giảm theo hạng",
    )
    coupon = models.ForeignKey(
        Coupon,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name="Mã giảm giá",
    )
    customer_coupon = models.ForeignKey(
        CustomerCoupon,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="orders",
        verbose_name="Voucher đã đổi",
    )
    coupon_discount_amount = models.DecimalField(
        max_digits=14,
        decimal_places=0,
        default=0,
        verbose_name="Giảm theo mã",
    )
    points_redeemed = models.PositiveIntegerField(default=0, verbose_name="Điểm đã dùng")
    points_discount_amount = models.DecimalField(
        max_digits=14,
        decimal_places=0,
        default=0,
        verbose_name="Giảm bằng điểm",
    )
    customer_name = models.CharField(max_length=200, verbose_name="Tên khách hàng")
    customer_email = models.EmailField(verbose_name="Email khách hàng")
    customer_phone = models.CharField(max_length=20, verbose_name="Số điện thoại")
    customer_address = models.TextField(verbose_name="Địa chỉ giao hàng")
    total_amount = models.DecimalField(max_digits=14, decimal_places=0, verbose_name="Tổng tiền")
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, default="vietqr", verbose_name="Phương thức thanh toán")
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default="unpaid", verbose_name="Trạng thái thanh toán")
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default="processing", verbose_name="Trạng thái đơn hàng")
    customer_confirmed = models.BooleanField(default=False, verbose_name="Khách hàng xác nhận đã nhận hàng")
    transaction_id = models.CharField(max_length=100, blank=True, null=True, verbose_name="Mã giao dịch")
    paid_at = models.DateTimeField(null=True, blank=True, verbose_name="Thời gian thanh toán")
    cancel_reason = models.TextField(blank=True, verbose_name="Lý do hủy đơn hàng")
    stock_reserved = models.BooleanField(default=False, verbose_name="Đã giữ tồn kho")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ngày tạo")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Cập nhật")

    def __str__(self):
        return f"Đơn hàng #{self.id} - {self.customer_name}"

    def get_payment_method_display_name(self):
        """Return display name for payment method"""
        if self.payment_method == "COD":
            return "Tiền mặt khi nhận hàng"
        elif self.payment_method == "vietqr":
            return "Chuyển khoản ngân hàng (VietQR)"
        elif self.payment_method == "momo":
            return "MoMo (đơn hàng cũ)"
        elif self.payment_method == "transfer":
            return "Chuyển khoản"
        elif self.payment_method == "vnpay":
            return "VNPay (đơn hàng cũ)"
        return self.payment_method

    def get_payment_status_display_name(self):
        """Return display name for payment status"""
        if self.payment_status == "unpaid":
            return "Chưa thanh toán"
        elif self.payment_status == "paid":
            return "Đã thanh toán"
        return self.payment_status

    @transaction.atomic
    def save(self, *args, **kwargs):
        old_order = None
        if self.pk:
            old_order = Order.objects.filter(pk=self.pk).only(
                "payment_status", "status"
            ).first()

        if self.status == 'delivered_received_payment':
            self.payment_status = 'paid'

        if old_order and old_order.status == 'completed' and self.status != 'completed':
            raise ValueError("Không thể chuyển trạng thái đơn hàng từ Hoàn thành về trạng thái khác.")
        if (
            self.payment_status == 'paid'
            and self.paid_at is None
            and (old_order is None or old_order.payment_status != 'paid')
        ):
            self.paid_at = timezone.now()

        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            update_fields = set(update_fields)
            if self.status == 'delivered_received_payment':
                update_fields.update({"payment_status", "paid_at"})
            elif (
                self.payment_status == 'paid'
                and self.paid_at is not None
                and (old_order is None or old_order.payment_status != 'paid')
            ):
                update_fields.add("paid_at")
            kwargs["update_fields"] = update_fields
        super().save(*args, **kwargs)

    def product_names(self):
        return ", ".join(item.product_name for item in self.items.all())

    class Meta:
        verbose_name = "Đơn hàng"
        verbose_name_plural = "Đơn hàng"
        ordering = ["-created_at"]


class OrderCoupon(models.Model):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="applied_coupons",
        verbose_name="Đơn hàng",
    )
    coupon = models.ForeignKey(
        Coupon,
        on_delete=models.PROTECT,
        related_name="order_applications",
        verbose_name="Mã giảm giá",
    )
    customer_coupon = models.ForeignKey(
        CustomerCoupon,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_applications",
        verbose_name="Voucher của khách hàng",
    )
    discount_amount = models.DecimalField(
        max_digits=14,
        decimal_places=0,
        default=0,
        verbose_name="Số tiền được giảm",
    )

    class Meta:
        verbose_name = "Voucher áp dụng cho đơn hàng"
        verbose_name_plural = "Voucher áp dụng cho đơn hàng"
        constraints = [
            models.UniqueConstraint(
                fields=("order", "coupon"),
                name="unique_order_applied_coupon",
            )
        ]


class PaymentTransaction(models.Model):
    STATUS_CHOICES = (
        ("pending", "Đang chờ thanh toán"),
        ("reported", "Khách báo đã chuyển - chờ đối soát"),
        ("successful", "Thanh toán thành công"),
        ("failed", "Thanh toán thất bại"),
        ("expired", "Hết hạn"),
    )

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="payment_transactions",
        verbose_name="Đơn hàng",
    )
    request_id = models.CharField(max_length=100, unique=True, verbose_name="Mã yêu cầu")
    order_reference = models.CharField(max_length=100, unique=True, verbose_name="Mã đơn tại cổng thanh toán")
    transaction_id = models.CharField(max_length=100, blank=True, verbose_name="Mã giao dịch tại cổng thanh toán")
    proof_image = models.ImageField(
        upload_to="payment_proofs/%Y/%m/",
        blank=True,
        verbose_name="Ảnh chứng từ chuyển khoản",
    )
    amount = models.DecimalField(max_digits=14, decimal_places=0, verbose_name="Số tiền")
    checkout_url = models.URLField(max_length=1000, blank=True, verbose_name="Liên kết thanh toán")
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
        verbose_name="Trạng thái giao dịch",
    )
    result_code = models.CharField(max_length=20, blank=True, verbose_name="Mã kết quả")
    failure_reason = models.TextField(blank=True, verbose_name="Lý do thất bại")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Thời gian tạo")
    reported_at = models.DateTimeField(null=True, blank=True, verbose_name="Thời gian khách báo đã chuyển")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Thời gian hoàn tất")

    def __str__(self):
        return f"{self.order_reference} - {self.get_status_display()}"

    class Meta:
        verbose_name = "Giao dịch thanh toán"
        verbose_name_plural = "Chờ xác nhận thanh toán"
        ordering = ["-created_at"]


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items", verbose_name="Đơn hàng")
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Sản phẩm")
    product_name = models.CharField(max_length=200, verbose_name="Tên sản phẩm")
    price = models.DecimalField(max_digits=12, decimal_places=0, verbose_name="Giá bán")
    quantity = models.PositiveIntegerField(default=1, verbose_name="Số lượng")
    subtotal = models.DecimalField(max_digits=14, decimal_places=0, verbose_name="Thành tiền")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ngày tạo")

    def save(self, *args, **kwargs):
        self.subtotal = self.price * self.quantity
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product_name} x {self.quantity}"

    class Meta:
        verbose_name = "Sản phẩm đơn hàng"
        verbose_name_plural = "Sản phẩm đơn hàng"
        ordering = ["created_at"]


class LoyaltyPointTransaction(models.Model):
    TYPE_CHOICES = (
        ("earn", "Tích điểm"),
        ("redeem", "Dùng điểm"),
        ("refund", "Hoàn điểm"),
        ("exchange", "Đổi điểm lấy ưu đãi"),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="loyalty_point_transactions",
        verbose_name="Khách hàng",
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="loyalty_point_transaction",
        verbose_name="Đơn hàng",
    )
    customer_coupon = models.ForeignKey(
        CustomerCoupon,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="point_transactions",
        verbose_name="Ưu đãi đã đổi",
    )
    transaction_type = models.CharField(
        max_length=10,
        choices=TYPE_CHOICES,
        default="earn",
        verbose_name="Loại giao dịch",
    )
    points = models.IntegerField(verbose_name="Số điểm")
    qualifying_amount = models.DecimalField(
        max_digits=14,
        decimal_places=0,
        verbose_name="Giá trị đơn hàng được tính điểm",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ngày cộng điểm")

    def __str__(self):
        reference = f"đơn #{self.order_id}" if self.order_id else "không gắn đơn hàng"
        return f"{self.user.email}: {self.points:+d} điểm ({reference})"

    class Meta:
        verbose_name = "Giao dịch điểm thưởng"
        verbose_name_plural = "Giao dịch điểm thưởng"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["order", "transaction_type"],
                name="unique_loyalty_order_transaction_type",
            )
        ]


class InventoryMovement(models.Model):
    MOVEMENT_TYPES = (
        ("reservation", "Giữ hàng cho đơn"),
        ("release", "Hoàn tồn do hủy đơn"),
        ("adjustment", "Điều chỉnh tồn kho"),
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="inventory_movements",
        verbose_name="Sản phẩm",
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inventory_movements",
        verbose_name="Đơn hàng",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inventory_movements",
        verbose_name="Người thực hiện",
    )
    movement_type = models.CharField(
        max_length=20,
        choices=MOVEMENT_TYPES,
        verbose_name="Loại biến động",
    )
    quantity_change = models.IntegerField(verbose_name="Thay đổi số lượng")
    stock_after = models.PositiveIntegerField(verbose_name="Tồn sau giao dịch")
    reason = models.CharField(max_length=255, verbose_name="Lý do")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Thời gian")

    def __str__(self):
        return f"{self.product.name}: {self.quantity_change:+d} ({self.stock_after})"

    class Meta:
        verbose_name = "Lịch sử tồn kho"
        verbose_name_plural = "Lịch sử tồn kho"
        ordering = ["-created_at", "-id"]


class CustomerAIChatConversation(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="customer_ai_chat_conversations",
        verbose_name="Người dùng",
    )
    conversation_date = models.DateField(
        default=timezone.localdate,
        db_index=True,
        verbose_name="Ngày trò chuyện",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Bắt đầu lúc")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Cập nhật lúc")

    class Meta:
        verbose_name = "Cuộc trò chuyện AI khách hàng"
        verbose_name_plural = "Cuộc trò chuyện AI khách hàng"
        ordering = ["-conversation_date", "-updated_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "conversation_date"],
                name="customer_ai_user_day_uniq",
            )
        ]


class CustomerAIChatTurn(models.Model):
    conversation = models.ForeignKey(
        CustomerAIChatConversation,
        on_delete=models.CASCADE,
        related_name="turns",
        verbose_name="Cuộc trò chuyện",
    )
    question = models.TextField(verbose_name="Câu hỏi")
    answer = models.TextField(verbose_name="Câu trả lời")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Thời gian")

    class Meta:
        verbose_name = "Lượt trao đổi AI khách hàng"
        verbose_name_plural = "Lượt trao đổi AI khách hàng"
        ordering = ["created_at", "id"]


class AdminAIChatConversation(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="admin_ai_chat_conversations",
        verbose_name="Quản trị viên",
    )
    conversation_date = models.DateField(
        default=timezone.localdate,
        db_index=True,
        verbose_name="Ngày trò chuyện",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Bắt đầu lúc")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Cập nhật lúc")

    def __str__(self):
        return f"{self.user} - {self.conversation_date:%d/%m/%Y}"

    class Meta:
        verbose_name = "Cuộc trò chuyện AI quản trị"
        verbose_name_plural = "Cuộc trò chuyện AI quản trị"
        ordering = ["-conversation_date", "-updated_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "conversation_date"],
                name="admin_ai_user_day_uniq",
            )
        ]


class AdminAIChatTurn(models.Model):
    conversation = models.ForeignKey(
        AdminAIChatConversation,
        on_delete=models.CASCADE,
        related_name="turns",
        verbose_name="Cuộc trò chuyện",
    )
    question = models.TextField(verbose_name="Câu hỏi")
    answer = models.TextField(verbose_name="Câu trả lời")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Thời gian")

    def __str__(self):
        return f"{self.created_at:%H:%M} - {self.question[:60]}"

    class Meta:
        verbose_name = "Lượt trao đổi AI quản trị"
        verbose_name_plural = "Lượt trao đổi AI quản trị"
        ordering = ["created_at", "id"]
