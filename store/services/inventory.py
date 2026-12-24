import uuid

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from store.models import (
    Coupon,
    CustomerCoupon,
    InventoryMovement,
    LoyaltyPointTransaction,
    Order,
    OrderItem,
    PaymentTransaction,
    Product,
    User,
)
from store.services.loyalty import (
    POINT_REDEMPTION_CAP_PERCENT,
    POINT_REDEMPTION_MAX_AMOUNT,
    POINT_REDEMPTION_MAX_POINTS,
    get_checkout_benefits,
    get_rank_for_spend,
)


class InsufficientStock(Exception):
    def __init__(self, product_name, requested, available):
        self.product_name = product_name
        self.requested = requested
        self.available = available
        super().__init__(
            f"{product_name}: cần {requested}, hiện chỉ còn {available} sản phẩm."
        )


def _record_movement(product, quantity_change, movement_type, reason, order=None, actor=None):
    InventoryMovement.objects.create(
        product=product,
        order=order,
        created_by=actor if getattr(actor, "is_authenticated", False) else None,
        movement_type=movement_type,
        quantity_change=quantity_change,
        stock_after=product.stock_quantity,
        reason=reason,
    )


def get_checkout_coupon(
    user,
    coupon_code,
    subtotal_amount,
    *,
    products=None,
    requested_quantities=None,
    lock=False,
):
    normalized_code = (coupon_code or "").strip().upper()
    if not normalized_code:
        return None, None

    coupons = Coupon.objects
    if lock:
        coupons = coupons.select_for_update()
    coupon = coupons.filter(code=normalized_code).first()
    now = timezone.now()
    if not coupon or not coupon.is_active:
        raise ValueError("Mã giảm giá không hợp lệ hoặc đã ngừng hoạt động.")
    if coupon.starts_at and now < coupon.starts_at:
        raise ValueError("Mã giảm giá chưa đến thời gian sử dụng.")
    if coupon.ends_at and now > coupon.ends_at:
        raise ValueError("Mã giảm giá đã hết hạn.")

    customer_coupons = CustomerCoupon.objects
    if lock:
        customer_coupons = customer_coupons.select_for_update()
    customer_coupon = None
    if coupon.points_cost is not None:
        customer_coupon = customer_coupons.filter(
            user=user,
            coupon=coupon,
            status="available",
        ).first()
        if not customer_coupon:
            raise ValueError("Bạn chưa đổi hoặc đã sử dụng voucher này.")
        if (
            coupon.usage_limit is not None
            and coupon.uses_count >= coupon.usage_limit
        ):
            raise ValueError("Mã giảm giá đã hết lượt sử dụng.")
    elif coupon.usage_limit is not None:
        reserved_vouchers = CustomerCoupon.objects.filter(
            coupon=coupon,
            status="available",
        ).count()
        if coupon.uses_count + reserved_vouchers >= coupon.usage_limit:
            raise ValueError("Mã giảm giá đã hết lượt sử dụng.")

    minimum_order_amount = subtotal_amount
    if coupon.applicable_category:
        if products is None or requested_quantities is None:
            raise ValueError(
                "Không thể kiểm tra danh mục áp dụng của mã giảm giá. Vui lòng tải lại trang."
            )
        eligible_subtotal = sum(
            product.price * requested_quantities[product.pk]
            for product in products
            if product.category == coupon.applicable_category
            and product.pk in requested_quantities
        )
        if eligible_subtotal <= 0:
            category_label = coupon.get_applicable_category_display()
            raise ValueError(f"Mã giảm giá chỉ áp dụng cho sản phẩm thuộc danh mục {category_label}.")
        minimum_order_amount = eligible_subtotal

    if minimum_order_amount < coupon.minimum_order_amount:
        condition_subject = (
            f"sản phẩm thuộc danh mục {coupon.get_applicable_category_display()}"
            if coupon.applicable_category
            else "đơn hàng"
        )
        raise ValueError(
            f"{condition_subject.capitalize()} cần đạt tối thiểu "
            f"{coupon.minimum_order_amount:,.0f}đ "
            "để dùng mã này."
        )
    return coupon, customer_coupon


def calculate_coupon_discount(coupon, amount_after_rank):
    amount_after_rank = int(amount_after_rank)
    if coupon.discount_type == "percent":
        discount_amount = amount_after_rank * coupon.discount_value // 100
        if coupon.maximum_discount_amount is not None:
            discount_amount = min(
                discount_amount,
                int(coupon.maximum_discount_amount),
            )
    else:
        discount_amount = coupon.discount_value
    return min(discount_amount, amount_after_rank)


