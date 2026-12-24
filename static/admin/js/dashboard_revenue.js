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
        this.selectedDate = null;
        this.svg = null;
        this.init();
    }

    init() {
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
        let data = this.chartData[this.selectedMode];
        if (!data || !data.segments || data.segments.length === 0) {
            this.container.innerHTML = '<div class="chart-empty-state"><div class="chart-empty-icon">📊</div><div class="chart-empty-text">Chưa có dữ liệu để hiển thị.</div></div>';
            return;
        }

        // Nếu ở mode completed_revenue và có selectedDate, lấy dữ liệu ngày đó
        if (this.selectedMode === 'completed_revenue' && this.selectedDate && data.daily_breakdown && data.daily_breakdown[this.selectedDate]) {
            const dailyData = data.daily_breakdown[this.selectedDate];
            data = {
                ...data,
                segments: [
                    {
                        label: "Doanh thu hoàn thành",
                        value: 100,
                        color: "#22C55E",
                        count: dailyData.orders,
                    }
                ],
                center: {
                    value: `${dailyData.revenue.toLocaleString('vi-VN')} đ`,
                    label: `${dailyData.orders} đơn hoàn thành`,
                    note: `Ngày ${dailyData.date}`,
                },
            };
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

        this.renderLegend(this.chartData[this.selectedMode]);
    }

    renderLegend(data) {
        const legend = document.querySelector('.dashboard-chart-legend');
        if (!legend) return;
        legend.innerHTML = '';

        // Nếu ở mode completed_revenue và có daily_breakdown, hiển thị danh sách ngày
        if (this.selectedMode === 'completed_revenue' && data.daily_breakdown) {
            const dailyEntries = Object.entries(data.daily_breakdown);
            if (dailyEntries.length > 1) {
                const daysContainer = document.createElement('div');
                daysContainer.className = 'daily-revenue-selector';

                const title = document.createElement('div');
                title.className = 'daily-revenue-title';
                title.textContent = 'Chọn ngày để xem chi tiết:';
                daysContainer.appendChild(title);

                const buttonContainer = document.createElement('div');
                buttonContainer.className = 'daily-revenue-buttons';

                dailyEntries.forEach(([dateKey, dayData]) => {
                    const btn = document.createElement('button');
                    btn.className = 'daily-revenue-btn';
                    if (this.selectedDate === dateKey) {
                        btn.classList.add('active');
                    }
                    btn.textContent = dayData.date;
                    btn.dataset.date = dateKey;
                    btn.addEventListener('click', () => {
                        this.selectedDate = dateKey;
                        this.render();
                    });
                    buttonContainer.appendChild(btn);
                });

                daysContainer.appendChild(buttonContainer);
                legend.appendChild(daysContainer);
            } else if (dailyEntries.length === 1) {
                // Chỉ có 1 ngày, tự động chọn
                this.selectedDate = dailyEntries[0][0];
            }
            return;
        }

        // Hiển thị legend bình thường cho các mode khác
        data.segments.filter((segment) => segment.value > 0).forEach((segment) => {
            const item = document.createElement('div');
            item.className = 'legend-item';

            const color = document.createElement('span');
            color.className = 'legend-color';
            color.style.backgroundColor = segment.color || '#CBD5E1';
            item.appendChild(color);

            const text = document.createElement('div');
            text.className = 'legend-text';
            const unit = (this.selectedMode === 'users') ? 'tài khoản' : 'mục';
            const countText = segment.count !== undefined ? `${segment.count} ${unit}` : `${segment.value}%`;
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

        const unit = (this.selectedMode === 'users') ? 'tài khoản' : 'mục';
        const countText = segment.count !== undefined ? `${segment.count} ${unit}` : `${segment.value}%`;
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
        this.selectedDate = null;
        this.render();
    }
}

window.DashboardDonutChart = DashboardDonutChart;
console.log('[Dashboard] dashboard_revenue.js loaded, DashboardDonutChart defined:', typeof DashboardDonutChart);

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

    // Show/hide revenue date picker based on mode
    const datePickerElement = document.getElementById('revenue-date-picker');
    if (datePickerElement) {
        if (selectedMode === 'revenue') {
            datePickerElement.classList.add('show');
        } else {
            datePickerElement.classList.remove('show');
        }
    }

    if (selectedMode === 'users') {
        title.textContent = 'Người dùng';
        subtitle.textContent = 'Số tài khoản đăng ký hiện tại.';
    } else if (selectedMode === 'products') {
        title.textContent = 'Sản phẩm';
        subtitle.textContent = 'Phân bố sản phẩm theo danh mục hiện có.';
    } else if (selectedMode === 'orders') {
        title.textContent = 'Số đơn hoàn thành';
        subtitle.textContent = 'Số đơn đã hoàn thành trong ngày.';
    } else if (selectedMode === 'phones') {
        title.textContent = 'Số điện thoại bán';
        subtitle.textContent = 'Số điện thoại đã bán trong ngày.';
    } else if (selectedMode === 'completed_revenue') {
        title.textContent = 'Doanh thu đơn hoàn thành';
        subtitle.textContent = 'Chọn ngày bên dưới để xem doanh thu chi tiết.';
    } else {
        title.textContent = 'Doanh thu';
        subtitle.textContent = 'Doanh thu chỉ tính đơn hoàn thành trong ngày.';
    }
}

function dateToDayFirst(value) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    return match ? `${match[3]}/${match[2]}/${match[1]}` : '';
}

