from django.db import models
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
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Ng\u00e0y t\u1ea1o")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Ng\u00e0y c\u1eadp nh\u1eadt")

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "S\u1ea3n ph\u1ea9m"
        verbose_name_plural = "S\u1ea3n ph\u1ea9m"
        ordering = ["-created_at"]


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