def preview_checkout_coupon(*, user, coupon_code, subtotal_amount, items=None):
    if not (coupon_code or "").strip():
        return 0
    requested_quantities = {}
    products = None
    if items is not None:
        for product_id, quantity in items:
            requested_quantities[product_id] = (
                requested_quantities.get(product_id, 0) + quantity
            )
        products = Product.objects.in_bulk(requested_quantities)
        if len(products) != len(requested_quantities):
            raise ValueError("Một hoặc nhiều sản phẩm trong giỏ hàng không còn tồn tại.")
        subtotal_amount = sum(
            products[product_id].price * quantity
            for product_id, quantity in requested_quantities.items()
        )

    coupon, _ = get_checkout_coupon(
        user,
        coupon_code,
        subtotal_amount,
        products=list(products.values()) if products is not None else None,
        requested_quantities=requested_quantities if products is not None else None,
    )
    benefits = get_checkout_benefits(user, subtotal_amount)
    discount_base = benefits["amount_after_rank_discount"]
    if coupon.applicable_category:
        eligible_subtotal = sum(
            product.price * requested_quantities[product.pk]
            for product in products.values()
            if product.category == coupon.applicable_category
        )
        rank_discount_on_category = (
            eligible_subtotal * benefits["current_rank"]["discount_percent"] // 100
        )
        discount_base = eligible_subtotal - rank_discount_on_category
    return calculate_coupon_discount(
        coupon,
        discount_base,
    )


@transaction.atomic
def adjust_product_stock(product_id, quantity_change, reason, actor=None):
    product = Product.objects.select_for_update().get(pk=product_id)
    if not quantity_change:
        raise ValueError("Số lượng điều chỉnh phải khác 0.")

    updated_stock = product.stock_quantity + quantity_change
    if updated_stock < 0:
        raise InsufficientStock(product.name, abs(quantity_change), product.stock_quantity)

    product.stock_quantity = updated_stock
    product.save(update_fields=["stock_quantity", "updated_at"])
    _record_movement(
        product,
        quantity_change,
        "adjustment",
        reason.strip(),
        actor=actor,
    )
    return product


@transaction.atomic
def create_order_with_stock(
    *,
    user,
    customer_name,
    customer_email,
    customer_phone,
    customer_address,
    payment_method,
    items,
    coupon_code="",
    points_to_redeem=0,
):
    if isinstance(points_to_redeem, bool) or not str(points_to_redeem).strip().isdigit():
        raise ValueError("Số điểm sử dụng không hợp lệ.")
    points_to_redeem = int(points_to_redeem)
    if points_to_redeem < 0:
        raise ValueError("Số điểm sử dụng không hợp lệ.")

    locked_user = User.objects.select_for_update().get(pk=user.pk)
    requested_quantities = {}
    for product_id, quantity in items:
        if quantity < 1:
            raise ValueError("Số lượng sản phẩm phải lớn hơn 0.")
        requested_quantities[product_id] = requested_quantities.get(product_id, 0) + quantity

    products = list(
        Product.objects.select_for_update()
        .filter(pk__in=requested_quantities)
        .order_by("pk")
    )
    products_by_id = {product.pk: product for product in products}
    for product_id, quantity in requested_quantities.items():
        product = products_by_id.get(product_id)
        if product is None:
            raise Product.DoesNotExist(f"Sản phẩm #{product_id} không tồn tại.")
        if product.stock_quantity < quantity:
            raise InsufficientStock(product.name, quantity, product.stock_quantity)

    subtotal_amount = sum(
        product.price * requested_quantities[product.pk]
        for product in products
    )
    coupon = None
    customer_coupon = None
    normalized_coupon_code = (coupon_code or "").strip().upper()
    if normalized_coupon_code and points_to_redeem:
        raise ValueError("Bạn chỉ có thể dùng điểm hoặc mã giảm giá trên cùng một đơn hàng.")

    if normalized_coupon_code:
        coupon, customer_coupon = get_checkout_coupon(
            locked_user,
            normalized_coupon_code,
            subtotal_amount,
            products=products,
            requested_quantities=requested_quantities,
            lock=True,
        )

    lifetime_spend = Order.objects.filter(
        user=locked_user,
        status="completed",
    ).aggregate(total=Sum("total_amount"))["total"] or 0
    rank = get_rank_for_spend(lifetime_spend)
    rank_discount_amount = int(subtotal_amount) * rank["discount_percent"] // 100
    remaining_amount = int(subtotal_amount) - rank_discount_amount
    coupon_discount_amount = 0
    points_discount_amount = 0

    if coupon:
        coupon_discount_base = remaining_amount
        if coupon.applicable_category:
            eligible_subtotal = sum(
                product.price * requested_quantities[product.pk]
                for product in products
                if product.category == coupon.applicable_category
            )
            category_rank_discount = (
                eligible_subtotal * rank["discount_percent"] // 100
            )
            coupon_discount_base = eligible_subtotal - category_rank_discount
        coupon_discount_amount = calculate_coupon_discount(
            coupon,
            coupon_discount_base,
        )
    elif points_to_redeem:
        point_balance = LoyaltyPointTransaction.objects.filter(
            user=locked_user,
        ).aggregate(total=Sum("points"))["total"] or 0
        max_redeem_amount = min(
            int(subtotal_amount) * POINT_REDEMPTION_CAP_PERCENT // 100,
            POINT_REDEMPTION_MAX_AMOUNT,
            remaining_amount,
        )
        max_redeemable_points = min(
            max(0, point_balance),
            max_redeem_amount // 100,
            POINT_REDEMPTION_MAX_POINTS,
        )
        if points_to_redeem > max_redeemable_points:
            raise ValueError(
                f"Bạn có thể dùng tối đa {max_redeemable_points:,} điểm cho đơn hàng này."
            )
        points_discount_amount = points_to_redeem * 100

    total_amount = (
        int(subtotal_amount)
        - rank_discount_amount
        - coupon_discount_amount
        - points_discount_amount
    )
    if total_amount <= 0:
        raise ValueError("Tổng thanh toán sau ưu đãi phải lớn hơn 0đ.")

    order = Order.objects.create(
        user=locked_user,
        subtotal_amount=subtotal_amount,
        rank_discount_percent=rank["discount_percent"],
        rank_discount_amount=rank_discount_amount,
        coupon=coupon,
        customer_coupon=customer_coupon,
        coupon_discount_amount=coupon_discount_amount,
        points_redeemed=points_to_redeem,
        points_discount_amount=points_discount_amount,
        customer_name=customer_name,
        customer_email=customer_email,
        customer_phone=customer_phone,
        customer_address=customer_address,
        total_amount=total_amount,
        payment_method=payment_method,
        payment_status="unpaid",
        status="processing",
        stock_reserved=True,
    )

    if points_to_redeem:
        LoyaltyPointTransaction.objects.create(
            user=locked_user,
            order=order,
            transaction_type="redeem",
            points=-points_to_redeem,
            qualifying_amount=order.total_amount,
        )
    if coupon:
        coupon.uses_count += 1
        coupon.save(update_fields=["uses_count"])
    if customer_coupon:
        customer_coupon.status = "redeemed"
        customer_coupon.save(update_fields=["status"])

    for product in products:
        quantity = requested_quantities[product.pk]
        product.stock_quantity -= quantity
        product.save(update_fields=["stock_quantity", "updated_at"])
        OrderItem.objects.create(
            order=order,
            product=product,
            product_name=product.name,
            price=product.price,
            quantity=quantity,
            subtotal=product.price * quantity,
        )
        _record_movement(
            product,
            -quantity,
            "reservation",
            f"Giữ hàng cho đơn #{order.pk}",
            order=order,
        )

    if payment_method == "vietqr":
        reference = uuid.uuid4().hex[:12].upper()
        PaymentTransaction.objects.create(
            order=order,
            request_id=f"VQ-{uuid.uuid4().hex}",
            order_reference=f"VQ{order.pk}-{reference}",
            amount=order.total_amount,
            status="pending",
            result_code="CHECKOUT_CREATED",
        )

    return order


