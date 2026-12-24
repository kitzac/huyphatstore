import logging
import time

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import BaseCommand, CommandError

from store.services.sepay_bridge import BridgeProtocolError, poll_sepay_bridge_once


logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Lấy giao dịch SePay từ bridge x10 và tự cập nhật đơn VietQR."

    def handle(self, *args, **options):
        poll_interval = getattr(settings, "SEPAY_BRIDGE_POLL_INTERVAL", 5)
        if poll_interval < 1:
            raise CommandError("SEPAY_BRIDGE_POLL_INTERVAL phải tối thiểu là 1 giây.")

        try:
            self.stdout.write("Đang kiểm tra cấu hình SePay bridge...")
            counts = poll_sepay_bridge_once()
        except ImproperlyConfigured as error:
            raise CommandError(str(error)) from error
        except BridgeProtocolError as error:
            self.stderr.write(self.style.ERROR(f"Chưa kết nối được bridge: {error}"))
            self.stderr.write(
                "Tiến trình sẽ tiếp tục thử lại. Kiểm tra URL, HTTPS và bridge token."
            )
        else:
            handled = sum(counts.values())
            if handled:
                self.stdout.write(
                    f"Đã xử lý {handled} giao dịch từ bridge: {counts}."
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Đang polling SePay bridge mỗi {poll_interval} giây. "
                "Nhấn Ctrl+C để dừng."
            )
        )
        while True:
            try:
                counts = poll_sepay_bridge_once()
                handled = sum(counts.values())
                if handled:
                    self.stdout.write(
                        f"Đã xử lý {handled} giao dịch từ bridge: {counts}."
                    )
            except BridgeProtocolError as error:
                logger.warning("SePay bridge polling failed: %s", error)
                self.stderr.write(self.style.WARNING(f"Bridge tạm thời lỗi: {error}"))
            time.sleep(poll_interval)
