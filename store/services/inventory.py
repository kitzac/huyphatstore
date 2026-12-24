import uuid

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from store.models import (
    Coupon,
    CustomerCoupon,
    InventoryMovement,
    LoyaltyPointTransaction,
    Order,
    OrderCoupon,
    OrderItem,
    PaymentTransaction,
    Product,
    User,
)
from store.services.loyalty import get_rank_for_spend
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
    customer_coupon_id=None,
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
    if coupon.is_recommendation_voucher and not coupon.recommendation_product_id:
        raise ValueError("Voucher gợi ý không còn gắn với sản phẩm áp dụng.")

    requires_claim = (
        coupon.points_cost is not None
        or coupon.is_recommendation_voucher
    )
    if requires_claim or customer_coupon_id is not None:
        customer_coupon_queryset = customer_coupons.filter(
            user=user,
            coupon=coupon,
            status="available",
        )
        if customer_coupon_id is not None:
            customer_coupon_queryset = customer_coupon_queryset.filter(
                pk=customer_coupon_id,
            )
        if coupon.is_recommendation_voucher:
            customer_coupon_queryset = customer_coupon_queryset.filter(
                recommendation_product_id=coupon.recommendation_product_id,
                expires_at__gt=now,
            )
            customer_coupon = customer_coupon_queryset.first()
        else:
            customer_coupon = customer_coupon_queryset.filter(
                Q(expires_at__isnull=True) | Q(expires_at__gt=now)
            ).first()
        if not customer_coupon:
            if coupon.is_recommendation_voucher:
                raise ValueError("Bạn chưa nhận voucher này hoặc voucher đã hết hạn/được sử dụng.")
            raise ValueError("Bạn chưa đổi hoặc đã sử dụng voucher này.")

    if coupon.recommendation_product_id:
        if products is None or requested_quantities is None:
            raise ValueError(
                "Không thể kiểm tra sản phẩm áp dụng của voucher. Vui lòng tải lại trang."
            )
        recommendation_product = next(
            (
                product
                for product in products
                if product.pk == coupon.recommendation_product_id
            ),
            None,
        )
        if not recommendation_product:
            raise ValueError(
                f"Mã giảm giá chỉ áp dụng cho sản phẩm "
                f"{coupon.recommendation_product.name}."
            )
        minimum_order_amount = (
            recommendation_product.price
            * requested_quantities[recommendation_product.pk]
        )
    elif coupon.applicable_category:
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
    if not coupon.recommendation_product_id and not coupon.applicable_category:
        minimum_order_amount = subtotal_amount

    if coupon.usage_limit is not None:
        if requires_claim or customer_coupon_id is not None:
            limit_reached = coupon.uses_count >= coupon.usage_limit
        else:
            reserved_vouchers = CustomerCoupon.objects.filter(
                coupon=coupon,
                status="available",
            ).count()
            limit_reached = coupon.uses_count + reserved_vouchers >= coupon.usage_limit
        if limit_reached:
            raise ValueError("Mã giảm giá đã hết lượt sử dụng.")

    customer_usage_count = (
        Order.objects.filter(user=user)
        .filter(Q(coupon=coupon) | Q(applied_coupons__coupon=coupon))
        .exclude(status="cancelled")
        .distinct()
        .count()
    )
    if customer_usage_count >= coupon.max_exchange_per_user:
        raise ValueError("Bạn đã đạt giới hạn sử dụng mã giảm giá này.")

    if minimum_order_amount < coupon.minimum_order_amount:
        if coupon.recommendation_product_id:
            condition_subject = f"sản phẩm {coupon.recommendation_product.name}"
        elif coupon.applicable_category:
            condition_subject = f"sản phẩm thuộc danh mục {coupon.get_applicable_category_display()}"
        else:
            condition_subject = "đơn hàng"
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


