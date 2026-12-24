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

    const positionChatPanel = () => {
        if (chat.hidden) return;

        const widgetBounds = widget.getBoundingClientRect();
        const panelBounds = chat.getBoundingClientRect();
        const spaceAbove = widgetBounds.top;
        const spaceBelow = window.innerHeight - widgetBounds.bottom;
        const placeBelow = spaceAbove < panelBounds.height + 12 && spaceBelow > spaceAbove;
        const alignLeft = widgetBounds.left + widgetBounds.width / 2 < window.innerWidth / 2;
        const availableSpace = Math.max(120, (placeBelow ? spaceBelow : spaceAbove) - 12);

        chat.classList.toggle('product-ai-chat--below', placeBelow);
        chat.classList.toggle('product-ai-chat--align-left', alignLeft);
        chat.style.maxHeight = `${Math.min(620, availableSpace)}px`;
    };

    const setChatOpen = (open) => {
        chat.hidden = !open;
        toggle.setAttribute('aria-expanded', String(open));
        if (open) {
            positionChatPanel();
            input.focus();
        } else {
            chat.classList.remove('product-ai-chat--below', 'product-ai-chat--align-left');
            chat.style.maxHeight = '';
            toggle.focus();
        }
    };

    let dragState = null;
    let suppressToggleClickUntil = 0;

    const setWidgetPosition = (left, top) => {
        const maxLeft = Math.max(0, window.innerWidth - widget.offsetWidth);
        const maxTop = Math.max(0, window.innerHeight - widget.offsetHeight);
        widget.style.left = `${Math.min(Math.max(0, left), maxLeft)}px`;
        widget.style.top = `${Math.min(Math.max(0, top), maxTop)}px`;
        widget.style.right = 'auto';
        widget.style.bottom = 'auto';
    };

    toggle.addEventListener('mousedown', (event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        toggle.focus({ preventScroll: true });

        const bounds = widget.getBoundingClientRect();
        dragState = {
            startX: event.clientX,
            startY: event.clientY,
            startLeft: bounds.left,
            startTop: bounds.top,
            moved: false,
        };
    });
    document.addEventListener('dragstart', (event) => {
        if (widget.contains(event.target)) event.preventDefault();
    }, true);

    document.addEventListener('mousemove', (event) => {
        if (!dragState) return;

        const deltaX = event.clientX - dragState.startX;
        const deltaY = event.clientY - dragState.startY;
        if (!dragState.moved && Math.hypot(deltaX, deltaY) < 5) return;

        dragState.moved = true;
        widget.classList.add('is-dragging');
        setWidgetPosition(dragState.startLeft + deltaX, dragState.startTop + deltaY);
        positionChatPanel();
    }, true);

    const finishDrag = (event) => {
        if (!dragState) return;
        if (dragState.moved && event.type === 'mouseup') {
            suppressToggleClickUntil = performance.now() + 500;
        }
        dragState = null;
        widget.classList.remove('is-dragging');
    };

    document.addEventListener('mouseup', finishDrag, true);
    window.addEventListener('blur', () => {
        dragState = null;
        widget.classList.remove('is-dragging');
    });
    toggle.addEventListener('click', (event) => {
        if (event.detail > 0 && performance.now() < suppressToggleClickUntil) {
            event.preventDefault();
            return;
        }
        setChatOpen(chat.hidden);
    });

    window.addEventListener('resize', () => {
        if (widget.style.left && widget.style.top) {
            const bounds = widget.getBoundingClientRect();
            setWidgetPosition(bounds.left, bounds.top);
        }
        positionChatPanel();
    });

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

    let conversationDate = null;
    const historyLoadPromise = fetch(chat.dataset.historyUrl, {
        credentials: 'same-origin',
    })
        .then(async (response) => {
            const data = await response.json();
            if (!response.ok || !Array.isArray(data.turns) || typeof data.date !== 'string') {
                throw new Error(data.error || 'Không thể tải lịch sử trao đổi hôm nay.');
            }

            conversationDate = data.date;
            if (data.turns.length) {
                messages.replaceChildren();
                data.turns.forEach((turn) => {
                    appendMessage(turn.question, 'user');
                    appendMessage(turn.answer, 'assistant');
                });
            }
        })
        .catch((error) => {
            console.error('Unable to load persisted admin AI chat history.', error);
            status.textContent = error.message || 'Không thể tải lịch sử trao đổi hôm nay.';
        });

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const text = input.value.trim();
        if (!text || sendButton.disabled) return;

        sendButton.disabled = true;
        input.disabled = true;
        await historyLoadPromise;
        status.textContent = '';
        appendMessage(text, 'user');
        const pending = appendMessage('AI đang soạn câu trả lời…', 'assistant', ' product-ai-chat-message--pending');
        const controller = new AbortController();
        const startedAt = performance.now();
        const pendingTimer = window.setInterval(() => {
            const seconds = Math.floor((performance.now() - startedAt) / 1000);
            pending.textContent = `AI đang soạn câu trả lời… (${seconds} giây)`;
        }, 1000);
        const requestTimeout = window.setTimeout(() => controller.abort(), 35000);

        try {
            const response = await fetch(chat.dataset.chatUrl, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': csrfToken,
                },
                signal: controller.signal,
                body: JSON.stringify({ message: text }),
            });
            const data = await response.json();
            pending.remove();

            if (!response.ok) {
                throw new Error(data.error || 'AI chưa thể trả lời lúc này. Vui lòng thử lại.');
            }

            if (data.date && data.date !== conversationDate) {
                messages.replaceChildren();
                appendMessage(text, 'user');
                conversationDate = data.date;
            }
            appendMessage(data.reply, 'assistant');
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
