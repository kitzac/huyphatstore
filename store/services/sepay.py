import logging
import re
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone

from store.models import Order, PaymentTransaction


logger = logging.getLogger(__name__)
ORDER_REFERENCE_PATTERN = re.compile(
    r"(?<![A-Z0-9])(?:CKDHHUYPHATSTORE|(?:DH\s+)?HUYPHATSTORE)\s*#?\s*(\d+)(?!\d)",
    re.IGNORECASE,
)
TRANSACTION_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,80}")


def process_sepay_webhook(payload):
    if not isinstance(payload, dict):
        return "invalid"

    raw_transaction_id = payload.get("id")
    if isinstance(raw_transaction_id, bool) or raw_transaction_id is None:
        return "invalid"
    transaction_id = str(raw_transaction_id).strip()
    if not TRANSACTION_ID_PATTERN.fullmatch(transaction_id):
        return "invalid"

    try:
        amount = Decimal(str(payload.get("transferAmount")))
    except (InvalidOperation, TypeError, ValueError):
        return "invalid"
    if not amount.is_finite() or amount <= 0:
        return "invalid"

    if str(payload.get("transferType", "")).strip().lower() != "in":
        return "ignored"

    transfer_text = " ".join(
        str(payload.get(field) or "")
        for field in ("content", "description")
    )
    order_ids = {
        int(match.group(1))
        for match in ORDER_REFERENCE_PATTERN.finditer(transfer_text)
    }
    if len(order_ids) != 1:
        logger.warning(
            "Ignoring SePay transaction %s: transfer content has no unique order reference.",
            transaction_id,
        )
        return "ignored"

    order_id = order_ids.pop()
    request_id = f"SEPAY-{transaction_id}"
    try:
        with transaction.atomic():
            if PaymentTransaction.objects.filter(
                request_id=request_id
            ).exists() or PaymentTransaction.objects.filter(
                transaction_id=transaction_id
            ).exists():
                return "duplicate"

            order = Order.objects.select_for_update().filter(pk=order_id).first()
            if not order:
                logger.warning(
                    "Ignoring SePay transaction %s: order %s does not exist.",
                    transaction_id,
                    order_id,
                )
                return "ignored"

            if order.payment_method != "vietqr":
                logger.warning(
                    "Ignoring SePay transaction %s: order %s is not a VietQR order.",
                    transaction_id,
                    order_id,
                )
                return "ignored"

            if amount != order.total_amount:
                logger.warning(
                    "Ignoring SePay transaction %s: amount does not match order %s.",
                    transaction_id,
                    order_id,
                )
                return "ignored"

            if order.payment_status == "paid" or order.status != "processing":
                logger.warning(
                    "Ignoring SePay transaction %s: order %s is not awaiting payment.",
                    transaction_id,
                    order_id,
                )
                return "ignored"

            payment = (
                PaymentTransaction.objects.select_for_update()
                .filter(order=order)
                .exclude(status="successful")
                .order_by("-created_at", "-pk")
                .first()
            )
            now = timezone.now()
            if payment:
                payment.request_id = request_id
                payment.transaction_id = transaction_id
                payment.status = "successful"
                payment.result_code = "SEPAY"
                payment.failure_reason = ""
                payment.completed_at = now
                payment.save(update_fields=[
                    "request_id",
                    "transaction_id",
                    "status",
                    "result_code",
                    "failure_reason",
                    "completed_at",
                ])
            else:
                PaymentTransaction.objects.create(
                    order=order,
                    request_id=request_id,
                    order_reference=f"SEPAY-{transaction_id}",
                    transaction_id=transaction_id,
                    amount=amount,
                    status="successful",
                    result_code="SEPAY",
                    completed_at=now,
                )

            order.payment_status = "paid"
            order.paid_at = now
            order.transaction_id = transaction_id
            order.save(update_fields=[
                "payment_status",
                "paid_at",
                "transaction_id",
                "updated_at",
            ])
            return "processed"
    except IntegrityError:
        if PaymentTransaction.objects.filter(request_id=request_id).exists():
            return "duplicate"
        raise
