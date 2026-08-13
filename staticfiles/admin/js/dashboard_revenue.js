/**
 * Dashboard donut chart for admin overview.
 * - revenue: percent to 50M target on selected day
 * - users: total user count
 * - products: category percent distribution
 */
class DashboardDonutChart {
    constructor(container, chartData, selectedMode = 'revenue') {
        this.container = container;
        this.chartData = chartData;
        this.selectedMode = selectedMode;
        this.svg = null;
        this.render();
    }

    polarToCartesian(centerX, centerY, radius, angleInDegrees) {
        const angleInRadians = (angleInDegrees - 90) * Math.PI / 180.0;
        return {
            x: centerX + (radius * Math.cos(angleInRadians)),
            y: centerY + (radius * Math.sin(angleInRadians))
        };
    }

    describeArc(x, y, radius, startAngle, endAngle) {
        const start = this.polarToCartesian(x, y, radius, endAngle);
        const end = this.polarToCartesian(x, y, radius, startAngle);
        const largeArcFlag = endAngle - startAngle <= 180 ? '0' : '1';

        return [
            'M', start.x, start.y,
            'A', radius, radius, 0, largeArcFlag, 0, end.x, end.y,
            'L', x, y,
            'Z'
        ].join(' ');
    }

    render() {
        const data = this.chartData[this.selectedMode];
        if (!data || !data.segments || data.segments.length === 0) {
            this.container.innerHTML = '<div class="chart-empty-state"><div class="chart-empty-icon">📊</div><div class="chart-empty-text">Chưa có dữ liệu để hiển thị.</div></div>';
            return;
        }

        this.container.innerHTML = '';
        const wrapper = document.createElement('div');
        wrapper.className = 'dashboard-chart-shell';

        this.svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        this.svg.setAttribute('class', 'dashboard-donut-svg');
        this.svg.setAttribute('viewBox', '0 0 760 600');
        this.svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
        this.svg.setAttribute('role', 'img');
        this.svg.setAttribute('aria-label', `${data.title} chart`);
        // Prevent draggable ghost and platform tap highlight
        this.svg.setAttribute('draggable', 'false');
        this.svg.setAttribute('focusable', 'false');
        this.svg.setAttribute('tabindex', '-1');
        this.svg.setAttribute('aria-hidden', 'true');
        this.svg.setAttribute('style', '-webkit-user-drag: none; -webkit-tap-highlight-color: transparent;');
        this.svg.addEventListener('dragstart', (e) => e.preventDefault());
        // Prevent mouse/touch default that can create drag-image artifacts in some browsers
        this.svg.addEventListener('mousedown', (e) => e.preventDefault());
        this.svg.addEventListener('touchstart', (e) => e.preventDefault());

        // Increase outer radius ~40% to thicken colored ring outward
        const radius = 234;
        const center = { x: 380, y: 300 };
        let startAngle = 0;
        const total = Math.max(data.segments.reduce((sum, item) => sum + item.value, 0), 1);

        data.segments.forEach((segment) => {
            if (segment.value <= 0) return;
            const sweep = Math.min(360, (segment.value / total) * 360);
            const endAngle = startAngle + sweep;
            const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            // prevent drag ghost and disable user-drag on paths
            path.setAttribute('draggable', 'false');
            path.setAttribute('focusable', 'false');
            path.setAttribute('tabindex', '-1');
            path.setAttribute('stroke', 'none');
            path.setAttribute('stroke-width', '0');
            path.setAttribute('vector-effect', 'non-scaling-stroke');
            path.setAttribute('style', '-webkit-user-drag: none; -webkit-tap-highlight-color: transparent; pointer-events: auto;');
            path.addEventListener('dragstart', (e) => e.preventDefault());
            path.addEventListener('mousedown', (e) => e.preventDefault());
            path.addEventListener('touchstart', (e) => e.preventDefault());
            
            // Xử lý trường hợp vòng tròn 100% (360 độ)
            let pathData;
            if (Math.abs(sweep - 360) < 0.1) {
                // Vẽ 2 nửa vòng để tạo đường tròn hoàn chỉnh
                const start = this.polarToCartesian(center.x, center.y, radius, 0);
                const mid = this.polarToCartesian(center.x, center.y, radius, 180);
                pathData = [
                    'M', start.x, start.y,
                    'A', radius, radius, 0, 0, 1, mid.x, mid.y,
                    'A', radius, radius, 0, 0, 1, start.x, start.y,
                    'Z'
                ].join(' ');
            } else {
                pathData = this.describeArc(center.x, center.y, radius, startAngle, endAngle);
            }
            
            path.setAttribute('d', pathData);
            path.setAttribute('fill', segment.color || '#CBD5E1');
            path.setAttribute('class', 'donut-segment');
            path.setAttribute('data-label', segment.label || 'Đang cập nhật');
            path.setAttribute('data-count', segment.count !== undefined ? segment.count : '');
            path.setAttribute('data-percent', ((segment.value / total) * 100).toFixed(1));
            path.addEventListener('mouseenter', (event) => this.showTooltip(event, segment));
            path.addEventListener('mouseleave', () => this.hideTooltip());
            this.svg.appendChild(path);
            startAngle = endAngle;
        });

        const innerCircle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        innerCircle.setAttribute('cx', center.x);
        innerCircle.setAttribute('cy', center.y);
        // Increase core radius by 25% relative to previous 105
        innerCircle.setAttribute('r', 131);
        innerCircle.setAttribute('stroke', 'none');
        innerCircle.setAttribute('stroke-width', '0');
        innerCircle.setAttribute('focusable', 'false');
        innerCircle.setAttribute('tabindex', '-1');
        innerCircle.setAttribute('fill', '#f8fafc');
        this.svg.appendChild(innerCircle);

        const centerValue = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        centerValue.setAttribute('x', center.x);
        centerValue.setAttribute('y', center.y - 10);
        centerValue.setAttribute('text-anchor', 'middle');
        centerValue.setAttribute('class', 'donut-center-value');
        centerValue.textContent = data.center?.value || '';
        this.svg.appendChild(centerValue);

        const centerLabel = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        centerLabel.setAttribute('x', center.x);
        centerLabel.setAttribute('y', center.y + 16);
        centerLabel.setAttribute('text-anchor', 'middle');
        centerLabel.setAttribute('class', 'donut-center-label');
        centerLabel.textContent = data.center?.label || '';
        this.svg.appendChild(centerLabel);

        const innerNote = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        innerNote.setAttribute('x', center.x);
        innerNote.setAttribute('y', center.y + 38);
        innerNote.setAttribute('text-anchor', 'middle');
        innerNote.setAttribute('class', 'donut-center-note');
        innerNote.textContent = data.center?.note || '';
        this.svg.appendChild(innerNote);

        wrapper.appendChild(this.svg);
        this.container.appendChild(wrapper);

        this.renderLegend(data);
    }

