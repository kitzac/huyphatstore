from .services.chatbot_ai import get_ai_status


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
