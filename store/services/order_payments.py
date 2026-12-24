from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from store.models import Order, PaymentTransaction
from store.services.inventory import release_order_stock


PAYMENT_TIMEOUT = timedelta(minutes=10)
PAYMENT_REVIEW_TIMEOUT = timedelta(minutes=5)
PAYMENT_RETRY_TIMEOUT = timedelta(minutes=15)
PAYMENT_TIMEOUT_REASON = "Thanh toán online không thành công sau 10 phút."
VIETQR_REVIEW_FAILURE_REASON = "Cửa hàng chưa xác nhận giao dịch trong 5 phút."
VIETQR_RETRY_EXPIRED_REASON = "Đơn hàng đã bị hủy vì không thanh toán lại trong 15 phút."
VIETQR_PAYMENT_EXPIRED_REASON = "Đơn hàng đã bị hủy vì không hoàn tất thanh toán trong 15 phút."


def _cancel_order(order, reason):
    release_order_stock(order.pk, reason)
    order.refresh_from_db(fields=["stock_reserved"])
    order.status = "cancelled"
    order.cancel_reason = reason
    order.save(update_fields=["status", "cancel_reason", "updated_at"])


def expire_order_if_due(order_id, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=order_id).first()
        if (
            not order
            or order.payment_status != "unpaid"
            or order.status != "processing"
        ):
            return order

        if order.payment_method in {"vnpay", "momo"}:
            if order.created_at > now - PAYMENT_TIMEOUT:
                return order

            _cancel_order(order, PAYMENT_TIMEOUT_REASON)
            order.payment_transactions.filter(status="pending").update(
                status="expired",
                failure_reason=PAYMENT_TIMEOUT_REASON,
                completed_at=now,
            )
            return order

        if order.payment_method != "vietqr":
            return order

        latest_payment = (
            PaymentTransaction.objects.select_for_update()
            .filter(order=order)
            .order_by("-created_at", "-pk")
            .first()
        )
        if not latest_payment:
            return order

        if latest_payment.status == "reported":
            report_time = latest_payment.reported_at or latest_payment.created_at
            if report_time <= now - PAYMENT_REVIEW_TIMEOUT:
                latest_payment.status = "failed"
                latest_payment.failure_reason = VIETQR_REVIEW_FAILURE_REASON
                latest_payment.result_code = "REVIEW_TIMEOUT"
                latest_payment.completed_at = now
                latest_payment.save(update_fields=[
                    "status",
                    "failure_reason",
                    "result_code",
                    "completed_at",
                ])
            return order

        if latest_payment.status == "pending":
            if latest_payment.created_at <= now - PAYMENT_RETRY_TIMEOUT:
                timeout_reason = (
                    VIETQR_RETRY_EXPIRED_REASON
                    if latest_payment.result_code == "RETRY_REQUESTED"
                    else VIETQR_PAYMENT_EXPIRED_REASON
                )
                latest_payment.status = "expired"
                latest_payment.failure_reason = timeout_reason
                latest_payment.result_code = "RETRY_TIMEOUT"
                latest_payment.completed_at = now
                latest_payment.save(update_fields=[
                    "status",
                    "failure_reason",
                    "result_code",
                    "completed_at",
                ])
                _cancel_order(order, timeout_reason)
            return order

        if (
            latest_payment.status in {"failed", "expired"}
            and latest_payment.completed_at
            and latest_payment.completed_at <= now - PAYMENT_RETRY_TIMEOUT
        ):
            _cancel_order(order, VIETQR_RETRY_EXPIRED_REASON)

        return order


def expire_unpaid_online_orders(now=None):
    now = now or timezone.now()
    legacy_deadline = now - PAYMENT_TIMEOUT
    review_deadline = now - PAYMENT_REVIEW_TIMEOUT
    retry_deadline = now - PAYMENT_RETRY_TIMEOUT
    due_order_ids = (
        Order.objects.filter(
            payment_status="unpaid",
            status="processing",
        )
        .filter(
            Q(
                payment_method__in=("vnpay", "momo"),
                created_at__lte=legacy_deadline,
            )
            | Q(
                payment_method="vietqr",
                payment_transactions__status="reported",
                payment_transactions__reported_at__lte=review_deadline,
            )
            | Q(
                payment_method="vietqr",
                payment_transactions__status="reported",
                payment_transactions__reported_at__isnull=True,
                payment_transactions__created_at__lte=review_deadline,
            )
            | Q(
                payment_method="vietqr",
                payment_transactions__status="pending",
                payment_transactions__created_at__lte=retry_deadline,
            )
            | Q(
                payment_method="vietqr",
                payment_transactions__status__in=("failed", "expired"),
                payment_transactions__completed_at__lte=retry_deadline,
            )
        )
        .values_list("pk", flat=True)
        .distinct()
    )

    expired_count = 0
    for order_id in due_order_ids:
        order = expire_order_if_due(order_id, now=now)
        if order and order.status == "cancelled":
            expired_count += 1
    return expired_count


def confirm_reported_payment(payment_transaction_id, now=None):
    now = now or timezone.now()
    with transaction.atomic():
        order_id = (
            PaymentTransaction.objects.filter(pk=payment_transaction_id)
            .values_list("order_id", flat=True)
            .first()
        )
        if not order_id:
            return False

        order = Order.objects.select_for_update().filter(pk=order_id).first()
        if not order:
            return False

        payment = (
            PaymentTransaction.objects.select_for_update()
            .filter(pk=payment_transaction_id)
            .first()
        )
        if (
            not payment
            or payment.order_id != order.id
            or payment.status != "reported"
        ):
            return False

        if order.payment_status == "paid" or order.status != "processing":
            return False

        payment.status = "successful"
        payment.result_code = "MANUAL"
        payment.failure_reason = "Đã được cửa hàng đối soát và xác nhận."
        payment.completed_at = now
        payment.save(update_fields=[
            "status",
            "result_code",
            "failure_reason",
            "completed_at",
        ])

        order.payment_status = "paid"
        order.paid_at = now
        order.save(update_fields=[
            "payment_status",
            "paid_at",
            "updated_at",
        ])
        return True
