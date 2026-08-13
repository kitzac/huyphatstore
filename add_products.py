#!/usr/bin/env python
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'huyphatstore.settings')
django.setup()

from store.models import Product

# Xóa sản phẩm cũ nếu có
Product.objects.all().delete()

# Thêm dữ liệu mẫu
products_data = [
    {
        'name': 'Samsung Galaxy Z Fold 7',
        'category': 'smartphone',
        'price': 34990000,
        'original_price': 39990000,
        'discount_percent': 12,
        'description': 'Flagship Samsung với thiết kế gập nổi bật'
    },
    {
        'name': 'Xiaomi Redmi 13X',
        'category': 'smartphone',
        'price': 5490000,
        'original_price': 6990000,
        'discount_percent': 21,
        'description': 'Điện thoại giá rẻ với hiệu năng tốt'
    },
    {
        'name': 'Oppo Reno 14F 5G',
        'category': 'smartphone',
        'price': 8990000,
        'original_price': 10990000,
        'discount_percent': 18,
        'description': 'Điện thoại chụp ảnh đẹp với camera 50MP'
    },
    {
        'name': 'Vivo V50 Lite',
        'category': 'smartphone',
        'price': 7490000,
        'original_price': 8990000,
        'discount_percent': 17,
        'description': 'Pin khủng 6000mAh, sạc nhanh 120W'
    },
    {
        'name': 'Realme C71',
        'category': 'smartphone',
        'price': 3990000,
        'original_price': 4990000,
        'discount_percent': 20,
        'description': 'Điện thoại entry-level với pin 5000mAh'
    },
    {
        'name': 'iPhone 16 Pro Max',
        'category': 'smartphone',
        'price': 32990000,
        'original_price': 35990000,
        'discount_percent': 8,
        'description': 'Flagship Apple 2024 với AI tính năng mới'
    },
    {
        'name': 'OnePlus 13',
        'category': 'smartphone',
        'price': 14990000,
        'original_price': 16990000,
        'discount_percent': 12,
        'description': 'Performance top với Snapdragon 8 Elite'
    },
    {
        'name': 'Google Pixel 9 Pro',
        'category': 'smartphone',
        'price': 26990000,
        'original_price': 29990000,
        'discount_percent': 10,
        'description': 'Camera AI hàng đầu với Tensor Pro'
    },
]

# Tạo sản phẩm
for data in products_data:
    Product.objects.create(**data)

print(f"Đã thêm {len(products_data)} sản phẩm thành công!")