def get_checkout_coupon_applications(
    *,
    user,
    coupon_code,
    subtotal_amount,
    products,
    requested_quantities,
    lock=False,
    auto_apply_saved=True,
    customer_coupon_ids=None,
):
    candidates = []
    now = timezone.now()
    if customer_coupon_ids is not None:
        selected_ids = list(customer_coupon_ids)
        if any(
            isinstance(customer_coupon_id, bool)
            or not str(customer_coupon_id).isdigit()
            or int(customer_coupon_id) < 1
            for customer_coupon_id in selected_ids
        ):
            raise ValueError("Danh sách voucher đã chọn không hợp lệ.")
        selected_ids = list(dict.fromkeys(int(pk) for pk in selected_ids))
        selected_coupons = CustomerCoupon.objects.filter(
            user=user,
            status="available",
            pk__in=selected_ids,
        ).select_related("coupon", "recommendation_product")
        if lock:
            selected_coupons = selected_coupons.select_for_update().order_by("pk")
        selected_by_id = {
            customer_coupon.pk: customer_coupon
            for customer_coupon in selected_coupons
        }
        if len(selected_by_id) != len(selected_ids):
            raise ValueError(
                "Một hoặc nhiều voucher đã chọn không còn khả dụng trong tài khoản."
            )
        candidates.extend(
            (
                selected_by_id[customer_coupon_id].coupon.code,
                True,
                customer_coupon_id,
            )
            for customer_coupon_id in selected_ids
        )
    elif auto_apply_saved:
        customer_coupons = CustomerCoupon.objects.filter(
            user=user,
            status="available",
            coupon__is_active=True,
        ).filter(
            Q(coupon__starts_at__isnull=True) | Q(coupon__starts_at__lte=now),
            Q(coupon__ends_at__isnull=True) | Q(coupon__ends_at__gte=now),
            Q(expires_at__isnull=True) | Q(expires_at__gt=now),
        ).select_related(
            "coupon",
            "recommendation_product",
        ).order_by("-created_at", "-id")
        if lock:
            customer_coupons = customer_coupons.select_for_update()
        candidates.extend(
            (customer_coupon.coupon.code, False, customer_coupon.pk)
            for customer_coupon in customer_coupons
        )

    normalized_manual_code = (coupon_code or "").strip().upper()
    if normalized_manual_code:
        candidates.append((normalized_manual_code, True, None))

    if lock:
        coupon_ids = Coupon.objects.filter(
            code__in={code for code, _, _ in candidates}
        ).order_by("pk").values_list("pk", flat=True)
        list(
            Coupon.objects.select_for_update()
            .filter(pk__in=coupon_ids)
            .order_by("pk")
        )

    applications = []
    applied_coupon_ids = set()
    attempted_auto_codes = set()
    for candidate_code, must_succeed, customer_coupon_id in candidates:
        if not must_succeed and candidate_code in attempted_auto_codes:
            continue
        if not must_succeed:
            attempted_auto_codes.add(candidate_code)
        try:
            coupon, customer_coupon = get_checkout_coupon(
                user,
                candidate_code,
                subtotal_amount,
                products=products,
                requested_quantities=requested_quantities,
                lock=lock,
                customer_coupon_id=customer_coupon_id,
            )
        except ValueError:
            if must_succeed:
                raise
            continue

        if coupon.pk in applied_coupon_ids:
            continue
        applied_coupon_ids.add(coupon.pk)
        applications.append((coupon, customer_coupon))

    return applications


