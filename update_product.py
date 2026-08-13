import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'huyphatstore.settings')
django.setup()

from store.models import Product

# Lấy sản phẩm ID 1
product = Product.objects.get(id=1)

# Thêm description với định dạng Key: Value
product.description = """Kích thước màn hình: 8.0 inches
Công nghệ màn hình: Dynamic AMOLED 2X
Camera sau: 200 MP, F1.7 + 12 MP, F2.2 + 10 MP, F2.4
Camera trước: 10MP, F2.2
Chipset: Snapdragon® 8 Elite 3nm for Galaxy
Công nghệ NFC: Có
Dung lượng RAM: 12 GB
Bộ nhớ trong: 256 GB
Pin: 4400mAh
Thẻ SIM: 2 Nano-SIM
Hệ điều hành: Android
Tính năng màn hình: Tần số quét: 120 Hz
Độ phân giải màn hình chính: 2184 x 1968 (QXGA+)
Kích cỡ màn hình phụ: 6.5"
Độ phân giải màn hình phụ: 2520 x 1080 (FHD+)
Độ sâu màu sắc: 16M
Loại CPU: 8 nhân, 4.47GHz, 3.5GHz"""

product.save()
print("✓ Cập nhật description thành công!")
