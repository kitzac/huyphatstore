import hmac
import json
import re
import uuid
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, F, Q, Min, Max, Prefetch, Sum, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import (
    Brand,
    ContactMessage,
    Coupon,
    CustomerCoupon,
    CustomerAIChatConversation,
    CustomerAIChatTurn,
    Order,
    OrderItem,
    PaymentTransaction,
    Product,
    ProductFavorite,
    Review,
    ReviewMedia,
    User,
    UserAddress,
)
from .services.chatbot_ai import generate_chatbot_reply, get_quick_customer_reply
from .services.loyalty import (
    RANK_TIERS,
    exchange_points_for_coupon,
    get_checkout_benefits,
    get_loyalty_summary,
)
from .services.vietqr import (
    ACCOUNT_NAME,
    ACCOUNT_NUMBER,
    BANK_CODE,
    get_transfer_description,
    get_vietqr_image_url,
)
from .services.sepay import process_sepay_webhook
from .services.order_payments import (
    PAYMENT_RETRY_TIMEOUT,
    expire_order_if_due,
    expire_unpaid_online_orders,
)
from .services.inventory import (
    InsufficientStock,
    create_order_with_stock,
    get_checkout_coupon_applications,
    preview_checkout_benefits,
)
from .services.recommendations import (
    claim_recommendation_voucher,
    get_personalized_recommendations,
    record_product_view,
)

MAX_REVIEW_IMAGES = 5
MAX_REVIEW_IMAGE_SIZE = 5 * 1024 * 1024
MAX_REVIEW_VIDEOS = 1
MAX_REVIEW_VIDEO_SIZE = 25 * 1024 * 1024


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    widget = MultipleFileInput

    def __init__(self, *args, **kwargs):
        error_messages = kwargs.pop("error_messages", {})
        error_messages.setdefault(
            "invalid_image",
            "Ảnh tải lên không hợp lệ hoặc đã bị hỏng.",
        )
        super().__init__(*args, error_messages=error_messages, **kwargs)

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else [data] if data else []
        if len(files) > MAX_REVIEW_IMAGES:
            raise forms.ValidationError(
                f"Bạn chỉ có thể tải lên tối đa {MAX_REVIEW_IMAGES} ảnh."
            )

        cleaned_files = []
        for upload in files:
            cleaned_file = super().clean(upload, initial)
            if cleaned_file.size > MAX_REVIEW_IMAGE_SIZE:
                raise forms.ValidationError("Mỗi ảnh không được vượt quá 5 MB.")

            extension = cleaned_file.name.rsplit(".", 1)[-1].lower()
            image_format = getattr(getattr(cleaned_file, "image", None), "format", "")
            supported_formats = {
                "jpg": "JPEG",
                "jpeg": "JPEG",
                "png": "PNG",
                "webp": "WEBP",
            }
            if supported_formats.get(extension) != image_format:
                raise forms.ValidationError(
                    "Ảnh phải có định dạng JPG, PNG hoặc WebP hợp lệ."
                )
            cleaned_files.append(cleaned_file)
        return cleaned_files