def _calculate_coupon_discounts(
    *,
    coupon_applications,
    products,
    requested_quantities,
    subtotal_amount,
    rank,
):
    products_by_id = {product.pk: product for product in products}
    item_subtotals = {
        product.pk: int(product.price) * requested_quantities[product.pk]
        for product in products
    }
    discounts_by_product = {product_id: 0 for product_id in item_subtotals}
    application_discounts = []

    for coupon, customer_coupon in coupon_applications:
        if not products:
            coupon_discount_amount = calculate_coupon_discount(
                coupon,
                max(
                    0,
                    int(subtotal_amount)
                    - int(subtotal_amount) * rank["discount_percent"] // 100
                    - sum(
                        application["discount_amount"]
                        for application in application_discounts
                    ),
                ),
            )
            if not coupon_discount_amount:
                continue
            application_discounts.append({
                "coupon": coupon,
                "customer_coupon": customer_coupon,
                "discount_amount": coupon_discount_amount,
            })
            continue

        if coupon.recommendation_product_id:
            eligible_product_ids = (
                [coupon.recommendation_product_id]
                if coupon.recommendation_product_id in item_subtotals
                else []
            )
        elif coupon.applicable_category:
            eligible_product_ids = [
                product_id
                for product_id, product in products_by_id.items()
                if product.category == coupon.applicable_category
            ]
        else:
            eligible_product_ids = list(item_subtotals)

        eligible_subtotal = sum(
            item_subtotals[product_id]
            for product_id in eligible_product_ids
        )
        rank_discount_for_scope = (
            eligible_subtotal * rank["discount_percent"] // 100
        )
        previously_applied = sum(
            discounts_by_product[product_id]
            for product_id in eligible_product_ids
        )
        scope_remaining = max(
            0,
            eligible_subtotal - rank_discount_for_scope - previously_applied,
        )
        actual_remaining = sum(
            max(
                0,
                item_subtotals[product_id]
                - item_subtotals[product_id] * rank["discount_percent"] // 100
                - discounts_by_product[product_id],
            )
            for product_id in eligible_product_ids
        )
        discount_base = min(scope_remaining, actual_remaining)
        discount_amount = calculate_coupon_discount(coupon, discount_base)
        if not discount_amount:
            continue
        discount_left = discount_amount
        for product_id in sorted(eligible_product_ids):
            item_remaining = max(
                0,
                item_subtotals[product_id]
                - item_subtotals[product_id] * rank["discount_percent"] // 100
                - discounts_by_product[product_id],
            )
            item_discount = min(item_remaining, discount_left)
            discounts_by_product[product_id] += item_discount
            discount_left -= item_discount
            if discount_left == 0:
                break

        application_discounts.append({
            "coupon": coupon,
            "customer_coupon": customer_coupon,
            "discount_amount": discount_amount,
        })

    rank_discount_amount = (
        int(sum(item_subtotals.values()) if products else subtotal_amount)
        * rank["discount_percent"]
        // 100
    )
    coupon_budget = max(
        0,
        int(sum(item_subtotals.values()) if products else subtotal_amount)
        - rank_discount_amount,
    )
    excess_discount = max(
        0,
        sum(
            application["discount_amount"]
            for application in application_discounts
        )
        - coupon_budget,
    )
    for application in reversed(application_discounts):
        reduction = min(application["discount_amount"], excess_discount)
        application["discount_amount"] -= reduction
        excess_discount -= reduction
        if not excess_discount:
            break
    application_discounts = [
        application
        for application in application_discounts
        if application["discount_amount"] > 0
    ]

    return sum(
        application["discount_amount"]
        for application in application_discounts
    ), application_discounts


