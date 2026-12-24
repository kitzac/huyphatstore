import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone

from store.models import Coupon, CustomerCoupon, Product, ProductView, User


RECOMMENDATION_LIMIT = 5
PERSONALIZED_RECOMMENDATION_LIMIT = 2
VOUCHER_VIEW_THRESHOLD = 3


def recommendation_voucher_terms(price):
    if price < 5_000_000:
        return 5, 500_000
    if price <= 10_000_000:
        return 10, 1_000_000
    return 15, 1_500_000


def ensure_recommendation_voucher(product):
    discount_value, maximum_discount_amount = recommendation_voucher_terms(product.price)
    for _ in range(3):
        try:
            coupon, _created = Coupon.objects.get_or_create(
                recommendation_product=product,
                defaults={
                    "code": f"GOIY-{product.pk}-{secrets.token_hex(4).upper()}",
                    "title": "Voucher gợi ý sản phẩm",
                    "description": f"Ưu đãi dành riêng cho sản phẩm {product.name}.",
                    "is_recommendation_voucher": True,
                    "discount_type": "percent",
                    "discount_value": discount_value,
                    "minimum_order_amount": product.price,
                    "maximum_discount_amount": maximum_discount_amount,
                    "is_active": True,
                },
            )
        except IntegrityError:
            coupon = Coupon.objects.filter(recommendation_product=product).first()
            if coupon:
                return coupon
            continue

        if not coupon.is_recommendation_voucher:
            coupon.is_recommendation_voucher = True
            coupon.title = "Voucher gợi ý sản phẩm"
            coupon.save(update_fields=["is_recommendation_voucher", "title"])
        return coupon

    raise IntegrityError("Không thể tạo mã voucher duy nhất cho sản phẩm.")


def record_product_view(user, product):
    with transaction.atomic():
        product_view, created = ProductView.objects.get_or_create(
            user=user,
            product=product,
            defaults={"recommendation_view_count": 1},
        )
        if not created:
            ProductView.objects.filter(pk=product_view.pk).update(
                view_count=F("view_count") + 1,
                recommendation_view_count=F("recommendation_view_count") + 1,
                last_viewed_at=timezone.now(),
            )
            product_view.refresh_from_db(
                fields=("view_count", "recommendation_view_count", "last_viewed_at")
            )

    if product_view.view_count >= VOUCHER_VIEW_THRESHOLD:
        ensure_recommendation_voucher(product)
    return product_view


def claim_recommendation_voucher(user, product):
    product_view = ProductView.objects.filter(user=user, product=product).first()
    if not product_view or product_view.view_count < VOUCHER_VIEW_THRESHOLD:
        raise ValueError("Hãy xem sản phẩm ít nhất 3 lần để nhận ưu đãi riêng.")

    coupon = ensure_recommendation_voucher(product)
    if not coupon.is_active:
        raise ValueError("Voucher gợi ý cho sản phẩm này hiện không hoạt động.")

    now = timezone.now()
    try:
        with transaction.atomic():
            coupon = Coupon.objects.select_for_update().get(pk=coupon.pk)
            customer_coupon = CustomerCoupon.objects.select_for_update().filter(
                user=user,
                recommendation_product=product,
            ).first()
            if customer_coupon:
                if (
                    customer_coupon.status in ("available", "expired")
                    and customer_coupon.expires_at
                    and customer_coupon.expires_at <= now
                ):
                    customer_coupon.status = "available"
                    customer_coupon.expires_at = now + timedelta(hours=24)
                    customer_coupon.save(update_fields=["status", "expires_at"])
                    return customer_coupon, True
                return customer_coupon, False

            customer_coupon = CustomerCoupon.objects.create(
                user=user,
                coupon=coupon,
                recommendation_product=product,
                expires_at=now + timedelta(hours=24),
            )
            return customer_coupon, True
    except IntegrityError:
        customer_coupon = CustomerCoupon.objects.get(
            user=user,
            recommendation_product=product,
        )
        return customer_coupon, False


def get_personalized_recommendations(user, limit=RECOMMENDATION_LIMIT):
    personalized_limit = min(limit, PERSONALIZED_RECOMMENDATION_LIMIT)
    history = list(
        ProductView.objects.filter(
            user=user,
            recommendation_view_count__gt=0,
        )
        .select_related("product")
        .order_by("-recommendation_view_count", "-last_viewed_at", "-pk")[:personalized_limit]
    )

    result = []
    ranked_product_ids = set()
    for product_view in history:
        product = product_view.product
        ranked_product_ids.add(product.pk)
        eligible_for_voucher = (
            product_view.view_count >= VOUCHER_VIEW_THRESHOLD
        )
        coupon = ensure_recommendation_voucher(product) if eligible_for_voucher else None
        result.append({
            "product": product,
            "view_count": product_view.view_count,
            "highlighted": bool(coupon and coupon.is_active),
            "voucher": coupon if coupon and coupon.is_active else None,
        })

    if len(result) < limit:
        fallback_products = (
            Product.objects.exclude(pk__in=ranked_product_ids)
            .order_by("?")[: limit - len(result)]
        )
        for product in fallback_products:
            ranked_product_ids.add(product.pk)
            result.append({
                "product": product,
                "view_count": 0,
                "highlighted": False,
                "voucher": None,
            })

    now = timezone.now()
    saved_product_ids = set(
        CustomerCoupon.objects.filter(
            user=user,
            recommendation_product_id__in=ranked_product_ids,
            status="available",
            coupon__is_active=True,
        )
        .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        .values_list("recommendation_product_id", flat=True)
    )
    for recommendation in result:
        recommendation["voucher_saved"] = (
            recommendation["product"].pk in saved_product_ids
        )
    return result