class MultipleVideoField(forms.FileField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else [data] if data else []
        if len(files) > MAX_REVIEW_VIDEOS:
            raise forms.ValidationError(
                f"Bạn chỉ có thể tải lên tối đa {MAX_REVIEW_VIDEOS} video."
            )

        cleaned_files = []
        for upload in files:
            cleaned_file = super().clean(upload, initial)
            if cleaned_file.size > MAX_REVIEW_VIDEO_SIZE:
                raise forms.ValidationError("Video không được vượt quá 25 MB.")

            extension = cleaned_file.name.rsplit(".", 1)[-1].lower()
            position = cleaned_file.tell()
            header = cleaned_file.read(12)
            cleaned_file.seek(position)
            is_mp4 = extension == "mp4" and header[4:8] == b"ftyp"
            is_webm = extension == "webm" and header.startswith(b"\x1aE\xdf\xa3")
            if not (is_mp4 or is_webm):
                raise forms.ValidationError(
                    "Video phải là tệp MP4 hoặc WebM hợp lệ."
                )
            cleaned_files.append(cleaned_file)
        return cleaned_files


class ReviewSubmissionForm(forms.Form):
    rating = forms.ChoiceField(
        choices=[(str(value), f"{value} sao") for value in range(5, 0, -1)],
        label="Số sao",
    )
    comment = forms.CharField(
        strip=True,
        widget=forms.Textarea,
        label="Bình luận",
    )
    images = MultipleImageField(required=False, label="Ảnh")
    videos = MultipleVideoField(required=False, label="Video")


def _get_product_brands(category):
    return sorted(
        {
            brand.strip()
            for brand in Product.objects.filter(category=category)
            .exclude(brand="")
            .values_list("brand", flat=True)
            if brand and brand.strip()
        },
        key=str.casefold,
    )


def index(request):
    user_name = request.session.get('user_name', None)
    user = get_logged_in_user(request)
    # Lấy 10 sản phẩm điện thoại mới nhất để hiển thị "Điện Thoại Nổi Bật Nhất"
    featured_phones = Product.objects.filter(category='smartphone').order_by('-created_at')[:10]
    phone_brands = _get_product_brands("smartphone")
    laptop_brands = _get_product_brands("laptop")
    tablet_brands = _get_product_brands("tablet")
    # Lấy 15 sản phẩm có giảm giá >= 49% để hiển thị "Săn SALE mỗi ngày" (match với trang sale sốc)
    sale_products_list = Product.objects.filter(discount_percent__gte=49).order_by('-created_at')[:15]

    # Lấy các sản phẩm theo từng danh mục để hiển thị trong trang chủ
    laptop_products = Product.objects.filter(category='laptop').order_by('-created_at')[:3]
    tablet_products = Product.objects.filter(category='tablet').order_by('-created_at')[:5]
    accessory_products = Product.objects.filter(category='accessory').order_by('-created_at')[:5]
    other_products = Product.objects.filter(category='other').order_by('-created_at')[:5]
    
    return render(request, 'index.html', {
        'user_name': user_name,
        'featured_phones': featured_phones,
        'phone_brands': phone_brands,
        'laptop_brands': laptop_brands,
        'tablet_brands': tablet_brands,
        'sale_products': sale_products_list,
        'laptop_products': laptop_products,
        'tablet_products': tablet_products,
        'accessory_products': accessory_products,
        'other_products': other_products,
        'recommendation_products': (
            get_personalized_recommendations(user) if user else []
        ),
    })

def login(request):
    if request.method == 'POST':
        email = request.POST.get('email')
        password = request.POST.get('password')
        try:
            user = User.objects.get(email=email, password=password)
            # Đăng nhập thành công, có thể lưu session ở đây
            request.session['user_id'] = user.id
            request.session['user_email'] = user.email
            request.session['user_name'] = user.name
            messages.success(request, 'Đăng nhập thành công!')
            return redirect('index')
        except User.DoesNotExist:
            messages.error(request, 'Email hoặc mật khẩu không đúng!')
    return render(request, 'login.html')


def register(request):
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip().lower()
        phone = request.POST.get('phone', '').strip()
        address = request.POST.get('address', '').strip()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not all([name, email, phone, address, password, confirm_password]):
            messages.error(request, 'Vui lòng nhập đầy đủ họ tên, email, số điện thoại, địa chỉ và mật khẩu.')
        elif password != confirm_password:
            messages.error(request, 'Mật khẩu không khớp!')
        elif not email:
            messages.error(request, 'Vui lòng nhập email hợp lệ!')
        elif User.objects.filter(email__iexact=email).exists():
            messages.error(request, 'Email đã được sử dụng!')
        else:
            try:
                User.objects.create(name=name, email=email, phone=phone, password=password)
                registered_user = User.objects.get(email=email)
                registered_user.address = address
                registered_user.save(update_fields=["address"])
                save_user_address(registered_user, address, "Địa chỉ mặc định", make_default=True)
                messages.success(request, 'Đăng ký thành công! Hãy đăng nhập.')
                return redirect('login')
            except IntegrityError:
                messages.error(request, 'Email đã được sử dụng!')
    return render(request, 'register.html')

def smartphone(request):
    user_name = request.session.get('user_name', None)
    return render(request, 'smartphone.html', {'user_name': user_name})

def product_list(request):
    """Hiển thị danh sách sản phẩm theo category hoặc trang Sale Sốc"""
    user_name = request.session.get('user_name', None)
    category = request.GET.get('category', 'smartphone')
    sort_by = request.GET.get('sort', 'newest')  # Mặc định: mới nhất
    selected_brand = request.GET.get('brand', '')
    min_price = request.GET.get('min_price', '').strip()
    max_price = request.GET.get('max_price', '').strip()

    if category == 'sale':
        base_products = Product.objects.filter(discount_percent__gte=49)
    else:
        base_products = Product.objects.filter(category=category)

    products = base_products

    if selected_brand:
        products = products.filter(brand__icontains=selected_brand)

    if min_price.isdigit():
        products = products.filter(price__gte=int(min_price))

    if max_price.isdigit():
        products = products.filter(price__lte=int(max_price))

    if sort_by == 'best_selling':
        products = products.annotate(
            units_sold=Coalesce(
                Sum(
                    'orderitem__quantity',
                    filter=Q(orderitem__order__status='completed'),
                ),
                Value(0),
            )
        ).order_by('-units_sold', '-created_at')
    elif sort_by == 'price_asc':
        products = products.order_by('price')
    elif sort_by == 'price_desc':
        products = products.order_by('-price')
    elif sort_by == 'discount':
        products = products.order_by('-discount_percent')
    else:
        products = products.order_by('-created_at')

    if category == 'sale':
        brands = Brand.objects.order_by('name').values_list('name', flat=True)
    else:
        brands = [
            brand.name
            for brand in Brand.objects.order_by('name')
            if category in brand.get_category_list()
        ]

    # Determine price limits from the available (base) products
    price_limits = base_products.aggregate(min_price_limit=Min('price'), max_price_limit=Max('price'))
    min_price_limit = int(price_limits.get('min_price_limit') or 0)
    max_price_limit = int(price_limits.get('max_price_limit') or 0)

    return render(request, 'product_list.html', {
        'products': products,
        'user_name': user_name,
        'category': category,
        'sort_by': sort_by,
        'brands': brands,
        'selected_brand': selected_brand,
        'min_price': min_price,
        'max_price': max_price,
        'price_min_limit': min_price_limit,
        'price_max_limit': max_price_limit,
    })


def search_products(request):
    """Tìm kiếm sản phẩm theo tên"""
    user_name = request.session.get('user_name', None)
    query = request.GET.get('q', '').strip()
    products = []
    
    if query:
        # Tìm kiếm không phân biệt hoa thường, chứa một phần hoặc toàn bộ tên
        products = Product.objects.filter(Q(name__icontains=query)).order_by('-created_at')
    
    return render(request, 'search_results.html', {
        'products': products,
        'user_name': user_name,
        'query': query,
        'result_count': len(products)
    })


def search_suggestions(request):
    """API để trả về gợi ý sản phẩm khi nhập từ khóa"""
    query = request.GET.get('q', '').strip()
    
    if len(query) < 2:
        return JsonResponse({'products': [], 'query': query})
    
    # Tìm kiếm sản phẩm
    products = Product.objects.filter(Q(name__icontains=query)).order_by('-created_at')[:8]
    
    # Chuẩn bị dữ liệu trả về
    suggestions = []
    for product in products:
        suggestions.append({
            'id': product.id,
            'name': product.name,
            'price': str(product.price),
            'image': product.image.url if product.image else '',
            'discount': product.discount_percent,
            'original_price': str(product.original_price) if product.original_price else ''
        })
    
    return JsonResponse({
        'products': suggestions,
        'query': query,
        'count': len(suggestions)
    })


def _normalize_chatbot_text(text):
    text = (text or '').lower().strip()
    text = re.sub(r'\s+', ' ', text)
    return text


def _infer_chatbot_context(message):
    text = _normalize_chatbot_text(message)
    if not text:
        return {}

    category_map = {
        'điện thoại': 'smartphone',
        'smartphone': 'smartphone',
        'phone': 'smartphone',
        'laptop': 'laptop',
        'máy tính': 'laptop',
        'pc': 'laptop',
        'tablet': 'tablet',
        'máy tính bảng': 'tablet',
        'phụ kiện': 'accessory',
        'tai nghe': 'accessory',
        'sạc': 'accessory',
        'cáp': 'accessory',
        'ốp lưng': 'accessory',
    }

    brand_keywords = {
        'samsung': 'Samsung',
        'apple': 'Apple',
        'iphone': 'Apple',
        'xiaomi': 'Xiaomi',
        'oppo': 'OPPO',
        'vivo': 'Vivo',
        'nokia': 'Nokia',
        'asus': 'ASUS',
        'hp': 'HP',
        'dell': 'Dell',
        'lenovo': 'Lenovo',
    }

    use_case_map = {
        'study': {
            'keywords': ['hoc tap', 'học tập', 'study', 'student', 'đi học', 'di hoc', 'van phong', 'văn phòng', 'office', 'lam viec', 'làm việc'],
            'category': 'laptop',
        },
        'gaming': {
            'keywords': ['gaming', 'game', 'choi game', 'chơi game', 'play game'],
            'category': 'laptop',
        },
        'camera': {
            'keywords': ['chup anh', 'chụp ảnh', 'camera', 'selfie', 'photo', 'picture'],
            'category': 'smartphone',
        },
        'office': {
            'keywords': ['van phong', 'văn phòng', 'office', 'lam viec', 'làm việc', 'work'],
            'category': 'laptop',
        },
    }

    context = {}
    matched_use_case = None
    selected_category = None
    for key, category in category_map.items():
        if key in text:
            selected_category = category
            break

    for use_case, config in use_case_map.items():
        if selected_category and selected_category != config['category']:
            continue
        if any(keyword in text for keyword in config['keywords']):
            matched_use_case = use_case
            selected_category = config['category']
            break

    if matched_use_case:
        context['use_case'] = matched_use_case
    if selected_category:
        context['category'] = selected_category

    selected_brand = None
    excluded_brand = None
    exclusion_phrases = [
        'ngoai', 'ngoài', 'khac', 'khác', 'khong thich', 'không thích',
        'khong muon', 'không muốn', 'khong can', 'không cần',
        'khong phai', 'không phải', 'not', 'except'
    ]
    exclusion_trigger = any(phrase in text for phrase in exclusion_phrases)
    for key, brand in brand_keywords.items():
        if key in text:
            if exclusion_trigger:
                excluded_brand = brand
            else:
                selected_brand = brand
                break

    if selected_brand:
        context['brand'] = selected_brand
        if not selected_category and not matched_use_case:
            context['category'] = 'smartphone'
    if excluded_brand:
        context['exclude_brand'] = excluded_brand

    budget_match = re.search(r'(?:dưới|duoi|toi da|tối đa|max|min|maxim|trong khoang|trong khoảng|khoảng)\s*(\d+(?:[.,]\d+)?)\s*(triệu|tr)', text)
    if budget_match:
        value = float(budget_match.group(1).replace(',', '.'))
        if 'triệu' in budget_match.group(2).lower() or 'tr' in budget_match.group(2).lower():
            context['budget'] = int(value * 1000000)

    return context


def _merge_chatbot_context(message, session_context):
    text = _normalize_chatbot_text(message)
    if not text:
        return text

    context = dict(session_context or {})
    inferred = _infer_chatbot_context(message)
    if inferred:
        if inferred.get('category') and context.get('category') and inferred['category'] != context.get('category'):
            context.pop('use_case', None)
            context.pop('category', None)
        if inferred.get('brand') and context.get('brand') and inferred['brand'] != context.get('brand'):
            context.pop('use_case', None)
        if not inferred.get('use_case') and context.get('use_case') and any(keyword in text for keyword in ['điện thoại', 'smartphone', 'phone']):
            context.pop('use_case', None)
        context.update({k: v for k, v in inferred.items() if v is not None})

    if context.get('category'):
        text += f" {context['category']}"
    if context.get('use_case'):
        text += f" {context['use_case']}"
    if context.get('brand'):
        text += f" {context['brand']}"
    if context.get('exclude_brand'):
        text += f" ngoài {context['exclude_brand']}"
    if context.get('budget'):
        value = context['budget'] / 1000000
        text += f" dưới {value:g} triệu"

    return _normalize_chatbot_text(text)


def _find_specific_product(message):
    normalized = _normalize_chatbot_text(message)
    if not normalized or len(normalized) <= 3:
        return None

    comparison_markers = [
        'so sanh', 'so sánh', 'khác nhau', 'khac nhau',
        'hai dòng', '2 dòng', 'hai mau', '2 mẫu',
        'vs', 'cái nào', 'mẫu nào',
    ]
    if any(marker in normalized for marker in comparison_markers):
        return None

    need_intent_markers = [
        'toi can', 'tôi cần', 'mua', 'muốn', 'muon', 'gợi ý', 'goi y',
        'cho hoc tap', 'cho học tập', 'cho game', 'cho gaming', 'gần đây',
        'văn phòng', 'van phong', 'laptop cho', 'điện thoại cho', 'smartphone cho',
        'cần laptop', 'cần điện thoại', 'cần máy', 'cần cho', 'giúp mình', 'giup minh',
    ]
    if any(marker in normalized for marker in need_intent_markers):
        return None

    product_names = list(Product.objects.order_by('-created_at').values_list('name', flat=True))
    if not product_names:
        return None

    for product_name in product_names:
        product_key = _normalize_chatbot_text(product_name)
        if not product_key:
            continue
        if product_key in normalized or normalized in product_key:
            return Product.objects.filter(name=product_name).first()

        partial_tokens = [token for token in re.split(r'\s+', product_key) if len(token) >= 2]
        if partial_tokens and all(token in normalized for token in partial_tokens[:3]):
            return Product.objects.filter(name=product_name).first()

    return None


def _find_comparison_products(message):
    normalized = _normalize_chatbot_text(message)
    comparison_markers = [
        'so sanh', 'so sánh', 'khác nhau', 'khac nhau',
        'hai dòng', '2 dòng', 'hai mau', '2 mẫu',
        'vs', 'cái nào', 'mẫu nào',
    ]
    if not any(marker in normalized for marker in comparison_markers):
        return []

    matched = []
    for product in Product.objects.all().order_by("-created_at"):
        product_key = _normalize_chatbot_text(product.name)
        if product_key and product_key in normalized:
            matched.append(product)
        if len(matched) >= 3:
            break
    return matched


def _get_recommendations(message, session_context=None, return_reason=False):
    text = _normalize_chatbot_text(message)
    if not text:
        return []

    context = dict(session_context or {})
    if context:
        text = _merge_chatbot_context(text, context)

    category_map = {
        'điện thoại': 'smartphone',
        'smartphone': 'smartphone',
        'phone': 'smartphone',
        'laptop': 'laptop',
        'máy tính': 'laptop',
        'pc': 'laptop',
        'tablet': 'tablet',
        'máy tính bảng': 'tablet',
        'phụ kiện': 'accessory',
        'tai nghe': 'accessory',
        'sạc': 'accessory',
        'cáp': 'accessory',
        'ốp lưng': 'accessory',
    }

    brand_keywords = {
        'samsung': 'Samsung',
        'apple': 'Apple',
        'iphone': 'Apple',
        'xiaomi': 'Xiaomi',
        'oppo': 'OPPO',
        'vivo': 'Vivo',
        'nokia': 'Nokia',
        'asus': 'ASUS',
        'hp': 'HP',
        'dell': 'Dell',
        'lenovo': 'Lenovo',
    }

    use_case_map = {
        'study': {
            'keywords': ['hoc tap', 'học tập', 'study', 'student', 'đi học', 'di hoc', 'van phong', 'văn phòng', 'office', 'lam viec', 'làm việc'],
            'category': 'laptop',
        },
        'gaming': {
            'keywords': ['gaming', 'game', 'choi game', 'chơi game', 'play game'],
            'category': 'laptop',
        },
        'camera': {
            'keywords': ['chup anh', 'chụp ảnh', 'camera', 'selfie', 'photo', 'picture'],
            'category': 'smartphone',
        },
        'office': {
            'keywords': ['van phong', 'văn phòng', 'office', 'lam viec', 'làm việc', 'work'],
            'category': 'laptop',
        },
    }

    selected_category = None
    matched_use_case = None
    for key, category in category_map.items():
        if key in text:
            selected_category = category
            break

    for use_case, config in use_case_map.items():
        if selected_category and selected_category != config['category']:
            continue
        if any(keyword in text for keyword in config['keywords']):
            matched_use_case = use_case
            selected_category = config['category']
            break

    selected_brand = None
    excluded_brand = None
    exclusion_phrases = [
        'ngoai', 'ngoài', 'khac', 'khác', 'khong thich', 'không thích',
        'khong muon', 'không muốn', 'khong can', 'không cần',
        'khong phai', 'không phải', 'not', 'except'
    ]
    exclusion_trigger = any(phrase in text for phrase in exclusion_phrases)

    for key, brand in brand_keywords.items():
        if key not in text:
            continue
        if exclusion_trigger:
            excluded_brand = brand
        else:
            selected_brand = brand
            break

    budget = None
    budget_match = re.search(r'(?:dưới|toi da|tối đa|max|min|maxim|trong khoang|trong khoảng)\s*(\d+(?:[.,]\d+)?)\s*(triệu|tr)', text)
    if budget_match:
        value = float(budget_match.group(1).replace(',', '.'))
        if 'triệu' in budget_match.group(2).lower() or 'tr' in budget_match.group(2).lower():
            budget = value * 1000000

    category_queryset = Product.objects.all()
    if selected_category:
        category_queryset = category_queryset.filter(category=selected_category)

    intent_queryset = category_queryset
    if matched_use_case == 'study':
        intent_queryset = intent_queryset.filter(
            Q(name__icontains='học tập') |
            Q(name__icontains='hoc tap') |
            Q(description__icontains='học tập') |
            Q(description__icontains='hoc tap') |
            Q(description__icontains='sinh viên') |
            Q(description__icontains='student') |
            Q(description__icontains='văn phòng') |
            Q(description__icontains='van phong')
        )
    elif matched_use_case == 'gaming':
        intent_queryset = intent_queryset.filter(
            Q(name__icontains='gaming') |
            Q(name__icontains='game') |
            Q(description__icontains='gaming') |
            Q(description__icontains='game')
        )
    elif matched_use_case == 'camera':
        intent_queryset = intent_queryset.filter(
            Q(name__icontains='pro') |
            Q(name__icontains='ultra') |
            Q(description__icontains='camera') |
            Q(description__icontains='chụp ảnh') |
            Q(description__icontains='chup anh')
        )
    elif matched_use_case == 'office':
        intent_queryset = intent_queryset.filter(
            Q(description__icontains='văn phòng') |
            Q(description__icontains='van phong') |
            Q(description__icontains='office') |
            Q(description__icontains='làm việc') |
            Q(description__icontains='lam viec')
        )

    queryset = intent_queryset
    if selected_brand:
        queryset = queryset.filter(brand__icontains=selected_brand)
    if excluded_brand:
        queryset = queryset.exclude(brand__icontains=excluded_brand)

    if budget is not None:
        queryset = queryset.filter(price__lte=budget)

    reason = 'matched'
    if not queryset.exists() and budget is not None:
        alternatives = intent_queryset.exclude(brand__icontains=selected_brand) if selected_brand else intent_queryset
        if excluded_brand:
            alternatives = alternatives.exclude(brand__icontains=excluded_brand)
        alternatives = alternatives.filter(price__lte=budget)
        if alternatives.exists():
            queryset = alternatives
            reason = 'alternative_brands'
        else:
            in_budget = category_queryset.filter(price__lte=budget)
            if selected_brand:
                in_budget = in_budget.exclude(brand__icontains=selected_brand)
            if excluded_brand:
                in_budget = in_budget.exclude(brand__icontains=excluded_brand)
            if in_budget.exists():
                queryset = in_budget
                reason = 'alternative_brands'
            elif selected_brand:
                same_brand = intent_queryset.filter(brand__icontains=selected_brand)
                if same_brand.exists():
                    queryset = same_brand
                    reason = 'same_brand_over_budget'
                else:
                    same_brand = category_queryset.filter(brand__icontains=selected_brand)
                    if same_brand.exists():
                        queryset = same_brand
                        reason = 'same_brand_over_budget'
    elif not queryset.exists() and matched_use_case:
        broader = category_queryset
        if selected_brand:
            broader = broader.filter(brand__icontains=selected_brand)
        if excluded_brand:
            broader = broader.exclude(brand__icontains=excluded_brand)
        if broader.exists():
            queryset = broader
            reason = 'broader_use_case'

    ranked = queryset.annotate(
        average_rating=Avg('reviews__rating'),
        review_count=Count('reviews'),
    ).order_by(F('average_rating').desc(nulls_last=True), '-review_count', '-created_at')
    recommended = list(ranked[:8])
    if return_reason:
        return recommended, reason
    return recommended


def _is_mostly_gibberish(message):
    text = _normalize_chatbot_text(message)
    if len(text) <= 3:
        return True
    if re.fullmatch(r'[a-z0-9\s]+', text) and len(re.findall(r'[a-z]', text)) <= 2:
        return True
    return False


def _chatbot_json_response(request, message, payload):
    reply = payload.get("reply", "")
    if isinstance(reply, str):
        normalized_reply = reply.strip()
        for _ in range(2):
            candidate = re.sub(
                r"^```(?:json)?\s*|\s*```$",
                "",
                normalized_reply,
                flags=re.IGNORECASE,
            ).strip()
            if not candidate.startswith("{"):
                break
            try:
                nested_reply = json.loads(candidate).get("reply")
            except (json.JSONDecodeError, AttributeError):
                break
            if not isinstance(nested_reply, str):
                break
            normalized_reply = nested_reply.strip()
        payload = {**payload, "reply": normalized_reply}

    history = request.session.get('chatbot_history', [])
    history.append({'role': 'user', 'text': message[:500]})
    history.append({'role': 'assistant', 'text': payload.get('reply', '')[:1000]})
    request.session['chatbot_history'] = history[-16:]

    user = get_logged_in_user(request)
    if user:
        today = timezone.localdate()
        with transaction.atomic():
            conversation, _ = CustomerAIChatConversation.objects.get_or_create(
                user=user,
                conversation_date=today,
            )
            CustomerAIChatTurn.objects.create(
                conversation=conversation,
                question=message[:1200],
                answer=payload.get('reply', '')[:10000],
            )
            conversation.save(update_fields=('updated_at',))
    return JsonResponse(payload)


@require_GET
def chatbot_history(request):
    user = get_logged_in_user(request)
    if not user:
        return JsonResponse({'success': False, 'error': 'Vui lòng đăng nhập để xem lịch sử trò chuyện.'}, status=401)

    today = timezone.localdate()
    conversation = (
        CustomerAIChatConversation.objects.filter(
            user=user,
            conversation_date=today,
        )
        .prefetch_related("turns")
        .first()
    )
    if conversation:
        return JsonResponse({
            'date': today.isoformat(),
            'turns': [
                {'question': turn.question, 'answer': turn.answer}
                for turn in conversation.turns.all()
            ],
        })

    history = request.session.get('chatbot_history', [])
    turns = []
    for index in range(0, len(history) - 1, 2):
        user_turn = history[index]
        assistant_turn = history[index + 1]
        if user_turn.get('role') == 'user' and assistant_turn.get('role') == 'assistant':
            turns.append({
                'question': user_turn.get('text', ''),
                'answer': assistant_turn.get('text', ''),
            })
    return JsonResponse({'turns': turns[-8:]})


def _get_customer_chat_history(request, limit=8):
    user = get_logged_in_user(request)
    if not user:
        return []
    recent_turns = list(
        CustomerAIChatTurn.objects.filter(conversation__user=user)
        .order_by("-created_at", "-id")[:limit]
    )
    history = []
    for turn in reversed(recent_turns):
        history.extend((
            {"role": "user", "text": turn.question[:800]},
            {"role": "assistant", "text": turn.answer[:800]},
        ))
    return history


def chatbot_response(request):
    """Trả lời câu hỏi khách hàng theo hướng dẫn của cửa hàng."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'reply': 'Yêu cầu không hợp lệ.'}, status=405)
    if not get_logged_in_user(request):
        return JsonResponse({
            'success': False,
            'reply': 'Vui lòng đăng nhập để sử dụng trợ lý AI.',
        }, status=401)

    try:
        if request.content_type == 'application/json':
            payload = json.loads(request.body.decode('utf-8') or '{}')
        else:
            payload = request.POST
    except (TypeError, ValueError, json.JSONDecodeError):
        payload = {}

    message = (payload.get('message') if isinstance(payload, dict) else '').strip()
    if not message:
        return JsonResponse({'success': False, 'reply': 'Bạn vui lòng nhập câu hỏi để tôi hỗ trợ.'}, status=400)
    if len(message) > 1200:
        return JsonResponse({
            'success': False,
            'reply': 'Tin nhắn phải không quá 1.200 ký tự.',
        }, status=400)

    session_context = request.session.get('chatbot_context', {})
    inferred_context = _infer_chatbot_context(message)
    lower_message = _normalize_chatbot_text(message)
    quick_reply = get_quick_customer_reply(message)
    if quick_reply:
        return _chatbot_json_response(request, message, {
            'success': True,
            'reply': quick_reply,
            'product_cards': [],
        })

    is_brand_listing = (
        inferred_context.get('brand')
        and not inferred_context.get('budget')
        and not inferred_context.get('use_case')
        and (
            lower_message == inferred_context['brand'].lower()
            or any(marker in lower_message for marker in ['cửa hàng có', 'có những', 'có mẫu nào', 'liệt kê', 'nào đang bán'])
        )
    )
    if is_brand_listing:
        session_context.pop('budget', None)
        session_context.pop('use_case', None)
        session_context.pop('exclude_brand', None)

    if 'không cần iphone' in lower_message or 'khong can iphone' in lower_message or 'không thích iphone' in lower_message or 'khong thich iphone' in lower_message:
        session_context = {k: v for k, v in session_context.items() if k not in {'brand', 'exclude_brand', 'use_case', 'category'}}

    if inferred_context.get('category') and session_context.get('category') and inferred_context['category'] != session_context.get('category'):
        session_context = {k: v for k, v in session_context.items() if k not in {'use_case', 'category'}}
    if inferred_context.get('brand') and session_context.get('brand') and inferred_context['brand'] != session_context.get('brand'):
        session_context = {k: v for k, v in session_context.items() if k not in {'use_case'}}
    if inferred_context.get('exclude_brand') and session_context.get('brand'):
        session_context = {k: v for k, v in session_context.items() if k not in {'brand', 'use_case'}}
    if inferred_context.get('use_case') and session_context.get('use_case') and inferred_context['use_case'] != session_context.get('use_case'):
        session_context = {k: v for k, v in session_context.items() if k not in {'use_case', 'category'}}

    if 'sinh viên' in lower_message or 'sinh vien' in lower_message or 'student' in lower_message:
        session_context.pop('use_case', None)
        session_context.pop('category', None)
        if 'điện thoại' in lower_message or 'smartphone' in lower_message or 'phone' in lower_message:
            session_context['category'] = 'smartphone'

    context_merged_message = _merge_chatbot_context(message, session_context)

    comparison_products = _find_comparison_products(context_merged_message)
    if comparison_products:
        cards = [{
            'id': product.id,
            'name': product.name,
            'price': int(product.price),
            'url': request.build_absolute_uri(reverse('product_detail', kwargs={'product_id': product.id})),
            'image': product.image.url if product.image else '',
        } for product in comparison_products]
        next_context = {**session_context, **_infer_chatbot_context(message)}
        conversation_history = _get_customer_chat_history(request, limit=8)
        ai_result = generate_chatbot_reply(
            message,
            comparison_products,
            next_context,
            conversation_history,
        )
        if ai_result and isinstance(ai_result, dict) and ai_result.get('reply'):
            return _chatbot_json_response(request, message, {
                'success': True,
                'reply': ai_result.get('reply'),
                'product_cards': ai_result.get('product_cards') or cards,
            })
        comparison_names = " và ".join(product.name for product in comparison_products)
        comparison_reply = (
            f"Bạn đang hỏi về {comparison_names}. "
            "Mời so sánh giá, thương hiệu, tình trạng tồn kho và nhu cầu sử dụng "
            "để chọn mẫu phù hợp."
        )
        return _chatbot_json_response(request, message, {
            'success': True,
            'reply': comparison_reply,
            'product_cards': cards,
        })

    specific_product = _find_specific_product(context_merged_message)
    if specific_product:
        product_url = request.build_absolute_uri(reverse('product_detail', kwargs={'product_id': specific_product.id}))
        product_image = specific_product.image.url if specific_product.image else ''
        reply = (
            f"Tôi thấy sản phẩm {specific_product.name} đang có trong cửa hàng. "
            f"Giá hiện tại là {specific_product.price:,}đ. "
            f"Bạn có thể xem chi tiết và đặt hàng ngay tại đây: {product_url}"
        )
        request.session['chatbot_context'] = {**session_context, **_infer_chatbot_context(message)}
        return _chatbot_json_response(request, message, {
            'success': True,
            'reply': reply,
            'product_url': product_url,
            'product_cards': [{
                'id': specific_product.id,
                'name': specific_product.name,
                'price': int(specific_product.price),
                'url': product_url,
                'image': product_image,
            }],
        })

    recommended_products, recommendation_reason = _get_recommendations(
        context_merged_message,
        session_context,
        return_reason=True,
    )
    if recommended_products:
        card_products = recommended_products[:3]
        cards = [{
            'id': product.id,
            'name': product.name,
            'price': int(product.price),
            'url': request.build_absolute_uri(reverse('product_detail', kwargs={'product_id': product.id})),
            'image': product.image.url if product.image else '',
        } for product in card_products]

        next_context = {**session_context, **_infer_chatbot_context(message)}
        request.session['chatbot_context'] = next_context
        conversation_history = _get_customer_chat_history(request, limit=8)
        product_names = ", ".join(product.name for product in card_products)

        try:
            ai_result = generate_chatbot_reply(
                message,
                recommended_products,
                next_context,
                conversation_history,
            )
            if ai_result and isinstance(ai_result, dict) and ai_result.get('reply'):
                return _chatbot_json_response(request, message, {
                    'success': True,
                    'reply': ai_result.get('reply'),
                    'product_cards': ai_result.get('product_cards') or cards,
                })
        except Exception:
            pass

        brand_text = ''
        matched_brand = None
        for brand_name in ['samsung', 'apple', 'xiaomi', 'oppo', 'vivo', 'asus', 'dell', 'hp', 'lenovo']:
            if brand_name in lower_message:
                matched_brand = brand_name.title()
                break
        if matched_brand:
            brand_text = f" theo thương hiệu {matched_brand}"

        product_names = ", ".join(product.name for product in recommended_products)
        if recommendation_reason == 'alternative_brands':
            requested_brand = next_context.get('brand', 'yêu cầu')
            budget_value = next_context.get('budget')
            budget_text = f" dưới {budget_value:,}đ" if budget_value else ''
            reply = (
                f"Hiện cửa hàng chưa có sản phẩm {requested_brand}{budget_text} phù hợp. "
                f"Trong ngân sách đó, các lựa chọn thay thế được ưu tiên theo đánh giá và độ mới là: {product_names}."
            )
            return _chatbot_json_response(request, message, {'success': True, 'reply': reply, 'product_cards': cards})
        if recommendation_reason == 'same_brand_over_budget':
            requested_brand = next_context.get('brand', 'hãng bạn chọn')
            reply = (
                f"Chưa có mẫu {requested_brand} trong ngân sách bạn nêu. "
                f"Các mẫu {requested_brand} phù hợp nhất theo đánh giá và độ mới hiện có là: {product_names}."
            )
            return _chatbot_json_response(request, message, {'success': True, 'reply': reply, 'product_cards': cards})
        need_context = 'sản phẩm phù hợp với nhu cầu của bạn'
        if 'sinh viên' in lower_message or 'sinh vien' in lower_message or 'student' in lower_message:
            if 'điện thoại' in lower_message or 'smartphone' in lower_message or 'phone' in lower_message or next_context.get('category') == 'smartphone':
                need_context = 'điện thoại tầm trung cho sinh viên'
            elif 'laptop' in lower_message or next_context.get('category') == 'laptop':
                need_context = 'laptop cho sinh viên'
        elif 'học tập' in lower_message or 'hoc tap' in lower_message or 'study' in lower_message or next_context.get('use_case') == 'study':
            need_context = 'laptop cho học tập'
        elif 'game' in lower_message or 'gaming' in lower_message or next_context.get('use_case') == 'gaming':
            need_context = 'laptop gaming'
        elif 'chụp ảnh' in lower_message or 'chup anh' in lower_message or 'camera' in lower_message or 'selfie' in lower_message or next_context.get('use_case') == 'camera':
            need_context = 'điện thoại chụp ảnh đẹp'
        elif 'văn phòng' in lower_message or 'van phong' in lower_message or 'office' in lower_message or 'làm việc' in lower_message or 'lam viec' in lower_message or next_context.get('use_case') == 'office':
            need_context = 'laptop văn phòng'
        elif 'điện thoại' in lower_message or 'smartphone' in lower_message or 'phone' in lower_message or next_context.get('category') == 'smartphone':
            need_context = 'điện thoại phù hợp'

        if 'trong khoảng' in lower_message or 'khoảng' in lower_message or 'dưới' in lower_message or 'duoi' in lower_message or 'tối đa' in lower_message or 'toi da' in lower_message or 'budget' in lower_message:
            budget_note = ' trong ngân sách bạn đang cân nhắc'
        else:
            budget_note = ''

        reply = (
            f"Nếu bạn đang tìm {need_context}{budget_note}, tôi gợi ý bạn một số lựa chọn phù hợp{brand_text}: {product_names}. "
            "Bạn có thể xem chi tiết qua các sản phẩm dưới đây để chọn mẫu phù hợp nhất."
        )
        return _chatbot_json_response(request, message, {'success': True, 'reply': reply, 'product_cards': cards})

    if inferred_context.get('brand') and not inferred_context.get('budget'):
        requested_brand = inferred_context['brand']
        available_brands = list(
            Product.objects.filter(category='smartphone')
            .exclude(brand__iexact=requested_brand)
            .exclude(brand='')
            .order_by('brand')
            .values_list('brand', flat=True)
            .distinct()[:4]
        )
        brand_suggestions = ', '.join(available_brands)
        alternative_note = (
            f" Hiện cửa hàng có các hãng khác như {brand_suggestions}."
            if brand_suggestions else ''
        )
        response_reply = (
            f"Hiện cửa hàng chưa có điện thoại {requested_brand}.{alternative_note} "
            "Bạn muốn tìm máy trong khoảng ngân sách bao nhiêu và ưu tiên camera, pin, chơi game hay nhu cầu khác?"
        )
    elif inferred_context.get('brand') and inferred_context.get('budget'):
        response_reply = (
            f"Tôi chưa tìm thấy sản phẩm {inferred_context['brand']} phù hợp với ngân sách "
            f"dưới {inferred_context['budget']:,}đ. Bạn có thể tăng ngân sách hoặc cho phép "
            "tôi gợi ý thêm thương hiệu khác."
        )
    elif not lower_message or _is_mostly_gibberish(lower_message):
        response_reply = 'Tôi không hiểu rõ ý bạn. Bạn muốn tìm laptop, điện thoại, tablet hay phụ kiện? Nếu có ngân sách hoặc mục đích sử dụng, tôi sẽ gợi ý nhanh hơn.'
    elif any(keyword in lower_message for keyword in ['xin chào', 'hello', 'hi', 'chào', 'hey']):
        response_reply = 'Xin chào! Tôi là trợ lý hỗ trợ của HUY PHAT STORE. Tôi có thể giúp bạn tìm sản phẩm, giải đáp về đặt hàng và thanh toán.'
    elif any(keyword in lower_message for keyword in ['ngoài điện thoại', 'ngoài smartphone', 'ngoài phone', 'khác ngoài điện thoại', 'ngoài điện thoại thì', 'không phải điện thoại', 'không phải smartphone']):
        response_reply = 'Ngoài điện thoại, chúng tôi còn có nhiều lựa chọn khác như Laptop, Tablet và các Phụ kiện di động. Bạn có thể xem danh mục Laptop, Tablet hoặc Phụ kiện để tìm sản phẩm phù hợp với nhu cầu của mình.'
    elif any(keyword in lower_message for keyword in ['điện thoại', 'smartphone', 'phone']):
        response_reply = 'Chúng tôi có đa dạng điện thoại từ các thương hiệu nổi tiếng như Samsung, Apple, Xiaomi, OPPO, Vivo... Bạn có thể xem danh mục điện thoại trong cửa hàng để chọn mẫu phù hợp với nhu cầu.'
    elif any(keyword in lower_message for keyword in ['laptop', 'máy tính', 'pc']):
        response_reply = 'Cửa hàng hiện có nhiều mẫu laptop cho học tập, làm việc và gaming với mức giá đa dạng. Bạn có thể truy cập danh mục Laptop để xem các sản phẩm tốt nhất.'
    elif any(keyword in lower_message for keyword in ['tablet', 'ipad', 'máy tính bảng']):
        response_reply = 'Chúng tôi cung cấp tablet cho học tập, làm việc và giải trí với nhiều dung lượng và thương hiệu khác nhau.'
    elif any(keyword in lower_message for keyword in ['phụ kiện', 'tai nghe', 'cáp', 'sạc', 'accessory', 'ốp lưng']):
        response_reply = 'Cửa hàng có các phụ kiện di động như tai nghe, ốp lưng, sạc, cáp và nhiều tiện ích khác để nâng cấp trải nghiệm sử dụng.'
    elif any(keyword in lower_message for keyword in ['sale', 'khuyến mãi', 'giảm giá', 'mua giá rẻ']):
        response_reply = 'Bạn có thể xem chương trình Sale Sốc của cửa hàng để tìm những sản phẩm đang giảm giá mạnh và ưu đãi hấp dẫn.'
    elif any(keyword in lower_message for keyword in ['đặt hàng', 'mua hàng', 'thanh toán', 'checkout', 'giỏ hàng']):
        response_reply = 'Quy trình đặt hàng rất đơn giản: chọn sản phẩm, thêm vào giỏ hàng, điền thông tin nhận hàng, chọn phương thức thanh toán và xác nhận đơn hàng. Nếu cần, tôi có thể hướng dẫn từng bước.'
    elif any(keyword in lower_message for keyword in ['giao hàng', 'ship', 'vận chuyển', 'đơn hàng']):
        response_reply = 'Sau khi đặt hàng, đơn sẽ được xử lý và vận chuyển theo thời gian quy định. Bạn có thể xem trạng thái đơn hàng trong phần Lịch sử đơn hàng.'
    elif any(keyword in lower_message for keyword in ['liên hệ', 'hỗ trợ', 'hotline', 'zalo', 'call']):
        response_reply = 'Bạn có thể liên hệ trực tiếp qua trang Liên Hệ hoặc gửi thông tin cần hỗ trợ để nhân viên của HUY PHAT STORE phản hồi nhanh nhất.'
    elif any(keyword in lower_message for keyword in ['đăng nhập', 'tài khoản', 'account']):
        response_reply = 'Để đăng nhập, bạn cần nhập email và mật khẩu đã đăng ký. Nếu chưa có tài khoản, hãy chọn Đăng Ký để tạo tài khoản mới.'
    else:
        try:
            ai_result = generate_chatbot_reply(
                message,
                [],
                session_context,
                _get_customer_chat_history(request, limit=8),
            )
            if ai_result and isinstance(ai_result, dict) and ai_result.get('reply'):
                return _chatbot_json_response(request, message, {
                    'success': True,
                    'reply': ai_result.get('reply'),
                    'product_cards': ai_result.get('product_cards') or [],
                })
        except Exception:
            pass
        response_reply = 'Tôi có thể hỗ trợ bạn về sản phẩm, chương trình khuyến mãi, thanh toán, vận chuyển và liên hệ của HUY PHAT STORE. Bạn có thể hỏi theo cách ngắn gọn hơn hoặc chọn danh mục sản phẩm cần tìm.'

    request.session['chatbot_context'] = {**session_context, **_infer_chatbot_context(message)}
    return _chatbot_json_response(request, message, {'success': True, 'reply': response_reply})

def logout(request):
    if 'user_id' in request.session:
        del request.session['user_id']
    if 'user_email' in request.session:
        del request.session['user_email']
    if 'user_name' in request.session:
        del request.session['user_name']
    request.session.flush()  # Xóa toàn bộ session data
    return redirect('index')

def _annotate_customer_coupon_status(customer_coupons, now):
    for customer_coupon in customer_coupons:
        coupon = customer_coupon.coupon
        is_expired = (
            customer_coupon.status == "expired"
            or not coupon.is_active
            or (coupon.ends_at and now > coupon.ends_at)
            or (
                customer_coupon.expires_at
                and now >= customer_coupon.expires_at
            )
        )
        if customer_coupon.status == "redeemed":
            customer_coupon.status_text = "Đã sử dụng"
            customer_coupon.status_class = "redeemed"
        elif is_expired:
            customer_coupon.status_text = "Hết hạn"
            customer_coupon.status_class = "expired"
        else:
            customer_coupon.status_text = customer_coupon.get_status_display()
            customer_coupon.status_class = "available"
        customer_coupon.is_usable = (
            customer_coupon.status == "available" and not is_expired
        )


def info(request):
    user = get_logged_in_user(request)
    if not user:
        messages.error(request, 'Vui lòng đăng nhập!')
        return redirect('login')

    user_name = request.session.get('user_name', None)
    reviews = Review.objects.filter(user=user).select_related('product').order_by('-created_at')
    now = timezone.now()
    reward_offers = Coupon.objects.filter(
        is_active=True,
        points_cost__gt=0,
    ).filter(
        Q(starts_at__isnull=True) | Q(starts_at__lte=now),
    ).filter(
        Q(ends_at__isnull=True) | Q(ends_at__gte=now),
    ).annotate(
        user_exchange_count=Count(
            "customer_coupons",
            filter=Q(customer_coupons__user=user),
        ),
        available_voucher_count=Count(
            "customer_coupons",
            filter=Q(customer_coupons__status="available"),
        ),
    ).order_by("points_cost", "code")
    for offer in reward_offers:
        offer.can_exchange = (
            offer.user_exchange_count < offer.max_exchange_per_user
            and (
                offer.exchange_limit is None
                or offer.exchanged_count < offer.exchange_limit
            )
            and (
                offer.usage_limit is None
                or offer.uses_count + offer.available_voucher_count < offer.usage_limit
            )
        )

    return render(request, 'info.html', {
        'user': user,
        'user_name': user_name,
        'reviews': reviews,
        'loyalty': get_loyalty_summary(user),
        'loyalty_tiers': RANK_TIERS,
        'reward_offers': reward_offers,
    })


def my_vouchers(request):
    user = get_logged_in_user(request)
    if not user:
        messages.error(request, 'Vui lòng đăng nhập để xem voucher của bạn.')
        return redirect('login')

    if request.method == "POST":
        code = request.POST.get("coupon_code", "").strip().upper()
        if not code:
            messages.error(
                request,
                "Vui lòng nhập mã voucher.",
                extra_tags="voucher-code",
            )
        else:
            try:
                with transaction.atomic():
                    coupon = Coupon.objects.select_for_update().filter(code=code).first()
                    if not coupon:
                        raise ValueError("Mã voucher không tồn tại.")
                    if coupon.points_cost is not None:
                        raise ValueError("Voucher này cần đổi bằng điểm tại trang tài khoản.")
                    if coupon.is_recommendation_voucher or coupon.recommendation_product_id:
                        raise ValueError("Voucher gợi ý sản phẩm chỉ có thể nhận tại sản phẩm áp dụng.")

                    now = timezone.now()
                    if not coupon.is_active:
                        raise ValueError("Voucher này hiện không hoạt động.")
                    if coupon.starts_at and now < coupon.starts_at:
                        raise ValueError("Voucher chưa đến thời gian sử dụng.")
                    if coupon.ends_at and now > coupon.ends_at:
                        raise ValueError("Voucher đã hết hạn.")
                    if CustomerCoupon.objects.filter(
                        user=user,
                        coupon=coupon,
                        status="available",
                    ).exists():
                        raise ValueError("Voucher này đã có trong kho của bạn.")

                    customer_usage_count = (
                        Order.objects.filter(user=user)
                        .filter(Q(coupon=coupon) | Q(applied_coupons__coupon=coupon))
                        .exclude(status="cancelled")
                        .distinct()
                        .count()
                    )
                    if customer_usage_count >= coupon.max_exchange_per_user:
                        raise ValueError("Bạn đã đạt giới hạn sử dụng voucher này.")

                    if coupon.usage_limit is not None:
                        reserved_vouchers = CustomerCoupon.objects.filter(
                            coupon=coupon,
                            status="available",
                        ).count()
                        if coupon.uses_count + reserved_vouchers >= coupon.usage_limit:
                            raise ValueError("Voucher đã hết lượt sử dụng.")

                    CustomerCoupon.objects.create(user=user, coupon=coupon)
            except ValueError as error:
                messages.error(request, str(error), extra_tags="voucher-code")
            else:
                messages.success(
                    request,
                    f"Đã lưu voucher {coupon.code} vào kho của bạn.",
                    extra_tags="voucher-code",
                )
        return redirect("my_vouchers")

    now = timezone.now()
    customer_coupons = list(
        CustomerCoupon.objects.filter(user=user)
        .select_related("coupon", "recommendation_product")
        .order_by("-created_at", "-id")
    )
    _annotate_customer_coupon_status(customer_coupons, now)

    voucher_counts = {
        "available": sum(
            customer_coupon.status_class == "available"
            for customer_coupon in customer_coupons
        ),
        "redeemed": sum(
            customer_coupon.status_class == "redeemed"
            for customer_coupon in customer_coupons
        ),
        "expired": sum(
            customer_coupon.status_class == "expired"
            for customer_coupon in customer_coupons
        ),
    }
    voucher_filter = request.GET.get("status", "available")
    if voucher_filter not in voucher_counts:
        voucher_filter = "available"
    visible_customer_coupons = [
        customer_coupon
        for customer_coupon in customer_coupons
        if customer_coupon.status_class == voucher_filter
    ]

    return render(request, "my_vouchers.html", {
        "user": user,
        "user_name": request.session.get("user_name"),
        "customer_coupons": visible_customer_coupons,
        "voucher_counts": voucher_counts,
        "voucher_filter": voucher_filter,
        "voucher_filter_count": len(visible_customer_coupons),
    })


@require_POST
def checkout_benefit_preview(request):
    user = get_logged_in_user(request)
    if not user:
        return JsonResponse({"error": "Vui lòng đăng nhập để xem ưu đãi."}, status=401)

    coupon_code = request.POST.get("coupon_code", "").strip()
    points_to_redeem = request.POST.get("points_to_redeem", "0").strip()
    try:
        selected_customer_coupon_ids = _parse_checkout_coupon_ids(
            request.POST.get("selected_customer_coupon_ids")
        )
    except ValueError as error:
        return JsonResponse({"error": str(error)}, status=400)
    subtotal_raw = request.POST.get("subtotal_amount", "").strip()
    if not subtotal_raw.isdigit():
        return JsonResponse({"error": "Giá trị đơn hàng không hợp lệ."}, status=400)

    checkout_items = None
    items_raw = request.POST.get("items", "").strip()
    if items_raw:
        try:
            raw_items = json.loads(items_raw)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Danh sách sản phẩm không hợp lệ."}, status=400)
        if not isinstance(raw_items, list) or not raw_items:
            return JsonResponse({"error": "Danh sách sản phẩm không hợp lệ."}, status=400)
        checkout_items = []
        for item in raw_items:
            if (
                not isinstance(item, list)
                or len(item) != 2
                or isinstance(item[0], bool)
                or isinstance(item[1], bool)
                or not isinstance(item[0], int)
                or not isinstance(item[1], int)
                or item[0] < 1
                or item[1] < 1
            ):
                return JsonResponse({"error": "Danh sách sản phẩm không hợp lệ."}, status=400)
            checkout_items.append((item[0], item[1]))

    try:
        benefits = preview_checkout_benefits(
            user=user,
            coupon_code=coupon_code,
            points_to_redeem=points_to_redeem,
            subtotal_amount=int(subtotal_raw),
            items=checkout_items,
            customer_coupon_ids=selected_customer_coupon_ids,
        )
    except ValueError as error:
        error_response = {"error": str(error)}
        try:
            no_points_benefits = preview_checkout_benefits(
                user=user,
                coupon_code=coupon_code,
                points_to_redeem=0,
                subtotal_amount=int(subtotal_raw),
                items=checkout_items,
                customer_coupon_ids=selected_customer_coupon_ids,
            )
        except ValueError:
            pass
        else:
            error_response["max_redeemable_points"] = (
                no_points_benefits["max_redeemable_points"]
            )
        return JsonResponse(error_response, status=400)

    return JsonResponse({
        "discount_amount": (
            benefits["coupon_discount_amount"]
            + benefits["points_discount_amount"]
        ),
        "coupon_discount_amount": benefits["coupon_discount_amount"],
        "points_discount_amount": benefits["points_discount_amount"],
        "total_amount": benefits["total_amount"],
        "max_redeemable_points": benefits["max_redeemable_points"],
        "applied_coupons": benefits["applied_coupons"],
    })


def _parse_checkout_coupon_ids(raw_value):
    if raw_value is None:
        return None
    raw_value = raw_value.strip()
    if not raw_value:
        return []
    values = raw_value.split(",")
    if any(not value.isdigit() or int(value) < 1 for value in values):
        raise ValueError("Danh sách voucher đã chọn không hợp lệ.")
    return list(dict.fromkeys(int(value) for value in values))


def _available_checkout_vouchers(user, items):
    requested_quantities = {}
    for product_id, quantity in items:
        requested_quantities[product_id] = (
            requested_quantities.get(product_id, 0) + quantity
        )
    products = Product.objects.in_bulk(requested_quantities)
    if len(products) != len(requested_quantities):
        return []
    now = timezone.now()
    actual_subtotal = sum(
        products[product_id].price * quantity
        for product_id, quantity in requested_quantities.items()
    )
    applications = get_checkout_coupon_applications(
        user=user,
        coupon_code="",
        subtotal_amount=actual_subtotal,
        products=list(products.values()),
        requested_quantities=requested_quantities,
    )
    default_coupon_ids = {
        customer_coupon.pk
        for _, customer_coupon in applications
        if customer_coupon is not None
    }
    eligible_coupon_ids = {
        coupon.pk
        for coupon, _ in applications
    }
    customer_coupons = list(
        CustomerCoupon.objects.filter(
            user=user,
            status="available",
            coupon__is_active=True,
        ).filter(
            Q(coupon__starts_at__isnull=True) | Q(coupon__starts_at__lte=now),
            Q(coupon__ends_at__isnull=True) | Q(coupon__ends_at__gte=now),
            Q(expires_at__isnull=True) | Q(expires_at__gt=now),
        ).select_related(
            "coupon",
            "recommendation_product",
        ).order_by("-created_at", "-id")
    )
    for customer_coupon in customer_coupons:
        customer_coupon.is_checkout_eligible = (
            customer_coupon.pk in default_coupon_ids
        )
        if customer_coupon.is_checkout_eligible:
            customer_coupon.checkout_unavailable_reason = ""
        elif customer_coupon.coupon_id in eligible_coupon_ids:
            customer_coupon.checkout_unavailable_reason = (
                "Chỉ có thể áp dụng một voucher cùng mã cho mỗi đơn hàng."
            )
        else:
            customer_coupon.checkout_unavailable_reason = (
                "Không đủ điều kiện với giỏ hàng hiện tại."
            )
    return customer_coupons


@require_POST
def exchange_reward_coupon(request, coupon_id):
    user = get_logged_in_user(request)
    if not user:
        messages.error(request, "Vui lòng đăng nhập để đổi ưu đãi.")
        return redirect("login")

    try:
        customer_coupon = exchange_points_for_coupon(user.pk, coupon_id)
    except Coupon.DoesNotExist:
        messages.error(request, "Ưu đãi không tồn tại.")
    except ValueError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            f"Đổi ưu đãi {customer_coupon.coupon.code} thành công. "
            "Điểm đã đổi không được hoàn lại; voucher còn hiệu lực sẽ được trả vào kho nếu đơn bị hủy.",
        )
    return redirect("info")


def edit_profile(request):
    user = get_logged_in_user(request)
    if not user:
        messages.error(request, 'Vui lòng đăng nhập để chỉnh sửa thông tin!')
        return redirect('login')

    if request.method == 'POST':
        address_action = request.POST.get("address_action", "").strip()
        if address_action == "add":
            new_address = request.POST.get("new_address", "").strip()
            label = request.POST.get("address_label", "").strip()
            if not new_address:
                messages.error(request, "Vui lòng nhập địa chỉ muốn lưu.")
            elif len(label) > 80:
                messages.error(request, "Tên địa chỉ không được vượt quá 80 ký tự.")
            else:
                saved_address = save_user_address(user, new_address, label)
                messages.success(request, "Địa chỉ đã được lưu.")
            return redirect("edit_profile")

        if address_action in {"default", "delete"}:
            address_id = request.POST.get("address_id", "").strip()
            saved_address = user.saved_addresses.filter(pk=address_id).first()
            if not saved_address:
                messages.error(request, "Địa chỉ không hợp lệ.")
                return redirect("edit_profile")

            if address_action == "default":
                set_default_user_address(user, saved_address)
                messages.success(request, "Đã cập nhật địa chỉ mặc định.")
            else:
                was_default = saved_address.is_default
                saved_address.delete()
                if was_default:
                    replacement = user.saved_addresses.first()
                    if replacement:
                        set_default_user_address(user, replacement)
                    else:
                        user.address = ""
                        user.save(update_fields=["address"])
                messages.success(request, "Đã xóa địa chỉ.")
            return redirect("edit_profile")

        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip()
        phone = request.POST.get('phone', '').strip()
        address = request.POST.get('address', '').strip()

        if not name or not email or not phone or not address:
            messages.error(request, 'Vui lòng nhập đầy đủ họ tên, email, số điện thoại và địa chỉ.')
        elif User.objects.filter(email=email).exclude(id=user.id).exists():
            messages.error(request, 'Email này đã được sử dụng bởi tài khoản khác.')
        else:
            user.name = name
            user.email = email
            user.phone = phone
            saved_default = user.saved_addresses.filter(is_default=True).first()
            alternative = user.saved_addresses.filter(address__iexact=address).first()
            if alternative:
                set_default_user_address(user, alternative)
            elif saved_default:
                saved_default.address = address
                saved_default.label = saved_default.label or "Địa chỉ mặc định"
                saved_default.save(update_fields=["address", "label"])
                user.address = address
            else:
                user.address = address
                save_user_address(user, address, "Địa chỉ mặc định", make_default=True)
            user.save()
            request.session['user_name'] = user.name
            messages.success(request, 'Cập nhật thông tin thành công.')
            return redirect('info')

    user_name = request.session.get('user_name', None)
    return render(request, 'edit_profile.html', {
        'user': user,
        'saved_addresses': user.saved_addresses.all(),
        'user_name': user_name,
    })


def change_password(request):
    user = get_logged_in_user(request)
    if not user:
        messages.error(request, 'Vui lòng đăng nhập để đổi mật khẩu!')
        return redirect('login')

    if request.method == 'POST':
        current_password = request.POST.get('current_password', '')
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if current_password != user.password:
            messages.error(request, 'Mật khẩu hiện tại không chính xác.')
        elif not new_password or not confirm_password:
            messages.error(request, 'Vui lòng nhập đầy đủ thông tin để đổi mật khẩu.')
        elif new_password != confirm_password:
            messages.error(request, 'Mật khẩu mới và xác nhận mật khẩu không trùng khớp.')
        else:
            user.password = new_password
            user.save()
            messages.success(request, 'Đổi mật khẩu thành công. Vui lòng đăng nhập lại.')
            return redirect('login')

    return render(request, 'change_password.html', {
        'user_name': request.session.get('user_name', None),
    })


def contact(request):
    user_name = request.session.get('user_name', None)
    contact_data = {
        'name': '',
        'email': '',
        'phone': '',
        'address': '',
        'message': '',
    }

    if request.method == 'POST':
        contact_data['name'] = strip_tags(request.POST.get('name', '').strip())
        contact_data['email'] = strip_tags(request.POST.get('email', '').strip())
        contact_data['phone'] = strip_tags(request.POST.get('phone', '').strip())
        contact_data['address'] = strip_tags(request.POST.get('address', '').strip())
        contact_data['message'] = strip_tags(request.POST.get('message', '').strip())

        if not contact_data['name']:
            messages.error(request, 'Vui lòng nhập họ tên.')
        elif not contact_data['email']:
            messages.error(request, 'Vui lòng nhập email.')
        elif not contact_data['phone']:
            messages.error(request, 'Vui lòng nhập số điện thoại.')
        elif not contact_data['message']:
            messages.error(request, 'Vui lòng nhập nội dung cần gửi.')
        else:
            ContactMessage.objects.create(
                name=contact_data['name'],
                email=contact_data['email'],
                phone=contact_data['phone'],
                address=contact_data['address'],
                message=contact_data['message'],
            )

            admin_email = 'kitzachuy@gmail.com'
            send_mail(
                subject=f'Liên hệ mới từ {contact_data["name"]}',
                message=(
                    f'Bạn có một liên hệ mới từ {contact_data["name"]}.\n\n'
                    f'Email: {contact_data["email"]}\n'
                    f'Phone: {contact_data["phone"]}\n'
                    f'Address: {contact_data["address"]}\n\n'
                    f'Message:\n{contact_data["message"]}\n'
                ),
                from_email=None,
                recipient_list=[admin_email],
                fail_silently=True,
            )

            messages.success(request, 'Thông tin liên hệ đã được gửi. Chúng tôi sẽ phản hồi trong thời gian sớm nhất!')
            contact_data = {key: '' for key in contact_data}

    return render(request, 'contact.html', {
        'user_name': user_name,
        'contact_data': contact_data,
    })


def product_detail(request, product_id):
    """Hiển thị chi tiết sản phẩm"""
    user_name = request.session.get('user_name', None)
    user = get_logged_in_user(request)
    rating_filter = request.GET.get('rating_filter')
    review_form = ReviewSubmissionForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
    )

    try:
        product = Product.objects.get(id=product_id)
        if user and request.method == "GET":
            record_product_view(user, product)
        recent_product_ids = request.session.get("recently_viewed_product_ids", [])
        if not isinstance(recent_product_ids, list):
            recent_product_ids = []
        recent_product_ids = [
            viewed_id for viewed_id in recent_product_ids
            if isinstance(viewed_id, int) and viewed_id != product.id
        ]
        request.session["recently_viewed_product_ids"] = [product.id, *recent_product_ids[:6]]
        request.session.modified = True

        has_purchased_product = False
        if user:
            has_purchased_product = Order.objects.filter(
                user=user,
                items__product=product,
                status__in=['delivered_received_payment', 'completed'],
            ).exists()

        if request.method == 'POST':
            if not user:
                messages.error(request, 'Vui lòng đăng nhập để gửi đánh giá!')
                return redirect('login')

            if not has_purchased_product:
                messages.error(request, 'Bạn chỉ có thể đánh giá sau khi đã nhận sản phẩm này.')
            elif review_form.is_valid():
                review = Review.objects.create(
                    product=product,
                    user=user,
                    rating=int(review_form.cleaned_data["rating"]),
                    comment=review_form.cleaned_data["comment"],
                )
                media = [
                    ReviewMedia(
                        review=review,
                        file=upload,
                        media_type=media_type,
                    )
                    for media_type, field_name in (("image", "images"), ("video", "videos"))
                    for upload in review_form.cleaned_data[field_name]
                ]
                ReviewMedia.objects.bulk_create(media)
                messages.success(request, 'Cảm ơn bạn đã gửi đánh giá!')
                return redirect(reverse('product_detail', kwargs={'product_id': product_id}))
            else:
                for field_errors in review_form.errors.values():
                    for error in field_errors:
                        messages.error(request, error)

        # Lấy tất cả ảnh của sản phẩm
        images = product.images.all()

        # Parse description thành danh sách (key, value)
        specs = _parse_product_specs(product)

        reviews = product.reviews.select_related('user').prefetch_related(
            "media_files"
        ).order_by('-created_at')
        selected_rating_filter = None
        if rating_filter and rating_filter.isdigit():
            selected_rating_filter = int(rating_filter)
            if 1 <= selected_rating_filter <= 5:
                reviews = reviews.filter(rating=selected_rating_filter)
            else:
                selected_rating_filter = None

        review_counts = [
            {'star': i, 'count': product.reviews.filter(rating=i).count()}
            for i in range(5, 0, -1)
        ]
        total_reviews = product.reviews.count()
        average_rating = product.reviews.aggregate(avg=Avg('rating'))['avg'] or 0.0
        average_rating = round(average_rating, 1)

        # Lấy sản phẩm liên quan: cùng category, loại bỏ sản phẩm hiện tại
        related_products = Product.objects.filter(category=product.category).exclude(id=product.id).order_by('-created_at')[:6]
        viewed_products_by_id = Product.objects.in_bulk(recent_product_ids[:6])
        recently_viewed_products = [
            viewed_products_by_id[viewed_id]
            for viewed_id in recent_product_ids[:6]
            if viewed_id in viewed_products_by_id
        ]

        return render(request, 'product_detail.html', {
            'product': product,
            'images': images,
            'specs': specs,
            'user_name': user_name,
            'reviews': reviews,
            'review_counts': review_counts,
            'total_reviews': total_reviews,
            'average_rating': average_rating,
            'selected_rating_filter': selected_rating_filter,
            'related_products': related_products,
            'recently_viewed_products': recently_viewed_products,
            'has_purchased_product': has_purchased_product,
            'review_form': review_form,
        })
    except Product.DoesNotExist:
        messages.error(request, 'Sản phẩm không tồn tại!')
        return redirect('product_list')


@require_POST
def claim_product_recommendation_voucher(request, product_id):
    user = get_logged_in_user(request)
    if not user:
        return JsonResponse({"error": "Vui lòng đăng nhập để nhận voucher."}, status=401)

    product = get_object_or_404(Product, pk=product_id)
    try:
        customer_coupon, created = claim_recommendation_voucher(user, product)
    except ValueError as error:
        return JsonResponse({"error": str(error)}, status=400)

    if customer_coupon.status == "expired":
        return JsonResponse(
            {"error": "Voucher này đã hết hạn và không thể nhận lại."},
            status=410,
        )
    if customer_coupon.status == "redeemed":
        return JsonResponse(
            {"error": "Voucher này đã được sử dụng."},
            status=409,
        )

    coupon = customer_coupon.coupon
    return JsonResponse({
        "code": coupon.code,
        "product": product.name,
        "discount_type": coupon.discount_type,
        "discount_value": coupon.discount_value,
        "maximum_discount_amount": (
            int(coupon.maximum_discount_amount)
            if coupon.maximum_discount_amount is not None
            else None
        ),
        "minimum_order_amount": int(coupon.minimum_order_amount),
        "expires_at": customer_coupon.expires_at.isoformat(),
        "created": created,
    }, status=201 if created else 200)


COMPARISON_SESSION_KEY = 'comparison_product_ids'
MAX_COMPARISON_PRODUCTS = 3


def _parse_product_specs(product):
    specs = []
    for line in product.description.splitlines():
        line = line.strip()
        if line and ':' in line:
            key, value = line.split(':', 1)
            if key.strip():
                specs.append((key.strip(), value.strip()))
    return specs


def _comparison_products(request):
    stored_ids = request.session.get(COMPARISON_SESSION_KEY, [])
    if not isinstance(stored_ids, list):
        stored_ids = []

    product_ids = []
    for value in stored_ids:
        if str(value).isdigit():
            product_id = int(value)
            if product_id not in product_ids:
                product_ids.append(product_id)
        if len(product_ids) == MAX_COMPARISON_PRODUCTS:
            break

    products_by_id = Product.objects.in_bulk(product_ids)
    products = [products_by_id[product_id] for product_id in product_ids if product_id in products_by_id]
    if products:
        category = products[0].category
        products = [product for product in products if product.category == category]

    normalized_ids = [product.id for product in products]
    if stored_ids != normalized_ids:
        request.session[COMPARISON_SESSION_KEY] = normalized_ids
    return products


def _comparison_product_data(product):
    return {
        'id': product.id,
        'name': product.name,
        'category': product.category,
        'category_label': product.get_category_display(),
        'price': str(product.price),
        'original_price': str(product.original_price) if product.original_price else '',
        'discount_percent': product.discount_percent,
        'image': product.image.url if product.image else '',
        'url': reverse('product_detail', kwargs={'product_id': product.id}),
    }


def _comparison_state_data(request):
    products = _comparison_products(request)
    return {
        'success': True,
        'items': [_comparison_product_data(product) for product in products],
        'count': len(products),
        'limit': MAX_COMPARISON_PRODUCTS,
    }


def comparison_state(request):
    if request.method != 'GET':
        return JsonResponse({'success': False, 'message': 'Yêu cầu không hợp lệ.'}, status=405)
    return JsonResponse(_comparison_state_data(request))


def add_comparison_product(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Yêu cầu không hợp lệ.'}, status=405)

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({'success': False, 'message': 'Dữ liệu sản phẩm không hợp lệ.'}, status=400)

    product_id = payload.get('product_id') if isinstance(payload, dict) else None
    if not str(product_id or '').isdigit():
        return JsonResponse({'success': False, 'message': 'Vui lòng chọn sản phẩm hợp lệ.'}, status=400)

    product = Product.objects.filter(id=int(product_id)).first()
    if product is None:
        return JsonResponse({'success': False, 'message': 'Sản phẩm không tồn tại.'}, status=404)

    products = _comparison_products(request)
    if any(item.id == product.id for item in products):
        return JsonResponse({**_comparison_state_data(request), 'message': 'Sản phẩm đã có trong danh sách so sánh.'})

    if products and products[0].category != product.category:
        return JsonResponse({
            **_comparison_state_data(request),
            'message': 'Chỉ có thể so sánh các sản phẩm cùng loại.',
        }, status=400)

    if len(products) >= MAX_COMPARISON_PRODUCTS:
        return JsonResponse({
            **_comparison_state_data(request),
            'message': 'Bạn chỉ có thể so sánh tối đa 3 sản phẩm cùng lúc.',
        }, status=400)

    request.session[COMPARISON_SESSION_KEY] = [item.id for item in products] + [product.id]
    return JsonResponse({
        **_comparison_state_data(request),
        'message': 'Đã thêm sản phẩm vào danh sách so sánh.',
    })


def remove_comparison_product(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Yêu cầu không hợp lệ.'}, status=405)

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({'success': False, 'message': 'Dữ liệu sản phẩm không hợp lệ.'}, status=400)

    product_id = payload.get('product_id') if isinstance(payload, dict) else None
    if not str(product_id or '').isdigit():
        return JsonResponse({'success': False, 'message': 'Vui lòng chọn sản phẩm hợp lệ.'}, status=400)

    products = _comparison_products(request)
    request.session[COMPARISON_SESSION_KEY] = [
        product.id for product in products if product.id != int(product_id)
    ]
    return JsonResponse({
        **_comparison_state_data(request),
        'message': 'Đã xóa sản phẩm khỏi danh sách so sánh.',
    })


def clear_comparison(request):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Yêu cầu không hợp lệ.'}, status=405)
    request.session[COMPARISON_SESSION_KEY] = []
    return JsonResponse({
        **_comparison_state_data(request),
        'message': 'Đã xóa danh sách so sánh.',
    })


def compare_products(request):
    products = _comparison_products(request)
    category = products[0].category if products else ''
    spec_names = []
    product_specs = []
    for product in products:
        specs = dict(_parse_product_specs(product))
        product_specs.append(specs)
        for name in specs:
            if name not in spec_names:
                spec_names.append(name)

    comparison_rows = [
        {'name': name, 'values': [specs.get(name, '') or 'Chưa cập nhật' for specs in product_specs]}
        for name in spec_names
    ]
    related_products = Product.objects.none()
    if category:
        related_products = Product.objects.filter(category=category).exclude(
            id__in=[product.id for product in products]
        ).order_by('-created_at')[:8]

    return render(request, 'compare_products.html', {
        'products': products,
        'comparison_rows': comparison_rows,
        'related_products': related_products,
        'category_label': products[0].get_category_display() if products else '',
    })


def get_logged_in_user(request):
    user_id = request.session.get('user_id')
    if not user_id:
        return None
    return User.objects.filter(id=user_id).first()


def favorite_products(request):
    user = get_logged_in_user(request)
    if user is None:
        messages.info(request, "Vui lòng đăng nhập để xem sản phẩm yêu thích.")
        return redirect("login")

    products = Product.objects.filter(favorited_by__user=user).order_by(
        "-favorited_by__created_at"
    )
    return render(request, "favorite_products.html", {
        "products": products,
        "user_name": user.name,
    })


@require_POST
def toggle_favorite(request, product_id):
    user = get_logged_in_user(request)
    if user is None:
        messages.info(request, "Vui lòng đăng nhập để lưu sản phẩm yêu thích.")
        return redirect("login")

    product = get_object_or_404(Product, pk=product_id)
    favorite, created = ProductFavorite.objects.get_or_create(
        user=user,
        product=product,
    )
    if created:
        messages.success(request, "Đã thêm sản phẩm vào danh sách yêu thích.")
    else:
        favorite.delete()
        messages.success(request, "Đã bỏ sản phẩm khỏi danh sách yêu thích.")

    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect("favorite_products")


def save_user_address(user, address, label="", make_default=False):
    address = address.strip()
    saved_address = user.saved_addresses.filter(address__iexact=address).first()
    if saved_address is None:
        saved_address = UserAddress.objects.create(
            user=user,
            address=address,
            label=label.strip()[:80],
            is_default=False,
        )

    should_be_default = make_default or not user.saved_addresses.filter(is_default=True).exists()
    if should_be_default:
        user.saved_addresses.exclude(pk=saved_address.pk).update(is_default=False)
        if not saved_address.is_default:
            saved_address.is_default = True
            saved_address.save(update_fields=["is_default"])
        if user.address != saved_address.address:
            user.address = saved_address.address
            user.save(update_fields=["address"])
    return saved_address


def set_default_user_address(user, saved_address):
    if saved_address.user_id != user.id:
        return False
    user.saved_addresses.exclude(pk=saved_address.pk).update(is_default=False)
    if not saved_address.is_default:
        saved_address.is_default = True
        saved_address.save(update_fields=["is_default"])
    if user.address != saved_address.address:
        user.address = saved_address.address
        user.save(update_fields=["address"])
    return True


def get_order_status_steps():
    return [
        ('processing', 'Đang xử lý'),
        ('received_order', 'Đã nhận đơn'),
        ('delivering', 'Đang giao hàng'),
        ('delivered_received_payment', 'Đã giao và nhận tiền'),
        ('completed', 'Hoàn thành'),
        ('cancelled', 'Đã hủy'),
    ]


def checkout(request, product_id):
    user = get_logged_in_user(request)
    if not user:
        messages.error(request, 'Vui lòng đăng nhập để đặt hàng.')
        return redirect('login')

    product = get_object_or_404(Product, id=product_id)
    try:
        quantity = int(request.GET.get('quantity', 1))
    except (TypeError, ValueError):
        quantity = 1
    quantity = max(1, quantity)
    saved_addresses = user.saved_addresses.all()

    if request.method == 'POST':
        customer_name = request.POST.get('name', '').strip()
        customer_email = request.POST.get('email', '').strip()
        customer_phone = request.POST.get('phone', '').strip()
        selected_address_id = request.POST.get('saved_address', '').strip()
        customer_address = request.POST.get('address', '').strip()
        if selected_address_id and selected_address_id != "__new__":
            saved_address = user.saved_addresses.filter(pk=selected_address_id).first()
            customer_address = saved_address.address if saved_address else ''
        else:
            saved_address = None
        payment_method = request.POST.get('payment_method', 'vietqr').strip()
        coupon_code = request.POST.get('coupon_code', '')
        points_to_redeem = request.POST.get('points_to_redeem', '0')

        if selected_address_id and selected_address_id != "__new__" and not saved_address:
            messages.error(request, 'Địa chỉ đã chọn không hợp lệ. Vui lòng chọn lại.')
        elif not all([customer_name, customer_email, customer_phone, customer_address]):
            messages.error(request, 'Vui lòng chọn địa chỉ đã lưu hoặc nhập địa chỉ giao hàng mới.')
        elif payment_method not in {'vietqr', 'COD'}:
            messages.error(request, 'Phương thức thanh toán không hợp lệ.')
        else:
            try:
                selected_customer_coupon_ids = _parse_checkout_coupon_ids(
                    request.POST.get("selected_customer_coupon_ids")
                )
                with transaction.atomic():
                    order = create_order_with_stock(
                        user=user,
                        customer_name=customer_name,
                        customer_email=customer_email,
                        customer_phone=customer_phone,
                        customer_address=customer_address,
                        payment_method=payment_method,
                        items=[(product.pk, quantity)],
                        coupon_code=coupon_code,
                        points_to_redeem=points_to_redeem,
                        customer_coupon_ids=selected_customer_coupon_ids,
                    )
                    if not saved_address:
                        save_user_address(user, customer_address)
            except (InsufficientStock, Product.DoesNotExist) as error:
                messages.error(request, str(error))
                return redirect(f"{reverse('checkout', args=[product.pk])}?quantity={quantity}")
            except ValueError as error:
                messages.error(request, str(error))
                return redirect('checkout', product_id=product.pk)

            return redirect('order_payment', order_id=order.pk)

    total_amount = int(product.price) * quantity
    checkout_benefits = get_checkout_benefits(user, total_amount)
    can_checkout = quantity <= product.stock_quantity and product.stock_quantity > 0
    available_checkout_vouchers = _available_checkout_vouchers(
        user,
        [(product.pk, quantity)],
    )
    return render(request, 'checkout.html', {
        'product': product,
        'quantity': quantity,
        'total_amount': total_amount,
        'can_checkout': can_checkout,
        'cart_items': [{
            'product_id': product.pk,
            'name': product.name,
            'price': product.price,
            'quantity': quantity,
            'image': product.image.url if product.image else '',
            'subtotal': total_amount,
            'stock_quantity': product.stock_quantity,
            'available': can_checkout,
        }],
        'user': user,
        'checkout_benefits': checkout_benefits,
        'available_checkout_vouchers': available_checkout_vouchers,
        'default_checkout_voucher_ids': [
            customer_coupon.pk
            for customer_coupon in available_checkout_vouchers
            if customer_coupon.is_checkout_eligible
        ],
        'checkout_items_json': json.dumps([[product.pk, quantity]]),
        'checkout_back_url': reverse('product_detail', args=[product.pk]),
        'checkout_back_label': 'Quay lại sản phẩm',
        'checkout_breadcrumb_label': 'Chi tiết sản phẩm',
        'checkout_first_step_label': 'Sản phẩm',
        'saved_addresses': saved_addresses,
        'default_address_id': next(
            (str(address.pk) for address in saved_addresses if address.is_default),
            "__new__",
        ),
        'user_name': request.session.get('user_name', None),
    })


def order_list(request):
    user = get_logged_in_user(request)
    if not user:
        messages.error(request, 'Vui lòng đăng nhập để xem lịch sử đơn hàng.')
        return redirect('login')

    expire_unpaid_online_orders()
    status_filter = request.GET.get('status', '').strip()
    all_orders = Order.objects.filter(user=user).order_by('-created_at')
    status_choices = list(Order.STATUS_CHOICES)
    status_choices_dict = dict(status_choices)

    filtered_orders = None
    if status_filter in status_choices_dict:
        filtered_orders = all_orders.filter(status=status_filter)

    payment_attempts = PaymentTransaction.objects.order_by("-created_at", "-pk")

    def prepare_orders(queryset):
        prepared_orders = list(queryset.prefetch_related(
            Prefetch(
                "payment_transactions",
                queryset=payment_attempts,
                to_attr="payment_attempts",
            )
        ))
        now = timezone.now()
        for order in prepared_orders:
            order.latest_payment = (
                order.payment_attempts[0] if order.payment_attempts else None
            )
            order.retry_deadline = (
                order.latest_payment.completed_at + PAYMENT_RETRY_TIMEOUT
                if order.latest_payment
                and order.latest_payment.status == "failed"
                and order.latest_payment.completed_at
                else None
            )
            order.can_retry_payment = bool(
                order.payment_method == "vietqr"
                and order.payment_status == "unpaid"
                and order.status == "processing"
                and order.retry_deadline
                and now < order.retry_deadline
            )
        return prepared_orders

    orders = prepare_orders(filtered_orders) if filtered_orders is not None else all_orders

    pending_orders = all_orders.filter(status='processing')
    has_live_online_orders = pending_orders.filter(
        payment_method='vietqr',
        payment_status='unpaid',
    ).exists()
    pending_orders = prepare_orders(pending_orders)
    paid_orders = all_orders.filter(payment_status='paid', status__in=['received_order', 'delivering', 'delivered_received_payment'])
    shipped_orders = all_orders.filter(status='delivering')
    paid_shipping_orders = all_orders.filter(
        Q(status__in=['delivering', 'delivered_received_payment']) |
        Q(payment_status='paid', status__in=['received_order', 'delivered_received_payment'])
    )
    paid_shipping_orders = prepare_orders(paid_shipping_orders)
    completed_orders = all_orders.filter(status='completed')[:5]
    completed_orders_count = all_orders.filter(status='completed').count()
    cancelled_orders = all_orders.filter(status='cancelled')

    return render(request, 'order_list.html', {
        'orders': orders,
        'pending_orders': pending_orders,
        'paid_orders': paid_orders,
        'shipped_orders': shipped_orders,
        'paid_shipping_orders': paid_shipping_orders,
        'completed_orders': completed_orders,
        'completed_orders_count': completed_orders_count,
        'cancelled_orders': cancelled_orders,
        'filtered_orders': filtered_orders,
        'status_choices': status_choices,
        'status_filter': status_filter,
        'status_choices_dict': status_choices_dict,
        'has_live_online_orders': has_live_online_orders,
        'user_name': request.session.get('user_name', None),
    })


def _current_cart_items(request):
    cart = get_cart(request)
    valid_entries = {}
    for product_id, item in cart.items():
        if not str(product_id).isdigit() or not isinstance(item, dict):
            continue
        try:
            quantity = int(item.get('quantity', 0))
        except (TypeError, ValueError):
            continue
        if quantity > 0:
            valid_entries[str(product_id)] = quantity

    products = Product.objects.in_bulk(int(product_id) for product_id in valid_entries)
    cart_items = []
    total_amount = 0
    refreshed_cart = {}
    all_available = True
    for product_id, quantity in valid_entries.items():
        product = products.get(int(product_id))
        if product is None:
            continue
        subtotal = product.price * quantity
        available = 0 < product.stock_quantity and quantity <= product.stock_quantity
        all_available = all_available and available
        refreshed_cart[product_id] = {
            'name': product.name,
            'price': str(product.price),
            'quantity': quantity,
            'image': product.image.url if product.image else '',
        }
        cart_items.append({
            'product_id': product.pk,
            'name': product.name,
            'price': product.price,
            'quantity': quantity,
            'image': product.image.url if product.image else '',
            'subtotal': subtotal,
            'stock_quantity': product.stock_quantity,
            'available': available,
        })
        total_amount += subtotal

    if refreshed_cart != cart:
        request.session['cart'] = refreshed_cart
        request.session.modified = True
    return cart_items, total_amount, all_available


def checkout_cart(request):
    user = get_logged_in_user(request)
    if not user:
        messages.error(request, 'Vui lòng đăng nhập để thanh toán giỏ hàng.')
        return redirect('login')

    cart_items, total_amount, all_available = _current_cart_items(request)
    if not cart_items:
        messages.error(request, 'Giỏ hàng đang trống hoặc sản phẩm không còn tồn tại.')
        return redirect('view_cart')

    saved_addresses = user.saved_addresses.all()
    if request.method == 'POST':
        customer_name = request.POST.get('name', '').strip()
        customer_email = request.POST.get('email', '').strip()
        customer_phone = request.POST.get('phone', '').strip()
        selected_address_id = request.POST.get('saved_address', '').strip()
        customer_address = request.POST.get('address', '').strip()
        if selected_address_id and selected_address_id != "__new__":
            saved_address = user.saved_addresses.filter(pk=selected_address_id).first()
            customer_address = saved_address.address if saved_address else ''
        else:
            saved_address = None
        payment_method = request.POST.get('payment_method', 'vietqr').strip()
        coupon_code = request.POST.get('coupon_code', '')
        points_to_redeem = request.POST.get('points_to_redeem', '0')

        if selected_address_id and selected_address_id != "__new__" and not saved_address:
            messages.error(request, 'Địa chỉ đã chọn không hợp lệ. Vui lòng chọn lại.')
        elif not all([customer_name, customer_email, customer_phone, customer_address]):
            messages.error(request, 'Vui lòng chọn địa chỉ đã lưu hoặc nhập địa chỉ giao hàng mới.')
        elif payment_method not in {'vietqr', 'COD'}:
            messages.error(request, 'Phương thức thanh toán không hợp lệ.')
        elif not all_available:
            messages.error(request, 'Giỏ hàng có sản phẩm vượt quá số lượng tồn kho. Vui lòng cập nhật giỏ hàng.')
            return redirect('view_cart')
        else:
            try:
                selected_customer_coupon_ids = _parse_checkout_coupon_ids(
                    request.POST.get("selected_customer_coupon_ids")
                )
                with transaction.atomic():
                    order = create_order_with_stock(
                        user=user,
                        customer_name=customer_name,
                        customer_email=customer_email,
                        customer_phone=customer_phone,
                        customer_address=customer_address,
                        payment_method=payment_method,
                        items=[
                            (item['product_id'], item['quantity'])
                            for item in cart_items
                        ],
                        coupon_code=coupon_code,
                        points_to_redeem=points_to_redeem,
                        customer_coupon_ids=selected_customer_coupon_ids,
                    )
                    if not saved_address:
                        save_user_address(user, customer_address)
            except (InsufficientStock, Product.DoesNotExist) as error:
                messages.error(request, str(error))
                return redirect('view_cart')
            except ValueError as error:
                messages.error(request, str(error))
                return redirect('checkout_cart')

            request.session['cart'] = {}
            request.session.modified = True
            return redirect('order_payment', order_id=order.pk)

    available_checkout_vouchers = _available_checkout_vouchers(
        user,
        [
            (item['product_id'], item['quantity'])
            for item in cart_items
        ],
    )
    return render(request, 'checkout_cart.html', {
        'cart_items': cart_items,
        'total_amount': total_amount,
        'can_checkout': all_available,
        'user': user,
        'checkout_benefits': get_checkout_benefits(user, total_amount),
        'available_checkout_vouchers': available_checkout_vouchers,
        'default_checkout_voucher_ids': [
            customer_coupon.pk
            for customer_coupon in available_checkout_vouchers
            if customer_coupon.is_checkout_eligible
        ],
        'checkout_items_json': json.dumps([
            [item['product_id'], item['quantity']]
            for item in cart_items
        ]),
        'checkout_back_url': reverse('view_cart'),
        'checkout_back_label': 'Quay lại giỏ hàng',
        'checkout_breadcrumb_label': 'Giỏ hàng',
        'checkout_first_step_label': 'Giỏ hàng',
        'saved_addresses': saved_addresses,
        'default_address_id': next(
            (str(address.pk) for address in saved_addresses if address.is_default),
            "__new__",
        ),
        'user_name': request.session.get('user_name', None),
    })


@csrf_exempt
def sepay_webhook(request):
    if request.method != "POST":
        return JsonResponse(
            {"success": False, "message": "Method not allowed."},
            status=405,
        )

    api_key = getattr(settings, "SEPAY_WEBHOOK_API_KEY", "")
    if not api_key:
        return JsonResponse(
            {"success": False, "message": "Webhook authentication is not configured."},
            status=503,
        )

    expected_authorization = f"Apikey {api_key}"
    authorization = request.headers.get("Authorization", "")
    if not hmac.compare_digest(
        authorization.encode("utf-8"),
        expected_authorization.encode("utf-8"),
    ):
        return JsonResponse(
            {"success": False, "message": "Unauthorized."},
            status=401,
        )

    if request.content_type != "application/json":
        return JsonResponse(
            {"success": False, "message": "Expected a JSON request body."},
            status=415,
        )

    try:
        payload = json.loads(request.body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse(
            {"success": False, "message": "Invalid JSON request body."},
            status=400,
        )

    result = process_sepay_webhook(payload)
    if result == "invalid":
        return JsonResponse(
            {"success": False, "message": "Invalid transaction data."},
            status=400,
        )
    return JsonResponse({"success": True, "result": result})


def order_payment(request, order_id):
    user = get_logged_in_user(request)
    order = get_object_or_404(Order, id=order_id)

    if not user or order.user_id != user.id:
        return HttpResponseForbidden('Bạn không có quyền truy cập đơn hàng này.')

    order = expire_order_if_due(order.id)
    latest_payment = order.payment_transactions.order_by('-created_at').first()
    context = {
        'order': order,
        'latest_payment': latest_payment,
        'payment_status_url': reverse('payment_status', args=[order.id]),
        'retry_payment_url': reverse('retry_vietqr_payment', args=[order.id]),
        'retry_deadline': (
            latest_payment.completed_at + PAYMENT_RETRY_TIMEOUT
            if latest_payment
            and latest_payment.status == 'failed'
            and latest_payment.completed_at
            else None
        ),
        'user_name': request.session.get('user_name', None),
    }
    if order.payment_method == 'vietqr':
        context.update({
            'vietqr_image_url': get_vietqr_image_url(order),
            'vietqr_bank_code': BANK_CODE,
            'vietqr_account_number': ACCOUNT_NUMBER,
            'vietqr_account_name': ACCOUNT_NAME,
            'vietqr_transfer_description': get_transfer_description(order.id),
        })
    return render(request, 'order_payment.html', context)


def order_status(request, order_id):
    user = get_logged_in_user(request)
    order = get_object_or_404(Order, id=order_id)

    if not user or order.user_id != user.id:
        return HttpResponseForbidden('Bạn không có quyền truy cập đơn hàng này.')

    order = expire_order_if_due(order.id)
    steps = get_order_status_steps()
    status_keys = [key for key, _ in steps]
    status_index = status_keys.index(order.status) if order.status in status_keys else 0
    return render(request, 'order_status.html', {
        'order': order,
        'steps': steps,
        'status_index': status_index,
        'can_confirm_received': order.status == 'delivered_received_payment' and not order.customer_confirmed,
        'has_live_payment': order.payment_method == 'vietqr' and order.payment_status == 'unpaid' and order.status == 'processing',
        'payment_status_url': reverse('payment_status', args=[order.id]),
        'user_name': request.session.get('user_name', None),
    })


def confirm_order_received(request, order_id):
    user = get_logged_in_user(request)
    order = get_object_or_404(Order, id=order_id)

    if not user or order.user_id != user.id:
        return HttpResponseForbidden('Bạn không có quyền truy cập đơn hàng này.')

    if request.method != 'POST':
        return HttpResponseForbidden('Yêu cầu không hợp lệ.')

    if order.status != 'delivered_received_payment':
        messages.error(request, 'Đơn hàng chưa ở trạng thái có thể xác nhận nhận hàng.')
    else:
        order.customer_confirmed = True
        order.status = 'completed'
        order.save(update_fields=['customer_confirmed', 'status', 'updated_at'])
        messages.success(request, 'Bạn đã xác nhận nhận hàng. Đơn hàng đã hoàn thành.')

    return redirect('order_status', order_id=order.id)


def payment_status(request, order_id):
    if request.method != 'GET':
        return JsonResponse({'success': False, 'message': 'Phương thức không hợp lệ.'}, status=405)

    user = get_logged_in_user(request)
    order = get_object_or_404(Order, pk=order_id)
    if not user or order.user_id != user.id:
        return JsonResponse({'success': False, 'message': 'Không có quyền truy cập.'}, status=403)

    order = expire_order_if_due(order.id)
    latest_payment = order.payment_transactions.order_by('-created_at').first()
    return JsonResponse({
        'success': True,
        'payment_status': order.payment_status,
        'order_status': order.status,
        'cancel_reason': order.cancel_reason,
        'paid_at': timezone.localtime(order.paid_at).strftime('%d/%m/%Y %H:%M:%S') if order.paid_at else '',
        'payment_attempt_status': latest_payment.status if latest_payment else '',
        'payment_failure_reason': latest_payment.failure_reason if latest_payment else '',
        'payment_reported_at': (
            timezone.localtime(latest_payment.reported_at).strftime('%d/%m/%Y %H:%M:%S')
            if latest_payment and latest_payment.reported_at
            else ''
        ),
    })


def report_vietqr_transfer(request, order_id):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Phương thức không hợp lệ.'}, status=405)

    user = get_logged_in_user(request)
    order = get_object_or_404(Order, pk=order_id)
    if not user or order.user_id != user.id:
        return HttpResponseForbidden('Bạn không có quyền cập nhật đơn hàng này.')
    if order.payment_method != 'vietqr':
        messages.error(request, 'Đơn hàng này không sử dụng thanh toán VietQR.')
        return redirect('order_payment', order_id=order.id)

    expire_order_if_due(order.id)
    now = timezone.now()

    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.id)
        if order.payment_status == 'paid':
            messages.success(request, 'Đơn hàng đã được xác nhận thanh toán.')
            return redirect('order_payment', order_id=order.id)
        if order.status != 'processing':
            messages.error(request, 'Đơn hàng này không còn ở trạng thái chờ thanh toán.')
            return redirect('order_payment', order_id=order.id)

        latest_payment = order.payment_transactions.order_by('-created_at', '-pk').first()
        if latest_payment and latest_payment.status == 'reported':
            messages.info(request, 'Cửa hàng đang đối soát giao dịch chuyển khoản của bạn.')
            return redirect('order_payment', order_id=order.id)

        if latest_payment and latest_payment.status not in {'pending'}:
            messages.error(request, 'Vui lòng bấm thanh toán lại trước khi gửi xác nhận mới.')
            return redirect('order_payment', order_id=order.id)

        if latest_payment:
            latest_payment.status = 'reported'
            latest_payment.reported_at = now
            latest_payment.result_code = 'CUSTOMER_REPORTED'
            latest_payment.failure_reason = 'Khách hàng báo đã chuyển khoản; chờ cửa hàng đối soát.'
            latest_payment.save(update_fields=[
                'status',
                'reported_at',
                'result_code',
                'failure_reason',
            ])
        else:
            PaymentTransaction.objects.create(
                order=order,
                request_id=f"VQ-{uuid.uuid4().hex}",
                order_reference=f"VQ{order.id}-{uuid.uuid4().hex[:12].upper()}",
                amount=order.total_amount,
                status='reported',
                reported_at=now,
                result_code='CUSTOMER_REPORTED',
                failure_reason='Khách hàng báo đã chuyển khoản; chờ cửa hàng đối soát.',
            )

    messages.success(request, 'Đã ghi nhận thông báo chuyển khoản. Thanh toán chỉ được xác nhận sau khi hệ thống nhận webhook hoặc cửa hàng đối soát.')
    return redirect('order_payment', order_id=order.id)


def retry_vietqr_payment(request, order_id):
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Phương thức không hợp lệ.'}, status=405)

    user = get_logged_in_user(request)
    order = get_object_or_404(Order, pk=order_id)
    if not user or order.user_id != user.id:
        return HttpResponseForbidden('Bạn không có quyền cập nhật đơn hàng này.')
    if order.payment_method != 'vietqr':
        messages.error(request, 'Đơn hàng này không sử dụng thanh toán VietQR.')
        return redirect('order_payment', order_id=order.id)

    expire_order_if_due(order.id)
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.id)
        if order.status != 'processing' or order.payment_status != 'unpaid':
            messages.error(request, 'Đơn hàng này không còn ở trạng thái có thể thanh toán.')
            return redirect('order_payment', order_id=order.id)

        latest_payment = order.payment_transactions.order_by('-created_at', '-pk').first()
        retry_deadline = (
            latest_payment.completed_at + PAYMENT_RETRY_TIMEOUT
            if latest_payment
            and latest_payment.status == 'failed'
            and latest_payment.completed_at
            else None
        )
        if not retry_deadline or timezone.now() >= retry_deadline:
            messages.error(request, 'Đã hết thời gian thanh toán lại cho đơn hàng này.')
            return redirect('order_payment', order_id=order.id)

        PaymentTransaction.objects.create(
            order=order,
            request_id=f"VQ-{uuid.uuid4().hex}",
            order_reference=f"VQ{order.id}-{uuid.uuid4().hex[:12].upper()}",
            amount=order.total_amount,
            status='pending',
            result_code='RETRY_REQUESTED',
        )

    messages.success(request, 'Bạn có 15 phút để hoàn tất và báo giao dịch thanh toán lại.')
    return redirect('order_payment', order_id=order.id)


# SHOPPING CART FUNCTIONS
def get_cart(request):
    """Get cart from session, create if not exists"""
    if not isinstance(request.session.get('cart'), dict):
        request.session['cart'] = {}
    return request.session['cart']


def add_to_cart(request):
    """Add product to cart via AJAX"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Phương thức không hợp lệ.'}, status=405)

    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({'success': False, 'message': 'Dữ liệu không hợp lệ.'}, status=400)
    if not isinstance(data, dict):
        return JsonResponse({'success': False, 'message': 'Dữ liệu không hợp lệ.'}, status=400)

    try:
        product_id = int(data.get('product_id'))
        quantity = int(data.get('quantity', 1))
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'message': 'Sản phẩm hoặc số lượng không hợp lệ.'}, status=400)
    if quantity < 1:
        return JsonResponse({'success': False, 'message': 'Số lượng phải lớn hơn 0.'}, status=400)

    if not get_logged_in_user(request):
        return JsonResponse({
            'success': False,
            'message': 'Vui lòng đăng nhập để thêm sản phẩm vào giỏ hàng!',
            'redirect_url': reverse('login'),
        }, status=401)

    product = Product.objects.filter(pk=product_id).first()
    if product is None:
        return JsonResponse({'success': False, 'message': 'Sản phẩm không tồn tại.'}, status=404)
    if product.stock_quantity == 0:
        return JsonResponse({'success': False, 'message': 'Sản phẩm hiện đã hết hàng.'}, status=409)

    cart = get_cart(request)
    cart_key = str(product.pk)
    existing_item = cart.get(cart_key, {})
    current_quantity = existing_item.get('quantity', 0) if isinstance(existing_item, dict) else 0
    try:
        current_quantity = int(current_quantity)
    except (TypeError, ValueError):
        current_quantity = 0
    requested_total = current_quantity + quantity
    if requested_total > product.stock_quantity:
        return JsonResponse({
            'success': False,
            'message': f"Chỉ còn {product.stock_quantity} sản phẩm trong kho.",
            'available_stock': product.stock_quantity,
        }, status=409)

    cart[cart_key] = {
        'quantity': requested_total,
        'name': product.name,
        'price': str(product.price),
        'image': product.image.url if product.image else '',
    }
    request.session['cart'] = cart
    request.session.modified = True
    cart_count = 0
    for item in cart.values():
        if not isinstance(item, dict):
            continue
        try:
            cart_count += max(0, int(item.get("quantity", 0)))
        except (TypeError, ValueError):
            continue
    return JsonResponse({
        'success': True,
        'message': f'Đã thêm {product.name} vào giỏ hàng!',
        'cart_count': cart_count,
    })


