document.addEventListener('DOMContentLoaded', () => {
    const chat = document.querySelector('.customer-ai-chat');
    if (!chat) return;

    const widget = chat.closest('.customer-ai-chat-widget');
    const toggle = widget.querySelector('.customer-ai-chat-toggle');
    const closeButton = chat.querySelector('.customer-ai-chat-close');
    const form = chat.querySelector('.customer-ai-chat-form');
    const input = chat.querySelector('#customer-ai-chat-input');
    const sendButton = form.querySelector('button[type="submit"]');
    const messages = chat.querySelector('.customer-ai-chat-messages');
    const status = chat.querySelector('.customer-ai-chat-status');
    const csrfTokenInput = form.querySelector('[name="csrfmiddlewaretoken"]');
    const getCookie = (name) => {
        const match = document.cookie
            .split('; ')
            .find((item) => item.startsWith(`${name}=`));
        return match ? decodeURIComponent(match.split('=').slice(1).join('=')) : '';
    };
    const csrfToken = () => getCookie('csrftoken') || csrfTokenInput?.value || '';
    const isAuthenticated = chat.dataset.authenticated === 'true';

    if (!isAuthenticated) {
        input.disabled = true;
        sendButton.disabled = true;
        input.placeholder = 'Vui lòng đăng nhập để sử dụng trợ lý AI';
    }

    const positionChatPanel = () => {
        if (chat.hidden) return;
        const widgetBounds = widget.getBoundingClientRect();
        const panelBounds = chat.getBoundingClientRect();
        const spaceAbove = widgetBounds.top;
        const spaceBelow = window.innerHeight - widgetBounds.bottom;
        const placeBelow = spaceAbove < panelBounds.height + 12 && spaceBelow > spaceAbove;
        const alignLeft = widgetBounds.left + widgetBounds.width / 2 < window.innerWidth / 2;
        const availableSpace = Math.max(120, (placeBelow ? spaceBelow : spaceAbove) - 12);
        chat.classList.toggle('customer-ai-chat--below', placeBelow);
        chat.classList.toggle('customer-ai-chat--align-left', alignLeft);
        chat.style.maxHeight = `${Math.min(620, availableSpace)}px`;
    };

    const setChatOpen = (open) => {
        chat.hidden = !open;
        toggle.setAttribute('aria-expanded', String(open));
        if (open) {
            positionChatPanel();
            input.focus();
        } else {
            chat.classList.remove('customer-ai-chat--below', 'customer-ai-chat--align-left');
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
        const bounds = widget.getBoundingClientRect();
        dragState = {
            startX: event.clientX,
            startY: event.clientY,
            startLeft: bounds.left,
            startTop: bounds.top,
            moved: false,
        };
    });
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
    document.addEventListener('mouseup', () => {
        if (dragState && dragState.moved) suppressToggleClickUntil = performance.now() + 500;
        dragState = null;
        widget.classList.remove('is-dragging');
    }, true);
    toggle.addEventListener('click', (event) => {
        if (event.detail > 0 && performance.now() < suppressToggleClickUntil) {
            event.preventDefault();
            return;
        }
        setChatOpen(chat.hidden);
    });
    closeButton.addEventListener('click', () => setChatOpen(false));
    window.addEventListener('resize', () => {
        if (widget.style.left && widget.style.top) {
            const bounds = widget.getBoundingClientRect();
            setWidgetPosition(bounds.left, bounds.top);
        }
        positionChatPanel();
    });
    widget.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && !chat.hidden) setChatOpen(false);
    });

    const appendMessage = (text, role, extraClass = '') => {
        const message = document.createElement('p');
        message.className = `customer-ai-chat-message customer-ai-chat-message--${role}${extraClass}`;
        message.textContent = text;
        messages.appendChild(message);
        messages.scrollTop = messages.scrollHeight;
        return message;
    };

    const appendProductCards = (cards) => {
        if (!Array.isArray(cards) || !cards.length) return;
        const container = document.createElement('div');
        container.className = 'customer-ai-chat-product-cards';
        cards.forEach((card) => {
            const link = document.createElement('a');
            link.className = 'customer-ai-chat-product-card';
            link.href = card.url;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';

            if (card.image) {
                const image = document.createElement('img');
                image.src = card.image;
                image.alt = card.name;
                link.appendChild(image);
            }

            const body = document.createElement('div');
            body.className = 'customer-ai-chat-product-card-body';
            const title = document.createElement('strong');
            title.textContent = card.name;
            const price = document.createElement('span');
            price.textContent = `${new Intl.NumberFormat('vi-VN').format(card.price)}đ`;
            body.append(title, price);
            link.appendChild(body);
            container.appendChild(link);
        });
        messages.appendChild(container);
        messages.scrollTop = messages.scrollHeight;
    };

    const historyLoadPromise = isAuthenticated ? fetch(chat.dataset.historyUrl, { credentials: 'same-origin' })
        .then(async (response) => {
            const rawText = await response.text();
            let data;
            try {
                data = JSON.parse(rawText);
            } catch (error) {
                throw new Error('Máy chủ trả về dữ liệu lịch sử không hợp lệ.');
            }
            if (!response.ok || !Array.isArray(data.turns)) throw new Error('Không thể tải lịch sử trao đổi.');
            if (data.turns.length) {
                messages.replaceChildren();
                data.turns.forEach((turn) => {
                    appendMessage(turn.question, 'user');
                    appendMessage(turn.answer, 'assistant');
                });
            }
        })
        .catch((error) => {
            status.textContent = error.message || 'Không thể tải lịch sử trao đổi.';
        }) : Promise.resolve();

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const text = input.value.trim();
        if (!text || sendButton.disabled) return;
        sendButton.disabled = true;
        input.disabled = true;
        await historyLoadPromise;
        status.textContent = '';
        appendMessage(text, 'user');
        const pending = appendMessage('AI đang soạn câu trả lời…', 'assistant', ' customer-ai-chat-message--pending');
        const controller = new AbortController();
        const startedAt = performance.now();
        const timer = window.setInterval(() => {
            pending.textContent = `AI đang soạn câu trả lời… (${Math.floor((performance.now() - startedAt) / 1000)} giây)`;
        }, 1000);
        const timeout = window.setTimeout(() => controller.abort(), 35000);

        try {
            const response = await fetch(chat.dataset.chatUrl, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': 'application/json',
                    'Accept': 'application/json',
                    'X-CSRFToken': csrfToken(),
                },
                signal: controller.signal,
                body: JSON.stringify({ message: text }),
            });
            const rawText = await response.text();
            let data;
            try {
                data = JSON.parse(rawText);
            } catch (error) {
                if (response.status === 403) {
                    throw new Error('Phiên xác thực đã hết hạn hoặc CSRF không hợp lệ. Vui lòng tải lại trang.');
                }
                throw new Error('Máy chủ trả về dữ liệu không hợp lệ. Vui lòng tải lại trang.');
            }
            pending.remove();
            if (!response.ok) throw new Error(data.reply || data.error || 'AI chưa thể trả lời lúc này.');
            appendMessage(data.reply || 'Tôi chưa hiểu câu hỏi của bạn.', 'assistant');
            appendProductCards(data.product_cards);
            input.value = '';
        } catch (error) {
            pending.classList.remove('customer-ai-chat-message--pending');
            pending.textContent = error.name === 'AbortError'
                ? 'AI phản hồi quá lâu. Hãy thử lại hoặc đặt câu hỏi ngắn gọn hơn.'
                : error.message || 'Không thể kết nối với AI. Vui lòng thử lại.';
            status.textContent = pending.textContent;
        } finally {
            window.clearInterval(timer);
            window.clearTimeout(timeout);
            sendButton.disabled = false;
            input.disabled = false;
            input.focus();
        }
    });
});