def _calculate_checkout_discounts(
    *,
    user,
    coupon_applications,
    products,
    requested_quantities,
    subtotal_amount,
    points_to_redeem,
    rank,
):
    coupon_discount_amount, application_discounts = _calculate_coupon_discounts(
        coupon_applications=coupon_applications,
        products=products,
        requested_quantities=requested_quantities,
        subtotal_amount=subtotal_amount,
        rank=rank,
    )
    rank_discount_amount = (
        int(subtotal_amount) * rank["discount_percent"] // 100
    )
    remaining_amount = max(
        0,
        int(subtotal_amount)
        - rank_discount_amount
        - coupon_discount_amount,
    )

    if isinstance(points_to_redeem, bool) or not str(points_to_redeem).strip().isdigit():
        raise ValueError("Số điểm sử dụng không hợp lệ.")
    points_to_redeem = int(points_to_redeem)
    if points_to_redeem < 0:
        raise ValueError("Số điểm sử dụng không hợp lệ.")

    point_balance = LoyaltyPointTransaction.objects.filter(
        user=user,
    ).aggregate(total=Sum("points"))["total"] or 0
    max_redeemable_points = min(
        max(0, point_balance),
        max(0, (remaining_amount + 99) // 100),
    )
    if points_to_redeem > max_redeemable_points:
        raise ValueError(
            f"Bạn có thể dùng tối đa {max_redeemable_points:,} điểm cho đơn hàng này."
        )
    points_discount_amount = min(points_to_redeem * 100, remaining_amount)
    total_amount = remaining_amount - points_discount_amount

    return {
        "rank_discount_amount": rank_discount_amount,
        "coupon_discount_amount": coupon_discount_amount,
        "application_discounts": application_discounts,
        "points_redeemed": points_to_redeem,
        "points_discount_amount": points_discount_amount,
        "max_redeemable_points": max_redeemable_points,
        "total_amount": total_amount,
    }


def preview_checkout_benefits(
    *,
    user,
    coupon_code="",
    points_to_redeem=0,
    subtotal_amount,
    items=None,
    customer_coupon_ids=None,
):
    requested_quantities = {}
    products = []
    if items is not None:
        for product_id, quantity in items:
            requested_quantities[product_id] = (
                requested_quantities.get(product_id, 0) + quantity
            )
        products_by_id = Product.objects.in_bulk(requested_quantities)
        if len(products_by_id) != len(requested_quantities):
            raise ValueError("Một hoặc nhiều sản phẩm trong giỏ hàng không còn tồn tại.")
        products = list(products_by_id.values())
        subtotal_amount = sum(
            int(products_by_id[product_id].price) * quantity
            for product_id, quantity in requested_quantities.items()
        )

    lifetime_spend = Order.objects.filter(
        user=user,
        status="completed",
    ).aggregate(total=Sum("total_amount"))["total"] or 0
    rank = get_rank_for_spend(lifetime_spend)
    coupon_applications = get_checkout_coupon_applications(
        user=user,
        coupon_code=coupon_code,
        subtotal_amount=subtotal_amount,
        products=products or None,
        requested_quantities=requested_quantities or None,
        customer_coupon_ids=customer_coupon_ids,
    )
    discounts = _calculate_checkout_discounts(
        user=user,
        coupon_applications=coupon_applications,
        products=products,
        requested_quantities=requested_quantities,
        subtotal_amount=subtotal_amount,
        points_to_redeem=points_to_redeem,
        rank=rank,
    )
    discounts["applied_coupons"] = [
        {
            "code": application["coupon"].code,
            "title": application["coupon"].title,
            "discount_amount": application["discount_amount"],
        }
        for application in discounts["application_discounts"]
    ]
    return discounts


def preview_checkout_coupon(*, user, coupon_code, subtotal_amount, items=None):
    return preview_checkout_benefits(
        user=user,
        coupon_code=coupon_code,
        subtotal_amount=subtotal_amount,
        items=items,
    )["coupon_discount_amount"]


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
    auto_apply_saved_coupons=True,
    customer_coupon_ids=None,
):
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
    lifetime_spend = Order.objects.filter(
        user=locked_user,
        status="completed",
    ).aggregate(total=Sum("total_amount"))["total"] or 0
    rank = get_rank_for_spend(lifetime_spend)
    coupon_applications = get_checkout_coupon_applications(
        user=locked_user,
        coupon_code=coupon_code,
        subtotal_amount=subtotal_amount,
        products=products,
        requested_quantities=requested_quantities,
        lock=True,
        auto_apply_saved=auto_apply_saved_coupons,
        customer_coupon_ids=customer_coupon_ids,
    )
    discounts = _calculate_checkout_discounts(
        user=locked_user,
        coupon_applications=coupon_applications,
        products=products,
        requested_quantities=requested_quantities,
        subtotal_amount=subtotal_amount,
        points_to_redeem=points_to_redeem,
        rank=rank,
    )
    if discounts["total_amount"] < 0 or (
        discounts["total_amount"] == 0
        and discounts["points_redeemed"] == 0
    ):
        raise ValueError("Tổng thanh toán sau ưu đãi phải lớn hơn 0đ.")

    first_application = (
        discounts["application_discounts"][0]
        if discounts["application_discounts"]
        else None
    )
    order = Order.objects.create(
        user=locked_user,
        subtotal_amount=subtotal_amount,
        rank_discount_percent=rank["discount_percent"],
        rank_discount_amount=discounts["rank_discount_amount"],
        coupon=first_application["coupon"] if first_application else None,
        customer_coupon=(
            first_application["customer_coupon"] if first_application else None
        ),
        coupon_discount_amount=discounts["coupon_discount_amount"],
        points_redeemed=discounts["points_redeemed"],
        points_discount_amount=discounts["points_discount_amount"],
        customer_name=customer_name,
        customer_email=customer_email,
        customer_phone=customer_phone,
        customer_address=customer_address,
        total_amount=discounts["total_amount"],
        payment_method=payment_method,
        payment_status="paid" if discounts["total_amount"] == 0 else "unpaid",
        status="processing",
        stock_reserved=True,
    )

    if discounts["points_redeemed"]:
        LoyaltyPointTransaction.objects.create(
            user=locked_user,
            order=order,
            transaction_type="redeem",
            points=-discounts["points_redeemed"],
            qualifying_amount=order.total_amount,
        )
    OrderCoupon.objects.bulk_create([
        OrderCoupon(
            order=order,
            coupon=application["coupon"],
            customer_coupon=application["customer_coupon"],
            discount_amount=application["discount_amount"],
        )
        for application in discounts["application_discounts"]
    ])
    for application in discounts["application_discounts"]:
        coupon = application["coupon"]
        coupon.uses_count += 1
        coupon.save(update_fields=["uses_count"])
        customer_coupon = application["customer_coupon"]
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