def view_cart(request):
    """View shopping cart"""
    user_name = request.session.get('user_name', None)
    cart_items, total_price, can_checkout = _current_cart_items(request)
    
    return render(request, 'cart.html', {
        'cart_items': cart_items,
        'total_price': total_price,
        'can_checkout': can_checkout and bool(cart_items),
        'user_name': user_name
    })


def remove_from_cart(request, product_id):
    """Remove product from cart"""
    cart = get_cart(request)
    
    if str(product_id) in cart:
        del cart[str(product_id)]
        request.session['cart'] = cart
        request.session.modified = True
    
    return redirect('view_cart')


def update_cart(request):
    """Update product quantity in cart via AJAX"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Phương thức không hợp lệ.'}, status=405)
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
        product_id = int(data.get('product_id'))
        quantity = int(data.get('quantity'))
    except (TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return JsonResponse({'success': False, 'message': 'Sản phẩm hoặc số lượng không hợp lệ.'}, status=400)

    cart = get_cart(request)
    product_key = str(product_id)
    if product_key not in cart:
        return JsonResponse({'success': False, 'message': 'Sản phẩm không có trong giỏ hàng.'}, status=404)
    if quantity <= 0:
        del cart[product_key]
    else:
        product = Product.objects.filter(pk=product_id).first()
        if product is None:
            del cart[product_key]
        else:
            current_item = cart.get(product_key, {})
            try:
                current_quantity = int(current_item.get('quantity', 0))
            except (AttributeError, TypeError, ValueError):
                current_quantity = 0
            if quantity > product.stock_quantity and quantity >= current_quantity:
                return JsonResponse({
                    'success': False,
                    'message': f"Chỉ còn {product.stock_quantity} sản phẩm trong kho.",
                    'available_stock': product.stock_quantity,
                }, status=409)
            cart[product_key] = {
                'quantity': quantity,
                'name': product.name,
                'price': str(product.price),
                'image': product.image.url if product.image else '',
            }

    request.session['cart'] = cart
    request.session.modified = True
    cart_items, total_price, _ = _current_cart_items(request)
    return JsonResponse({
        'success': True,
        'total_price': str(total_price),
        'cart_count': sum(item['quantity'] for item in cart_items),
    })


def clear_cart(request):
    """Clear entire cart"""
    request.session['cart'] = {}
    request.session.modified = True
    return redirect('view_cart')
