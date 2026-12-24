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


def generate_chatbot_reply(user_message, products, session_context=None):
    """Generate chatbot response using Gemini, with product context passed in."""
    ai_status = get_ai_status()
    if ai_status in {'missing_key', 'missing_library'}:
        return None
    if not products:
        return {
            'reply': 'Tôi chưa tìm thấy sản phẩm phù hợp với yêu cầu. Bạn có thể hỏi theo danh mục như điện thoại, laptop, tablet hoặc ngân sách.',
            'product_cards': [],
        }

    product_context = []
    for product in products[:5]:
        product_context.append({
            'id': product.id,
            'name': product.name,
            'brand': product.brand,
            'category': product.category,
            'price': int(product.price),
            'description': (product.description[:200] if product.description else ''),
            'image': product.image.url if product.image else '',
        })

    prompt = f"""
    Bạn là nhân viên tư vấn bán hàng của HUY PHAT STORE.
    Hãy trả lời khách hàng bằng tiếng Việt, thân thiện, ngắn gọn nhưng rõ ràng.
    Chỉ dùng dữ liệu sản phẩm được cung cấp bên dưới.
    Đừng bịa thông tin về giá, thương hiệu hoặc mô tả sản phẩm.
    Nếu người dùng hỏi về sản phẩm phù hợp, hãy gợi ý tối đa 3 sản phẩm tốt nhất.
    Nếu không chắc, hãy hỏi lại hoặc gợi ý theo danh mục và ngân sách.

    Dữ liệu sản phẩm:
    {json.dumps(product_context, ensure_ascii=False, indent=2)}

    Câu hỏi của khách hàng:
    {user_message}

    Trả về đúng định dạng JSON như sau:
    {
      "reply": "Nội dung trả lời",
      "product_cards": [
        {
          "id": 1,
          "name": "Tên sản phẩm",
          "price": 1230000,
          "url": "https://example.com/products/1/",
          "image": "https://example.com/media/..."
        }
      ]
    }
    """

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model='gemini-2.0-flash',
            contents=prompt,
        )
        text = getattr(response, 'text', '')
        result = _safe_json_loads(text)

        reply = result.get('reply') or 'Tôi có thể gợi ý một số sản phẩm phù hợp cho bạn.'
        product_cards = result.get('product_cards') or []

        if not product_cards:
            for product in products[:3]:
                product_cards.append({
                    'id': product.id,
                    'name': product.name,
                    'price': int(product.price),
                    'url': f'/products/{product.id}/',
                    'image': product.image.url if product.image else '',
                })

        return {
            'reply': reply,
            'product_cards': product_cards,
        }
    except Exception:
        return {
            'reply': 'Tôi đang gặp sự cố khi truy cập AI. Vui lòng thử lại sau hoặc tiếp tục chọn sản phẩm theo danh mục của cửa hàng.',
            'product_cards': [
                {
                    'id': product.id,
                    'name': product.name,
                    'price': int(product.price),
                    'url': f'/products/{product.id}/',
                    'image': product.image.url if product.image else '',
                }
                for product in products[:3]
            ],
        }
