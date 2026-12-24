from django.db import transaction
from django.db.models import F, Sum
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone

from .models import Coupon, CustomerCoupon, LoyaltyPointTransaction, Order


@receiver(post_save, sender=Order)
def refund_checkout_benefits_for_cancelled_order(sender, instance, created, **kwargs):
    previous_status = getattr(instance, "_previous_status", None)
    if created or instance.status != "cancelled" or previous_status == "cancelled":
        return

    with transaction.atomic():
        redeemed_points = LoyaltyPointTransaction.objects.filter(
            order=instance,
            transaction_type="redeem",
        ).aggregate(total=Sum("points"))["total"] or 0
        if redeemed_points < 0:
            LoyaltyPointTransaction.objects.get_or_create(
                order=instance,
                transaction_type="refund",
                defaults={
                    "user_id": instance.user_id,
                    "points": -redeemed_points,
                    "qualifying_amount": instance.total_amount,
                },
            )

        if instance.coupon_id:
            Coupon.objects.filter(
                pk=instance.coupon_id,
                uses_count__gt=0,
            ).update(uses_count=F("uses_count") - 1)

        if instance.customer_coupon_id:
            customer_coupon = CustomerCoupon.objects.select_for_update().filter(
                pk=instance.customer_coupon_id,
                status="redeemed",
            ).select_related("coupon").first()
            if customer_coupon:
                coupon = customer_coupon.coupon
                customer_coupon.status = (
                    "expired"
                    if not coupon.is_active
                    or (coupon.ends_at and timezone.now() > coupon.ends_at)
                    else "available"
                )
                customer_coupon.save(update_fields=["status"])


@receiver(pre_save, sender=Order)
def remember_order_previous_status(sender, instance, **kwargs):
    instance._previous_status = (
        sender.objects.filter(pk=instance.pk)
        .values_list("status", flat=True)
        .first()
        if instance.pk
        else None
    )


@receiver(post_save, sender=Order)
def award_loyalty_points_for_completed_order(sender, instance, **kwargs):
    if instance.status != "completed":
        return

    LoyaltyPointTransaction.objects.get_or_create(
        order=instance,
        transaction_type="earn",
        defaults={
            "user_id": instance.user_id,
            "points": int(instance.total_amount) // 10_000,
            "qualifying_amount": instance.total_amount,
        },
    )
