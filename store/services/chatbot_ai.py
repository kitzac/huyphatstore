import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / '.env')
load_dotenv()

try:
    from google import genai
except ImportError:  # pragma: no cover
    genai = None


def _safe_json_loads(raw_text):
    text = (raw_text or '').strip()
    if not text:
        return {'reply': 'Tôi chưa có thông tin đủ để trả lời. Bạn có thể hỏi về sản phẩm, giá, hoặc nhu cầu mua hàng.', 'product_cards': []}

    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*', '', text, flags=re.IGNORECASE)
        text = re.sub(r'\s*```$', '', text, flags=re.IGNORECASE)

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass

    return {
        'reply': text,
        'product_cards': [],
    }


def get_ai_status():
    api_key = os.getenv('GEMINI_API_KEY', '').strip()
    if not api_key:
        return 'missing_key'
    if genai is None:
        return 'missing_library'
    return 'active'


def is_gemini_available():
    return get_ai_status() == 'active'


def generate_chatbot_reply(user_message, products, session_context=None, conversation_history=None):
    """Generate chatbot response using Gemini, with product context passed in."""
    ai_status = get_ai_status()
    if ai_status in {'missing_key', 'missing_library'}:
        return None
    api_key = os.getenv('GEMINI_API_KEY', '').strip()
    if not products:
        return {
            'reply': 'Tôi chưa tìm thấy sản phẩm phù hợp với yêu cầu. Bạn có thể hỏi theo danh mục như điện thoại, laptop, tablet hoặc ngân sách.',
            'product_cards': [],
        }

    product_context = []
    product_by_id = {}
    for product in products[:8]:
        reviews = list(product.reviews.order_by('-created_at').values_list('rating', 'comment')[:3])
        product_by_id[product.id] = product
        product_context.append({
            'id': product.id,
            'name': product.name,
            'brand': product.brand,
            'category': product.category,
            'price': int(product.price),
            'original_price': int(product.original_price) if product.original_price else None,
            'discount_percent': product.discount_percent,
            'description': (product.description[:200] if product.description else ''),
            'image': product.image.url if product.image else '',
            'created_at': product.created_at.isoformat(),
            'average_rating': product.average_rating,
            'review_count': product.review_count,
            'recent_reviews': [{'rating': rating, 'comment': comment[:160]} for rating, comment in reviews],
        })

    history = conversation_history or []
    history_text = '\n'.join(
        f"{turn.get('role', 'user')}: {turn.get('text', '')}"
        for turn in history[-8:]
    )
    prompt = f"""
    Bạn là nhân viên tư vấn bán hàng của HUY PHAT STORE.
    Hãy trả lời khách hàng bằng tiếng Việt, thân thiện, ngắn gọn nhưng rõ ràng.
    Chỉ dùng dữ liệu sản phẩm được cung cấp bên dưới.
    Đừng bịa thông tin về giá, thương hiệu hoặc mô tả sản phẩm.
    Hiểu toàn bộ câu hỏi hiện tại cùng lịch sử hội thoại; câu ngắn như "Samsung" hoặc "dưới 10 triệu" có thể bổ sung cho yêu cầu trước.
    Tôn trọng hãng, danh mục và ngân sách. Không bao giờ gọi sản phẩm hãng khác là sản phẩm của hãng được hỏi.
    Nếu không có sản phẩm thỏa tất cả điều kiện, nói rõ điều kiện nào không khớp rồi đưa phương án nới điều kiện theo thứ tự: cùng ngân sách khác hãng; cùng hãng nhưng vượt ngân sách; sau đó các mẫu cùng nhu cầu.
    Ưu tiên điểm đánh giá trung bình, số lượt đánh giá, rồi sản phẩm mới hơn. Không bịa review hoặc thông số.
    Nêu tối đa 3 sản phẩm, dùng đúng dữ liệu bên dưới.

    Ngữ cảnh yêu cầu đã nhận diện:
    {json.dumps(session_context or {}, ensure_ascii=False)}

    Lịch sử hội thoại gần đây:
    {history_text or '(chưa có)'}

    Dữ liệu sản phẩm:
    {json.dumps(product_context, ensure_ascii=False, indent=2)}

    Câu hỏi của khách hàng:
    {user_message}

    Trả về đúng định dạng JSON như sau:
        {{
      "reply": "Nội dung trả lời",
      "product_cards": [
                {{
          "id": 1,
          "name": "Tên sản phẩm",
          "price": 1230000,
          "url": "https://example.com/products/1/",
          "image": "https://example.com/media/..."
                }}
      ]
        }}
    """

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model='gemini-3.7-flash',
            contents=prompt,
        )
        text = getattr(response, 'text', '')
        result = _safe_json_loads(text)

        reply = result.get('reply') or 'Tôi có thể gợi ý một số sản phẩm phù hợp cho bạn.'
        returned_products = result.get('product_cards') or []
        selected_ids = []
        for item in returned_products:
            product_id = item.get('id') if isinstance(item, dict) else None
            if product_id in product_by_id and product_id not in selected_ids:
                selected_ids.append(product_id)
        selected_products = [product_by_id[product_id] for product_id in selected_ids[:3]]
        if not selected_products:
            selected_products = products[:3]
        product_cards = [{
            'id': product.id,
            'name': product.name,
            'price': int(product.price),
            'url': f'/products/{product.id}/',
            'image': product.image.url if product.image else '',
        } for product in selected_products]

        return {
            'reply': reply,
            'product_cards': product_cards,
        }
    except Exception:
        return None