function dayFirstToDate(value) {
    const match = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(value.trim());
    if (!match) return '';

    const [, dayText, monthText, yearText] = match;
    const day = Number(dayText);
    const month = Number(monthText);
    const year = Number(yearText);
    const date = new Date(Date.UTC(year, month - 1, day));
    if (
        date.getUTCFullYear() !== year ||
        date.getUTCMonth() !== month - 1 ||
        date.getUTCDate() !== day
    ) return '';

    return `${yearText}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

function connectDayFirstDate(displayInput, dateValue, pickerButton) {
    if (!displayInput || !dateValue) return null;

    displayInput.value = dateToDayFirst(dateValue.value);

    displayInput.addEventListener('input', () => {
        const isoDate = dayFirstToDate(displayInput.value);
        const valid = displayInput.value.trim() === '' || Boolean(isoDate);
        displayInput.setAttribute('aria-invalid', String(!valid));
        displayInput.setCustomValidity(valid ? '' : 'Vui lòng nhập ngày hợp lệ theo định dạng ngày/tháng/năm.');
        dateValue.value = isoDate;
    });

    dateValue.addEventListener('change', () => {
        displayInput.value = dateToDayFirst(dateValue.value);
        displayInput.setAttribute('aria-invalid', 'false');
        displayInput.setCustomValidity('');
    });

    pickerButton?.addEventListener('click', () => {
        if (typeof dateValue.showPicker === 'function') {
            dateValue.showPicker();
        } else {
            dateValue.focus();
            dateValue.click();
        }
    });

    return { dateValue, displayInput };
}

function initializeDashboardChart() {
    const chartContainer = document.querySelector('.dashboard-chart-container');
    if (!chartContainer) return;

    const dashboardForm = document.getElementById('dashboard-date-filter-form');
    const statsScopeInput = document.getElementById('stats_scope');
    const timeUnitSelect = document.getElementById('time_unit');
    const startDate = connectDayFirstDate(
        document.getElementById('from_date_display'),
        document.getElementById('from_date'),
        document.querySelector('[data-date-picker="from_date"]')
    );
    connectDayFirstDate(
        document.getElementById('to_date_display'),
        document.getElementById('to_date'),
        document.querySelector('[data-date-picker="to_date"]')
    );

    if (dashboardForm && statsScopeInput) {
        dashboardForm.addEventListener('submit', (event) => {
            if (!dashboardForm.reportValidity()) {
                event.preventDefault();
                return;
            }
            if (startDate?.displayInput.value.trim() && !startDate.dateValue.value) {
                event.preventDefault();
                startDate.displayInput.setCustomValidity('Vui lòng nhập ngày hợp lệ theo định dạng ngày/tháng/năm.');
                startDate.displayInput.reportValidity();
                return;
            }
            statsScopeInput.value = event.submitter?.classList.contains('date-submit') ? 'custom' : 'quick';
        });
    }

    if (dashboardForm && statsScopeInput && timeUnitSelect) {
        timeUnitSelect.addEventListener('change', () => {
            statsScopeInput.value = 'quick';
            dashboardForm.requestSubmit();
        });
    }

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
            document.querySelectorAll('.kpi-card').forEach((card) => {
                card.classList.toggle('active', card.dataset.chartMode === mode);
            });
        });
    });

    document.querySelectorAll('.kpi-card[data-chart-mode]').forEach((card) => {
        card.addEventListener('click', function() {
            const mode = this.dataset.chartMode;
            if (!mode) return;
            const modeInput = document.querySelector('#dashboard-date-filter-form input[name="mode"]');
            if (modeInput) modeInput.value = mode;
            chart.updateMode(mode);
            setModeButtons(mode);
            document.querySelectorAll('.kpi-card').forEach((cardItem) => {
                cardItem.classList.toggle('active', cardItem.dataset.chartMode === mode);
            });
        });
    });

    // Handle revenue date picker
    const searchBtn = document.getElementById('revenue-search-btn');
    const dateInput = document.getElementById('revenue-single-date');
    const revenueDate = connectDayFirstDate(
        dateInput,
        document.getElementById('revenue-single-date-value'),
        document.querySelector('[data-date-picker="revenue-single-date-value"]')
    );
    
    if (searchBtn && dateInput && revenueDate) {
        if (!revenueDate.dateValue.value) {
            const today = new Date();
            const year = today.getFullYear();
            const month = String(today.getMonth() + 1).padStart(2, '0');
            const day = String(today.getDate()).padStart(2, '0');
            revenueDate.dateValue.value = `${year}-${month}-${day}`;
            dateInput.value = dateToDayFirst(revenueDate.dateValue.value);
        }

        searchBtn.addEventListener('click', function() {
            const selectedDateStr = dayFirstToDate(dateInput.value);
            if (!selectedDateStr) {
                dateInput.setCustomValidity('Vui lòng nhập ngày hợp lệ theo định dạng ngày/tháng/năm.');
                dateInput.reportValidity();
                return;
            }
            dateInput.setCustomValidity('');

            const statsDateInput = document.getElementById('stats_date');
            const dashboardForm = document.getElementById('dashboard-date-filter-form');
            if (statsDateInput) {
                statsDateInput.value = selectedDateStr;
            }
            if (dashboardForm) {
                dashboardForm.submit();
            }
        });

        // Also allow Enter key in date input
        dateInput.addEventListener('keypress', function(e) {
            if (e.key === 'Enter') {
                e.preventDefault();
                searchBtn.click();
            }
        });
    }
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initializeDashboardChart);
} else {
    initializeDashboardChart();
}
