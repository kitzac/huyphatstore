#!/usr/bin/env python
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'huyphatstore.settings')
django.setup()

from store.models import Product

# Mapping của ID sản phẩm -> Hãng
brand_mapping = {
    1: 'Samsung',
    2: 'ASUS',
    3: 'Apple',
    4: 'OPPO',
    5: 'HONOR',
    6: 'Apple',
    7: 'Xiaomi',
    8: 'Xiaomi',
    9: 'Motorola',
    10: 'Apple',
    11: 'OPPO',
    12: 'Samsung',
    13: 'Apple',
    14: 'Google',
    15: 'VIVO',
    16: 'OnePlus',
    17: 'Xiaomi',
    18: 'Nothing',
    19: 'Nubia',
    20: 'ASUS',
    21: 'Apple',
    22: 'Apple',
    23: 'Apple',
    24: 'Anker',
    25: 'Brother',
    26: 'HP',
    27: 'Imou',
    28: 'EZVIZ',
    29: 'Huawei',
    30: 'Xiaomi',
    31: 'Sony',
    32: 'Apple',
    33: 'Xiaomi',
    34: 'Apple',
    35: 'KidCare',
    36: 'Anker',
}

# Cập nhật brand cho mỗi sản phẩm
updated_count = 0
for product_id, brand in brand_mapping.items():
    try:
        product = Product.objects.get(id=product_id)
        if product.brand != brand:
            old_brand = product.brand if product.brand else '(trống)'
            product.brand = brand
            product.save()
            print(f"✓ ID {product_id}: {product.name[:40]}... -> {brand}")
            updated_count += 1
        else:
            print(f"~ ID {product_id}: {product.name[:40]}... (đã có {brand})")
    except Product.DoesNotExist:
        print(f"✗ Không tìm thấy sản phẩm ID {product_id}")

print(f"\n Đã cập nhật {updated_count} sản phẩm")

# Kiểm tra lại
brands = list(Product.objects.exclude(brand__exact='').values_list('brand', flat=True).distinct().order_by('brand'))
print(f"\n Danh sách các hãng ({len(brands)}): {', '.join(brands)}")
print(f" Tổng sản phẩm có hãng: {Product.objects.exclude(brand__exact='').count()}/{Product.objects.count()}")
