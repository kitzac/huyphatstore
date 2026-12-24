document.addEventListener('DOMContentLoaded', () => {
    const form = document.querySelector('[data-ai-refresh-form]');
    const panel = document.querySelector('[data-ai-analysis-panel]');
    if (!form || !panel) return;

    const statusUrl = form.dataset.aiRefreshStatusUrl;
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
        status.className = `product-ai-status product-ai-status--${result.status_class || result.status || 'error'}`;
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
        if (button.disabled || !statusUrl) return;

        button.disabled = true;
        button.textContent = 'Đang tạo gợi ý…';
        status.textContent = 'AI đang cập nhật đề xuất';
        panel.setAttribute('aria-busy', 'true');
        progress.hidden = false;
        progressRing.style.setProperty('--progress', 0);
        progressRing.setAttribute('aria-valuenow', '0');
        progressPercent.textContent = '0%';
        progressTitle.textContent = 'Đang gửi yêu cầu';
        progressDetail.textContent = 'Gemini đang phân tích số liệu đánh giá tổng hợp.';
        const startTime = performance.now();
        progressElapsed.textContent = 'Đã chạy 0 giây';
        const timer = window.setInterval(() => {
            const seconds = Math.floor((performance.now() - startTime) / 1000);
            progressElapsed.textContent = `Đã chạy ${seconds} giây`;
        }, 1000);

        let receivedResult = false;

        try {
            const startResponse = await fetch(form.action, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Accept': 'application/json',
                    'X-AI-Refresh-Mode': 'background',
                    'X-CSRFToken': csrfToken,
                },
                body: new FormData(form),
            });
            const startData = await startResponse.json();
            if (!startResponse.ok || !startData.job_id) {
                throw new Error(startData.error || 'Không thể bắt đầu cập nhật đề xuất AI.');
            }

            while (!receivedResult) {
                const response = await fetch(
                    `${statusUrl}?job_id=${encodeURIComponent(startData.job_id)}`,
                    { credentials: 'same-origin' },
                );
                const data = await response.json();
                if (!response.ok) {
                    throw new Error(data.error || 'Không thể theo dõi tiến trình cập nhật.');
                }
                showProgress(data.progress || {});
                if (data.state === 'complete' && data.result) {
                    renderResult(data.result);
                    receivedResult = true;
                    if (data.result.status === 'active') {
                        showProgress({
                            percent: 100,
                            title: 'Đã cập nhật gợi ý',
                            detail: 'Gemini đã hoàn tất phân tích số liệu.',
                        });
                    } else {
                        progress.hidden = true;
                    }
                    break;
                }
                await new Promise((resolve) => window.setTimeout(resolve, 500));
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
