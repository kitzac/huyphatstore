from django.core.management.base import BaseCommand

from store.services.order_payments import expire_unpaid_online_orders


class Command(BaseCommand):
    help = "Xử lý giao dịch VietQR quá hạn và hủy đơn thanh toán online hết hạn."

    def handle(self, *args, **options):
        expired_count = expire_unpaid_online_orders()
        self.stdout.write(
            self.style.SUCCESS(
                f"Đã xử lý hết hạn thanh toán; hủy {expired_count} đơn hàng quá hạn."
            )
        )
