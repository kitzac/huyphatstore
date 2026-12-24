from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from ..models import Coupon, CustomerCoupon, LoyaltyPointTransaction, Order, User

POINT_REDEMPTION_CAP_PERCENT = 10
POINT_REDEMPTION_MAX_AMOUNT = 200_000
POINT_REDEMPTION_MAX_POINTS = 2_000

RANK_TIERS = (
    {"name": "Thành viên", "minimum_spend": 0, "key": "member", "discount_percent": 0},
    {"name": "Bạc", "minimum_spend": 5_000_000, "key": "silver", "discount_percent": 1},
    {"name": "Vàng", "minimum_spend": 20_000_000, "key": "gold", "discount_percent": 2},
    {"name": "Kim cương", "minimum_spend": 50_000_000, "key": "diamond", "discount_percent": 3},
)


def get_rank_for_spend(lifetime_spend):
    return max(
        (
            tier for tier in RANK_TIERS
            if lifetime_spend >= tier["minimum_spend"]
        ),
        key=lambda tier: tier["minimum_spend"],
    )


def get_checkout_benefits(user, subtotal):
    from ..models import Order

    lifetime_spend = Order.objects.filter(
        user=user,
        status="completed",
    ).aggregate(total=Sum("total_amount"))["total"] or 0
    rank = get_rank_for_spend(lifetime_spend)
    rank_discount = int(subtotal) * rank["discount_percent"] // 100
    points_balance = LoyaltyPointTransaction.objects.filter(
        user=user,
    ).aggregate(total=Sum("points"))["total"] or 0
    points_cap_amount = min(
        int(subtotal) * POINT_REDEMPTION_CAP_PERCENT // 100,
        POINT_REDEMPTION_MAX_AMOUNT,
        int(subtotal) - rank_discount,
    )
    return {
        "current_rank": rank,
        "rank_discount_amount": rank_discount,
        "amount_after_rank_discount": int(subtotal) - rank_discount,
        "points_balance": max(0, points_balance),
        "point_redemption_cap_percent": POINT_REDEMPTION_CAP_PERCENT,
        "point_redemption_max_amount": POINT_REDEMPTION_MAX_AMOUNT,
        "max_redeemable_points": min(
            max(0, points_balance),
            points_cap_amount // 100,
            POINT_REDEMPTION_MAX_POINTS,
        ),
    }


def get_loyalty_summary(user):
    lifetime_spend = Order.objects.filter(
        user=user,
        status="completed",
    ).aggregate(total=Sum("total_amount"))["total"] or 0
    points_balance = LoyaltyPointTransaction.objects.filter(
        user=user,
    ).aggregate(total=Sum("points"))["total"] or 0

    current_rank = get_rank_for_spend(lifetime_spend)
    current_rank_index = RANK_TIERS.index(current_rank)
    next_rank = (
        RANK_TIERS[current_rank_index + 1]
        if current_rank_index + 1 < len(RANK_TIERS)
        else None
    )
    remaining_spend = (
        max(0, next_rank["minimum_spend"] - lifetime_spend)
        if next_rank
        else 0
    )
    progress_percent = (
        min(
            100,
            int(
                (lifetime_spend - current_rank["minimum_spend"])
                * 100
                / (next_rank["minimum_spend"] - current_rank["minimum_spend"])
            ),
        )
        if next_rank
        else 100
    )

    return {
        "points_balance": points_balance,
        "lifetime_spend": lifetime_spend,
        "current_rank": current_rank,
        "next_rank": next_rank,
        "remaining_spend": remaining_spend,
        "progress_percent": progress_percent,
        "completed_order_count": Order.objects.filter(
            user=user,
            status="completed",
        ).count(),
        "point_history": LoyaltyPointTransaction.objects.filter(
            user=user,
        ).select_related("order", "customer_coupon__coupon")[:10],
    }


@transaction.atomic
def exchange_points_for_coupon(user_id, coupon_id):
    user = User.objects.select_for_update().get(pk=user_id)
    coupon = Coupon.objects.select_for_update().get(pk=coupon_id)
    now = timezone.now()

    if not coupon.is_active or coupon.points_cost is None:
        raise ValueError("Ưu đãi này hiện không thể đổi bằng điểm.")
    if coupon.starts_at and now < coupon.starts_at:
        raise ValueError("Ưu đãi chưa đến thời gian đổi.")
    if coupon.ends_at and now > coupon.ends_at:
        raise ValueError("Ưu đãi đã hết hạn.")
    if (
        coupon.exchange_limit is not None
        and coupon.exchanged_count >= coupon.exchange_limit
    ):
        raise ValueError("Ưu đãi đã hết lượt đổi.")
    if CustomerCoupon.objects.filter(user=user, coupon=coupon).count() >= coupon.max_exchange_per_user:
        raise ValueError("Bạn đã đạt giới hạn đổi ưu đãi này.")
    if coupon.usage_limit is not None:
        reserved_vouchers = CustomerCoupon.objects.filter(
            coupon=coupon,
            status="available",
        ).count()
        if coupon.uses_count + reserved_vouchers >= coupon.usage_limit:
            raise ValueError("Ưu đãi đã hết lượt sử dụng.")

    point_balance = LoyaltyPointTransaction.objects.filter(
        user=user,
    ).aggregate(total=Sum("points"))["total"] or 0
    if point_balance < coupon.points_cost:
        raise ValueError("Bạn không có đủ điểm để đổi ưu đãi này.")

    customer_coupon = CustomerCoupon.objects.create(
        user=user,
        coupon=coupon,
    )
    LoyaltyPointTransaction.objects.create(
        user=user,
        customer_coupon=customer_coupon,
        transaction_type="exchange",
        points=-coupon.points_cost,
        qualifying_amount=0,
    )
    coupon.exchanged_count += 1
    coupon.save(update_fields=["exchanged_count"])
    return customer_coupon
