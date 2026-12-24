document.addEventListener('DOMContentLoaded', () => {
    const chat = document.querySelector('.product-ai-chat');
    if (!chat) return;

    const widget = chat.closest('.product-ai-chat-widget');
    const toggle = widget && widget.querySelector('.product-ai-chat-toggle');
    const closeButton = chat.querySelector('.product-ai-chat-close');
    const form = chat.querySelector('.product-ai-chat-form');
    const input = chat.querySelector('#product-ai-chat-input');
    if (!widget || !toggle || !closeButton || !form || !input) return;

    const sendButton = form.querySelector('button[type="submit"]');
    const messages = chat.querySelector('.product-ai-chat-messages');
    const status = chat.querySelector('.product-ai-chat-status');
    const csrfToken = form.querySelector('[name="csrfmiddlewaretoken"]').value;
    const historyLimit = 8;
    const historyKey = chat.dataset.historyKey;

    const loadHistory = () => {
        try {
            const storedHistory = JSON.parse(sessionStorage.getItem(historyKey) || '[]');
            if (!Array.isArray(storedHistory)) return [];
            return storedHistory
                .filter((turn) => turn
                    && (turn.role === 'user' || turn.role === 'assistant')
                    && typeof turn.text === 'string')
                .slice(-historyLimit);
        } catch (error) {
            console.warn('Unable to restore admin AI chat history.', error);
            return [];
        }
    };

    const saveHistory = () => {
        try {
            sessionStorage.setItem(historyKey, JSON.stringify(history));
        } catch (error) {
            console.warn('Unable to save admin AI chat history.', error);
            status.textContent = 'Không thể lưu lịch sử chat trên trình duyệt này.';
        }
    };

    const history = loadHistory();

    const setChatOpen = (open) => {
        chat.hidden = !open;
        toggle.setAttribute('aria-expanded', String(open));
        if (open) input.focus();
        else toggle.focus();
    };

    toggle.addEventListener('click', () => setChatOpen(chat.hidden));
    closeButton.addEventListener('click', () => setChatOpen(false));
    widget.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && !chat.hidden) setChatOpen(false);
    });

    const appendMessage = (text, role, extraClass = '') => {
        const message = document.createElement('p');
        message.className = `product-ai-chat-message product-ai-chat-message--${role}${extraClass}`;
        message.textContent = text;
        messages.appendChild(message);
        messages.scrollTop = messages.scrollHeight;
        return message;
    };

    if (history.length) {
        messages.replaceChildren();
        history.forEach((turn) => appendMessage(turn.text, turn.role));
    }

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const text = input.value.trim();
        if (!text || sendButton.disabled) return;

        status.textContent = '';
        const requestHistory = history.slice(-historyLimit);
        appendMessage(text, 'user');
        history.push({ role: 'user', text });
        history.splice(0, Math.max(0, history.length - historyLimit));
        saveHistory();
        const pending = appendMessage('AI đang soạn câu trả lời…', 'assistant', ' product-ai-chat-message--pending');
        const controller = new AbortController();
        const startedAt = performance.now();
        const pendingTimer = window.setInterval(() => {
            const seconds = Math.floor((performance.now() - startedAt) / 1000);
            pending.textContent = `AI đang soạn câu trả lời… (${seconds} giây)`;
        }, 1000);
        const requestTimeout = window.setTimeout(() => controller.abort(), 35000);
        sendButton.disabled = true;
        input.disabled = true;

        try {
            const response = await fetch(chat.dataset.chatUrl, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': csrfToken,
                },
                signal: controller.signal,
                body: JSON.stringify({ message: text, history: requestHistory }),
            });
            const data = await response.json();
            pending.remove();

            if (!response.ok) {
                throw new Error(data.error || 'AI chưa thể trả lời lúc này. Vui lòng thử lại.');
            }

            appendMessage(data.reply, 'assistant');
            history.push({ role: 'assistant', text: data.reply });
            history.splice(0, Math.max(0, history.length - historyLimit));
            saveHistory();
            input.value = '';
        } catch (error) {
            pending.classList.remove('product-ai-chat-message--pending');
            pending.textContent = error.name === 'AbortError'
                ? 'AI phản hồi quá lâu. Hãy thử lại hoặc đặt câu hỏi ngắn gọn hơn.'
                : error.message || 'Không thể kết nối với AI. Vui lòng thử lại.';
            status.textContent = pending.textContent;
        } finally {
            window.clearInterval(pendingTimer);
            window.clearTimeout(requestTimeout);
            sendButton.disabled = false;
            input.disabled = false;
            input.focus();
        }
    });
});