    renderLegend(data) {
        const legend = document.querySelector('.dashboard-chart-legend');
        if (!legend) return;
        legend.innerHTML = '';

        data.segments.filter((segment) => segment.value > 0).forEach((segment) => {
            const item = document.createElement('div');
            item.className = 'legend-item';

            const color = document.createElement('span');
            color.className = 'legend-color';
            color.style.backgroundColor = segment.color || '#CBD5E1';
            item.appendChild(color);

            const text = document.createElement('div');
            text.className = 'legend-text';
            const countText = segment.count !== undefined ? `${segment.count} mục` : `${segment.value}%`;
            text.innerHTML = `<strong>${segment.label}</strong><span>${countText}</span>`;
            item.appendChild(text);
            legend.appendChild(item);
        });
    }

    showTooltip(event, segment) {
        let tooltip = this.container.querySelector('.chart-tooltip');
        if (!tooltip) {
            tooltip = document.createElement('div');
            tooltip.className = 'chart-tooltip';
            this.container.appendChild(tooltip);
        }

        const countText = segment.count !== undefined ? `${segment.count} mục` : `${segment.value}%`;
        tooltip.innerHTML = `
            <div class="chart-tooltip-header">${segment.label}</div>
            <div class="chart-tooltip-value">${countText}</div>
            <div class="chart-tooltip-change">${segment.count !== undefined ? `${segment.value}%` : ''}</div>
        `;
        tooltip.classList.add('active');

        const rect = event.target.getBoundingClientRect();
        const containerRect = this.container.getBoundingClientRect();
        tooltip.style.left = `${rect.left - containerRect.left + rect.width / 2}px`;
        tooltip.style.top = `${rect.top - containerRect.top - 10}px`;
    }

    hideTooltip() {
        const tooltip = this.container.querySelector('.chart-tooltip');
        if (tooltip) {
            tooltip.classList.remove('active');
        }
    }

    updateMode(mode) {
        this.selectedMode = mode;
        this.render();
    }
}

function parseChartData(container) {
    try {
        return JSON.parse(container.dataset.chart || '{}');
    } catch (error) {
        console.error('Không thể phân tích dữ liệu biểu đồ:', error);
        return {};
    }
}

function setModeButtons(selectedMode) {
    const buttons = document.querySelectorAll('.dashboard-mode-button');
    buttons.forEach((button) => {
        button.classList.toggle('active', button.dataset.mode === selectedMode);
    });
    const title = document.getElementById('chart-mode-title');
    const subtitle = document.getElementById('chart-mode-subtitle');
    if (!title || !subtitle) return;

    if (selectedMode === 'users') {
        title.textContent = 'Người dùng';
        subtitle.textContent = 'Số tài khoản đăng ký hiện tại.';
    } else if (selectedMode === 'products') {
        title.textContent = 'Sản phẩm';
        subtitle.textContent = 'Phân bố sản phẩm theo danh mục hiện có.';
    } else {
        title.textContent = 'Doanh thu';
        subtitle.textContent = 'Doanh thu chỉ tính đơn hoàn thành trong ngày.';
    }
}

document.addEventListener('DOMContentLoaded', function() {
    const chartContainer = document.querySelector('.dashboard-chart-container');
    if (!chartContainer) return;

    const chartData = parseChartData(chartContainer);
    const selectedMode = chartContainer.dataset.selectedMode || 'revenue';
    const chart = new DashboardDonutChart(chartContainer, chartData, selectedMode);

    setModeButtons(selectedMode);

    document.querySelectorAll('.dashboard-mode-button').forEach((button) => {
        button.addEventListener('click', function() {
            const mode = this.dataset.mode;
            if (!mode) return;
            const modeInput = document.querySelector('#dashboard-date-filter-form input[name="mode"]');
            if (modeInput) modeInput.value = mode;
            chart.updateMode(mode);
            setModeButtons(mode);
        });
    });
});
