document.addEventListener('DOMContentLoaded', () => {
    const chat = document.querySelector('.product-ai-chat');
    if (!chat) return;

    const form = chat.querySelector('.product-ai-chat-form');
    const input = chat.querySelector('#product-ai-chat-input');
    const sendButton = form.querySelector('button[type="submit"]');
    const messages = chat.querySelector('.product-ai-chat-messages');
    const status = chat.querySelector('.product-ai-chat-status');
    const csrfToken = form.querySelector('[name="csrfmiddlewaretoken"]').value;
    const history = [];

    const appendMessage = (text, role, extraClass = '') => {
        const message = document.createElement('p');
        message.className = `product-ai-chat-message product-ai-chat-message--${role}${extraClass}`;
        message.textContent = text;
        messages.appendChild(message);
        messages.scrollTop = messages.scrollHeight;
        return message;
    };

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const text = input.value.trim();
        if (!text || sendButton.disabled) return;

        status.textContent = '';
        appendMessage(text, 'user');
        const pending = appendMessage('AI đang soạn câu trả lời…', 'assistant', ' product-ai-chat-message--pending');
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
                body: JSON.stringify({ message: text, history: history.slice(-8) }),
            });
            const data = await response.json();
            pending.remove();

            if (!response.ok) {
                throw new Error(data.error || 'AI chưa thể trả lời lúc này. Vui lòng thử lại.');
            }

            appendMessage(data.reply, 'assistant');
            history.push(
                { role: 'user', text },
                { role: 'assistant', text: data.reply },
            );
            history.splice(0, Math.max(0, history.length - 8));
            input.value = '';
        } catch (error) {
            pending.remove();
            status.textContent = error.message || 'Không thể kết nối với AI. Vui lòng thử lại.';
        } finally {
            sendButton.disabled = false;
            input.disabled = false;
            input.focus();
        }
    });
});