@transaction.atomic
def reserve_order_stock(order_id, actor=None):
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.stock_reserved:
        return False

    quantities = {}
    for item in order.items.order_by("product_id", "pk"):
        if item.product_id is not None:
            quantities[item.product_id] = quantities.get(item.product_id, 0) + item.quantity
    if not quantities:
        raise ValueError(f"Đơn hàng #{order.pk} không có sản phẩm để giữ tồn kho.")

    products = list(
        Product.objects.select_for_update()
        .filter(pk__in=quantities)
        .order_by("pk")
    )
    products_by_id = {product.pk: product for product in products}
    for product_id, quantity in quantities.items():
        product = products_by_id.get(product_id)
        if product is None:
            raise Product.DoesNotExist(f"Sản phẩm #{product_id} không tồn tại.")
        if product.stock_quantity < quantity:
            raise InsufficientStock(product.name, quantity, product.stock_quantity)

    for product in products:
        quantity = quantities[product.pk]
        product.stock_quantity -= quantity
        product.save(update_fields=["stock_quantity", "updated_at"])
        _record_movement(
            product,
            -quantity,
            "reservation",
            f"Giữ lại hàng cho đơn #{order.pk}",
            order=order,
            actor=actor,
        )

    order.stock_reserved = True
    order.save(update_fields=["stock_reserved", "updated_at"])
    return True


@transaction.atomic
def release_order_stock(order_id, reason):
    order = Order.objects.select_for_update().get(pk=order_id)
    if not order.stock_reserved:
        return False

    quantities = {}
    for item in order.items.order_by("product_id", "pk"):
        if item.product_id is not None:
            quantities[item.product_id] = quantities.get(item.product_id, 0) + item.quantity

    products = list(
        Product.objects.select_for_update()
        .filter(pk__in=quantities)
        .order_by("pk")
    )
    for product in products:
        quantity = quantities[product.pk]
        product.stock_quantity += quantity
        product.save(update_fields=["stock_quantity", "updated_at"])
        _record_movement(
            product,
            quantity,
            "release",
            reason,
            order=order,
        )

    order.stock_reserved = False
    order.save(update_fields=["stock_reserved", "updated_at"])
    return True


@transaction.atomic
def finalize_order_stock(order_id):
    order = Order.objects.select_for_update().get(pk=order_id)
    if not order.stock_reserved:
        return False
    order.stock_reserved = False
    order.save(update_fields=["stock_reserved", "updated_at"])
    return True
