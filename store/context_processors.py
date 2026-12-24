from .services.chatbot_ai import get_ai_status


from .models import ProductFavorite, User


def user_favorites(request):
    user_id = request.session.get("user_id")
    if not user_id:
        return {"favorite_product_ids": set(), "favorite_count": 0}

    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return {"favorite_product_ids": set(), "favorite_count": 0}

    favorites = ProductFavorite.objects.filter(user=user)
    return {
        "favorite_product_ids": set(favorites.values_list("product_id", flat=True)),
        "favorite_count": favorites.count(),
    }


def ai_status(request):
    status = get_ai_status()
    if status == 'active':
        label = 'AI đang hoạt động'
        badge_class = 'ai-badge ai-badge--active'
    elif status == 'missing_key':
        label = 'AI chưa được kích hoạt - thiếu GEMINI_API_KEY'
        badge_class = 'ai-badge ai-badge--warning'
    elif status == 'missing_library':
        label = 'AI chưa được kích hoạt - thiếu google-genai'
        badge_class = 'ai-badge ai-badge--warning'
    else:
        label = 'AI chưa được kích hoạt'
        badge_class = 'ai-badge ai-badge--warning'

    return {
        'ai_status': status,
        'ai_status_label': label,
        'ai_status_badge_class': badge_class,
    }
