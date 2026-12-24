document.addEventListener('DOMContentLoaded', () => {
    const form = document.querySelector('[data-ai-refresh-form]');
    const panel = document.querySelector('[data-ai-analysis-panel]');
    if (!form || !panel) return;

    const button = form.querySelector('button[type="submit"]');
    const status = panel.querySelector('.product-ai-status');
    const analysis = panel.querySelector('.product-ai-analysis');
    const recommendations = panel.querySelector('.product-ai-list');
    const sources = panel.querySelector('[data-ai-sources]');
    const note = panel.querySelector('[data-ai-message]');
    const progress = panel.querySelector('[data-ai-progress]');
    const progressRing = panel.querySelector('[data-progress-ring]');
    const progressPercent = panel.querySelector('[data-progress-percent]');
    const progressTitle = panel.querySelector('[data-progress-title]');
    const progressDetail = panel.querySelector('[data-progress-detail]');
    const progressElapsed = panel.querySelector('[data-progress-elapsed]');
    const csrfToken = form.querySelector('[name="csrfmiddlewaretoken"]').value;
    const originalButtonText = button.innerHTML;

    const renderSources = (items) => {
        sources.replaceChildren();
        const validItems = items.filter((source) =>
            source &&
            typeof source.url === 'string' &&
            source.url.startsWith('https://')
        );
        if (!validItems.length) {
            sources.hidden = true;
            return;
        }

        const heading = document.createElement('strong');
        heading.textContent = 'Nguồn Google tham khảo';
        const list = document.createElement('ul');
        validItems.forEach((source) => {
            const item = document.createElement('li');
            const link = document.createElement('a');
            link.href = source.url;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            link.textContent = source.title || source.url;
            item.appendChild(link);
            list.appendChild(item);
        });
        sources.append(heading, list);
        sources.hidden = false;
    };

    const renderResult = (result) => {
        analysis.textContent = result.analysis || 'AI chưa cung cấp phần phân tích.';
        recommendations.replaceChildren();
        (result.items || []).forEach((text) => {
            const item = document.createElement('li');
            item.textContent = text;
            recommendations.appendChild(item);
        });
        renderSources(result.sources || []);
        note.textContent = result.message || '';
        status.className = `product-ai-status product-ai-status--${result.status || 'error'}`;
        status.title = result.message || '';
        status.replaceChildren();
        const indicator = document.createElement('span');
        indicator.setAttribute('aria-hidden', 'true');
        status.append(indicator, document.createTextNode(result.status_label || 'AI đã cập nhật'));
    };

    const showProgress = (event) => {
        const percent = Math.max(0, Math.min(100, Number(event.percent) || 0));
        progress.hidden = false;
        progressRing.style.setProperty('--progress', percent);
        progressRing.setAttribute('aria-valuenow', String(percent));
        progressPercent.textContent = `${percent}%`;
        progressTitle.textContent = event.title || 'Đang xử lý';
        progressDetail.textContent = event.detail || '';
    };

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (button.disabled) return;

        button.disabled = true;
        button.textContent = 'Đang tra cứu…';
        status.textContent = 'AI đang cập nhật đề xuất';
        panel.setAttribute('aria-busy', 'true');
        progress.hidden = false;
        progressRing.style.setProperty('--progress', 0);
        progressRing.setAttribute('aria-valuenow', '0');
        progressPercent.textContent = '0%';
        progressTitle.textContent = 'Đang gửi yêu cầu';
        progressDetail.textContent = 'Đang kết nối với Gemini và Google Search.';
        const startTime = performance.now();
        progressElapsed.textContent = 'Đã chạy 0 giây';
        const timer = window.setInterval(() => {
            const seconds = Math.floor((performance.now() - startTime) / 1000);
            progressElapsed.textContent = `Đã chạy ${seconds} giây`;
        }, 1000);

        let receivedResult = false;
        let buffer = '';
        const handleEvent = (block) => {
            const dataLine = block.split(/\r?\n/).find((line) => line.startsWith('data:'));
            if (!dataLine) return;
            const event = JSON.parse(dataLine.slice(5).trim());
            if (event.type === 'progress') {
                showProgress(event);
            } else if (event.type === 'result') {
                renderResult(event.data);
                receivedResult = true;
                if (event.data.status === 'active') {
                    showProgress({
                        percent: 100,
                        title: 'Hoàn tất tra cứu',
                        detail: 'Đã xác thực phân tích và nguồn Google.',
                    });
                } else {
                    progress.hidden = true;
                }
            }
        };

        try {
            const response = await fetch(form.action, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Accept': 'text/event-stream',
                    'X-CSRFToken': csrfToken,
                },
                body: new FormData(form),
            });
            if (!response.ok || !response.body) {
                throw new Error('Không thể kết nối để cập nhật đề xuất AI.');
            }

            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            while (true) {
                const { value, done } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });
                const blocks = buffer.split(/\r?\n\r?\n/);
                buffer = blocks.pop();
                blocks.forEach(handleEvent);
            }
            buffer += decoder.decode();
            if (buffer.trim()) handleEvent(buffer);
            if (!receivedResult) {
                throw new Error('Luồng cập nhật đã kết thúc trước khi nhận được kết quả.');
            }
        } catch (error) {
            note.textContent = error.message || 'Không thể kết nối để cập nhật đề xuất AI.';
            status.className = 'product-ai-status product-ai-status--error';
            status.replaceChildren();
            const indicator = document.createElement('span');
            indicator.setAttribute('aria-hidden', 'true');
            status.append(indicator, document.createTextNode('Cập nhật chưa thành công'));
            progress.hidden = true;
        } finally {
            window.clearInterval(timer);
            button.disabled = false;
            button.innerHTML = originalButtonText;
            panel.removeAttribute('aria-busy');
        }
    });
});
