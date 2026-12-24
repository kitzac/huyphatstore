/**
 * Interactive charts for the admin overview.
 * Revenue and sales metrics use time-series charts; users and products use pie charts.
 */
class DashboardDonutChart {
    constructor(container, chartData, selectedMode = 'completed_revenue') {
        this.container = container;
        this.chartData = chartData;
        this.selectedMode = selectedMode;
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

    showEmptyState() {
        this.container.innerHTML = '<div class="chart-empty-state"><div class="chart-empty-icon">📊</div><div class="chart-empty-text">Chưa có dữ liệu để hiển thị.</div></div>';
        const legend = document.querySelector('.dashboard-chart-legend');
        if (legend) legend.innerHTML = '';
    }

    createChartSvg(className, width, height, title) {
        const shell = document.createElement('div');
        shell.className = 'dashboard-chart-shell';
        const scrollFrame = document.createElement('div');
        scrollFrame.className = 'dashboard-chart-visual';
        this.svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        this.svg.setAttribute('class', className);
        this.svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
        this.svg.setAttribute('role', 'img');
        this.svg.setAttribute('aria-label', title);
        this.svg.style.width = `${width}px`;
        this.svg.style.maxWidth = 'none';
        scrollFrame.appendChild(this.svg);
        shell.appendChild(scrollFrame);
        this.container.innerHTML = '';
        this.container.appendChild(shell);
    }

    renderPieChart(data) {
        const segments = (data.segments || []).filter((segment) => Number(segment.value) > 0);
        if (!segments.length) {
            this.showEmptyState();
            return;
        }

        const width = 760;
        const height = 420;
        const center = { x: width / 2, y: height / 2 };
        const radius = 158;
        const total = segments.reduce((sum, segment) => sum + Number(segment.value), 0);
        this.createChartSvg('dashboard-pie-svg', width, height, `${data.title} - biểu đồ tròn`);

        let startAngle = 0;
        segments.forEach((segment) => {
            const sweep = (Number(segment.value) / total) * 360;
            const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            const pathData = Math.abs(sweep - 360) < 0.1
                ? [
                    'M', center.x, center.y - radius,
                    'A', radius, radius, 0, 0, 1, center.x, center.y + radius,
                    'A', radius, radius, 0, 0, 1, center.x, center.y - radius,
                    'Z',
                ].join(' ')
                : this.describeArc(center.x, center.y, radius, startAngle, startAngle + sweep);
            path.setAttribute('d', pathData);
            path.setAttribute('fill', segment.color || '#CBD5E1');
            path.setAttribute('class', 'donut-segment');
            path.setAttribute('aria-label', `${segment.label}: ${segment.count}`);
            const title = document.createElementNS('http://www.w3.org/2000/svg', 'title');
            title.textContent = `${segment.label}: ${segment.count}`;
            path.appendChild(title);
            this.svg.appendChild(path);
            startAngle += sweep;
        });

        if (data.center) {
            [
                { value: data.center.value, y: center.y - 12, className: 'pie-center-value' },
                { value: data.center.label, y: center.y + 12, className: 'pie-center-label' },
                { value: data.center.note, y: center.y + 34, className: 'pie-center-label' },
            ].forEach((line) => {
                if (!line.value) return;
                const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
                text.setAttribute('x', center.x);
                text.setAttribute('y', line.y);
                text.setAttribute('text-anchor', 'middle');
                text.setAttribute('class', line.className);
                text.textContent = line.value;
                this.svg.appendChild(text);
            });
        }

        this.renderLegend(data);
    }

    renderCategorySalesChart(data, chartTitle = 'Số sản phẩm bán theo danh mục', gradientColors = ['#2563EB', '#14B8A6']) {
        const categories = data.categories || [];
        if (!categories.length) {
            this.showEmptyState();
            return;
        }

        const legend = document.querySelector('.dashboard-chart-legend');
        if (legend) legend.innerHTML = '';
        const width = 1000;
        const rowHeight = 54;
        const height = categories.length * rowHeight + 36;
        const barX = 205;
        const barWidth = 705;
        const maximum = Math.max(...categories.map((category) => Number(category.value) || 0), 1);
        const format = (value) => new Intl.NumberFormat('vi-VN').format(value);

        this.createChartSvg('dashboard-category-sales-svg', width, height, chartTitle);
        this.svg.style.width = '100%';
        this.svg.style.maxWidth = '100%';
        this.svg.style.height = 'auto';

        const defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs');
        const gradient = document.createElementNS('http://www.w3.org/2000/svg', 'linearGradient');
        gradient.setAttribute('id', 'category-sales-gradient');
        gradientColors.forEach((color, index) => {
            const stop = document.createElementNS('http://www.w3.org/2000/svg', 'stop');
            stop.setAttribute('offset', index === 0 ? '0%' : '100%');
            stop.setAttribute('stop-color', color);
            gradient.appendChild(stop);
        });
        defs.appendChild(gradient);
        this.svg.appendChild(defs);

        categories.forEach((category, index) => {
            const value = Number(category.value) || 0;
            const y = 18 + index * rowHeight;

            const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
            label.setAttribute('x', '24');
            label.setAttribute('y', y + 17);
            label.setAttribute('class', 'category-sales-label');
            label.textContent = category.label;
            this.svg.appendChild(label);

            const track = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
            track.setAttribute('x', barX);
            track.setAttribute('y', y + 3);
            track.setAttribute('width', barWidth);
            track.setAttribute('height', '18');
            track.setAttribute('rx', '9');
            track.setAttribute('class', 'category-sales-track');
            this.svg.appendChild(track);

            if (value > 0) {
                const bar = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
                bar.setAttribute('x', barX);
                bar.setAttribute('y', y + 3);
                bar.setAttribute('width', Math.max(12, (value / maximum) * barWidth));
                bar.setAttribute('height', '18');
                bar.setAttribute('rx', '9');
                bar.setAttribute('fill', 'url(#category-sales-gradient)');
                bar.setAttribute('class', 'category-sales-bar');
                this.svg.appendChild(bar);
            }

            const count = document.createElementNS('http://www.w3.org/2000/svg', 'text');
            count.setAttribute('x', '976');
            count.setAttribute('y', y + 17);
            count.setAttribute('text-anchor', 'end');
            count.setAttribute('class', 'category-sales-count');
            count.textContent = format(value);
            this.svg.appendChild(count);
        });
    }

    renderNewProductsColumnChart(data) {
        const categories = data.categories || [];
        if (!categories.length) {
            this.showEmptyState();
            return;
        }

        const width = 900;
        const height = 420;
        const left = 74;
        const right = width - 34;
        const top = 36;
        const bottom = 320;
        const plotHeight = bottom - top;
        const total = categories.reduce((sum, category) => sum + (Number(category.value) || 0), 0);
        const maximum = Math.max(...categories.map((category) => Number(category.value) || 0), 1);
        const tickStep = Math.max(1, Math.ceil(maximum / 4));
        const scaleMaximum = tickStep * 4;
        const slotWidth = (right - left) / categories.length;
        const barWidth = Math.min(76, slotWidth * 0.56);
        const colors = ['#EF4444', '#22C55E', '#3B82F6', '#F59E0B', '#8B5CF6'];
        const format = (value) => new Intl.NumberFormat('vi-VN').format(value);
        this.createChartSvg('dashboard-series-svg', width, height, 'Sản phẩm mới theo danh mục - biểu đồ cột');
        this.svg.style.width = '100%';
        this.svg.style.maxWidth = '900px';
        this.svg.style.height = 'auto';

        for (let tick = 0; tick <= 4; tick += 1) {
            const value = scaleMaximum * (1 - tick / 4);
            const y = top + (plotHeight * tick) / 4;
            const grid = document.createElementNS('http://www.w3.org/2000/svg', 'line');
            grid.setAttribute('x1', left);
            grid.setAttribute('x2', right);
            grid.setAttribute('y1', y);
            grid.setAttribute('y2', y);
            grid.setAttribute('class', 'chart-grid-line');
            this.svg.appendChild(grid);

            const axisLabel = document.createElementNS('http://www.w3.org/2000/svg', 'text');
            axisLabel.setAttribute('x', left - 12);
            axisLabel.setAttribute('y', y + 4);
            axisLabel.setAttribute('text-anchor', 'end');
            axisLabel.setAttribute('class', 'series-axis-label');
            axisLabel.textContent = format(value);
            this.svg.appendChild(axisLabel);
        }

        categories.forEach((category, index) => {
            const value = Number(category.value) || 0;
            const x = left + slotWidth * (index + 0.5);
            const barHeight = (value / scaleMaximum) * plotHeight;
            if (value > 0) {
                const bar = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
                bar.setAttribute('x', x - barWidth / 2);
                bar.setAttribute('y', bottom - barHeight);
                bar.setAttribute('width', barWidth);
                bar.setAttribute('height', barHeight);
                bar.setAttribute('rx', '8');
                bar.setAttribute('fill', category.color || colors[index % colors.length]);
                bar.setAttribute('class', 'new-products-column');
                bar.setAttribute('aria-label', `${category.label}: ${format(value)} sản phẩm mới`);
                const tooltip = document.createElementNS('http://www.w3.org/2000/svg', 'title');
                tooltip.textContent = `${category.label}: ${format(value)} sản phẩm mới`;
                bar.appendChild(tooltip);
                this.svg.appendChild(bar);
            }

            const valueLabel = document.createElementNS('http://www.w3.org/2000/svg', 'text');
            valueLabel.setAttribute('x', x);
            valueLabel.setAttribute('y', Math.max(top + 16, bottom - barHeight - 10));
            valueLabel.setAttribute('text-anchor', 'middle');
            valueLabel.setAttribute('class', 'series-value-label');
            valueLabel.textContent = format(value);
            this.svg.appendChild(valueLabel);

            const categoryColor = category.color || colors[index % colors.length];
            const labelWidth = Math.min(154, slotWidth - 14);
            const labelY = bottom + 12;
            const labelPill = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
            labelPill.setAttribute('x', x - labelWidth / 2);
            labelPill.setAttribute('y', labelY);
            labelPill.setAttribute('width', labelWidth);
            labelPill.setAttribute('height', '34');
            labelPill.setAttribute('rx', '17');
            labelPill.setAttribute('fill', categoryColor);
            labelPill.setAttribute('fill-opacity', '0.1');
            labelPill.setAttribute('stroke', categoryColor);
            labelPill.setAttribute('stroke-opacity', '0.28');
            labelPill.setAttribute('class', 'new-products-category-pill');
            this.svg.appendChild(labelPill);

            const categoryDot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
            categoryDot.setAttribute('cx', x - labelWidth / 2 + 17);
            categoryDot.setAttribute('cy', labelY + 17);
            categoryDot.setAttribute('r', '4');
            categoryDot.setAttribute('fill', categoryColor);
            categoryDot.setAttribute('class', 'new-products-category-dot');
            this.svg.appendChild(categoryDot);

            const categoryLabel = document.createElementNS('http://www.w3.org/2000/svg', 'text');
            categoryLabel.setAttribute('x', x - labelWidth / 2 + 28);
            categoryLabel.setAttribute('y', labelY + 22);
            categoryLabel.setAttribute('text-anchor', 'start');
            categoryLabel.setAttribute('class', 'new-products-category-label');
            categoryLabel.textContent = category.label;
            this.svg.appendChild(categoryLabel);
        });

        const legend = document.querySelector('.dashboard-chart-legend');
        if (legend) legend.innerHTML = '';

        const totalLabel = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        totalLabel.setAttribute('x', width / 2);
        totalLabel.setAttribute('y', height - 14);
        totalLabel.setAttribute('text-anchor', 'middle');
        totalLabel.setAttribute('class', 'series-axis-label');
        totalLabel.textContent = `Tổng cộng: ${format(total)} sản phẩm mới`;
        this.svg.appendChild(totalLabel);
    }

    renderSeriesChart(points, metric, color, chartType, unit, title, options = {}) {
        const validPoints = points.map((point) => ({
            ...point,
            value: Number(point[metric]) || 0,
        }));
        if (!validPoints.length) {
            this.showEmptyState();
            return;
        }

        const width = Math.max(760, validPoints.length * (options.slotWidth || 64));
        const height = 420;
        const left = 72;
        const right = width - 28;
        const top = 28;
        const bottom = 350;
        const plotWidth = right - left;
        const plotHeight = bottom - top;
        const dataMaximum = Math.max(...validPoints.map((point) => point.value), 0);
        const maximum = Math.max(dataMaximum, 1);
        const labelStep = options.showAllLabels
            ? 1
            : Math.max(1, Math.ceil(validPoints.length / 12));
        this.createChartSvg('dashboard-series-svg', width, height, `${title} - biểu đồ ${chartType === 'line' ? 'đường' : 'cột'}`);

        if (options.barGradient) {
            const defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs');
            const gradient = document.createElementNS('http://www.w3.org/2000/svg', 'linearGradient');
            gradient.setAttribute('id', 'daily-revenue-gradient');
            gradient.setAttribute('x1', '0');
            gradient.setAttribute('x2', '0');
            gradient.setAttribute('y1', '0');
            gradient.setAttribute('y2', '1');
            [
                { offset: '0%', color: '#34D399' },
                { offset: '100%', color: '#059669' },
            ].forEach((stopData) => {
                const stop = document.createElementNS('http://www.w3.org/2000/svg', 'stop');
                stop.setAttribute('offset', stopData.offset);
                stop.setAttribute('stop-color', stopData.color);
                gradient.appendChild(stop);
            });
            defs.appendChild(gradient);
            this.svg.appendChild(defs);
        }

        for (let index = 0; index <= 4; index += 1) {
            if (dataMaximum === 0 && index < 4) continue;
            const y = top + (plotHeight * index) / 4;
            const value = maximum * (1 - index / 4);
            const grid = document.createElementNS('http://www.w3.org/2000/svg', 'line');
            grid.setAttribute('x1', left);
            grid.setAttribute('x2', right);
            grid.setAttribute('y1', y);
            grid.setAttribute('y2', y);
            grid.setAttribute('class', 'chart-grid-line');
            this.svg.appendChild(grid);

            const axisLabel = document.createElementNS('http://www.w3.org/2000/svg', 'text');
            axisLabel.setAttribute('x', left - 10);
            axisLabel.setAttribute('y', y + 4);
            axisLabel.setAttribute('text-anchor', 'end');
            axisLabel.setAttribute('class', 'series-axis-label');
            axisLabel.textContent = unit === 'đ'
                ? `${new Intl.NumberFormat('vi-VN', {
                    notation: value >= 1000000 ? 'compact' : 'standard',
                    maximumFractionDigits: value >= 1000000 ? 1 : 0,
                }).format(value)} đ`
                : new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 0 }).format(value);
            this.svg.appendChild(axisLabel);
        }

        const slotWidth = plotWidth / validPoints.length;
        const linePoints = [];
        validPoints.forEach((point, index) => {
            const x = left + slotWidth * (index + 0.5);
            const y = bottom - (point.value / maximum) * plotHeight;
            const attachDailyRevenueEvents = (target, keyboardAccessible = false) => {
                if (keyboardAccessible) target.setAttribute('tabindex', '0');
                target.setAttribute(
                    'aria-label',
                    `${point.label}: ${new Intl.NumberFormat('vi-VN').format(point.value)} ${unit}, ${point.orders || 0} đơn hoàn thành`
                );
                target.addEventListener('mouseenter', (event) => this.showDailyRevenueTooltip(event, point));
                target.addEventListener('focus', (event) => this.showDailyRevenueTooltip(event, point));
                target.addEventListener('click', (event) => this.showDailyRevenueTooltip(event, point));
                target.addEventListener('mouseleave', () => this.hideTooltip());
                target.addEventListener('blur', () => this.hideTooltip());
            };

            if (chartType === 'bar') {
                let hoverTarget = null;
                if (options.dailyRevenueDetails) {
                    hoverTarget = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
                    hoverTarget.setAttribute('x', left + slotWidth * index);
                    hoverTarget.setAttribute('y', top);
                    hoverTarget.setAttribute('width', slotWidth);
                    hoverTarget.setAttribute('height', plotHeight);
                    hoverTarget.setAttribute('fill', 'transparent');
                    hoverTarget.setAttribute('class', 'daily-revenue-hover-target');
                    hoverTarget.style.pointerEvents = 'all';
                    hoverTarget.style.cursor = 'pointer';
                    attachDailyRevenueEvents(hoverTarget, true);
                    this.svg.appendChild(hoverTarget);
                }

                const bar = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
                const barHeight = Math.max(0, bottom - y);
                const visibleBarHeight = Math.max(2, barHeight);
                const barWidth = Math.min(options.barMaxWidth || 38, slotWidth * (options.barRatio || 0.58));
                bar.setAttribute('x', x - barWidth / 2);
                bar.setAttribute('y', bottom - visibleBarHeight);
                bar.setAttribute('width', barWidth);
                bar.setAttribute('height', visibleBarHeight);
                bar.setAttribute('rx', '5');
                bar.setAttribute('fill', options.barGradient ? 'url(#daily-revenue-gradient)' : color);
                bar.setAttribute('class', `series-bar${options.barClass ? ` ${options.barClass}` : ''}`);
                if (options.dailyRevenueDetails) {
                    attachDailyRevenueEvents(bar);
                } else {
                    const tooltip = document.createElementNS('http://www.w3.org/2000/svg', 'title');
                    tooltip.textContent = `${point.label}: ${new Intl.NumberFormat('vi-VN').format(point.value)} ${unit}`;
                    bar.appendChild(tooltip);
                }
                this.svg.appendChild(bar);
                if (hoverTarget) {
                    hoverTarget.addEventListener('focus', () => bar.classList.add('daily-revenue-target-focused'));
                    hoverTarget.addEventListener('blur', () => bar.classList.remove('daily-revenue-target-focused'));
                }
                if (validPoints.length <= 12 || options.showValueLabels) {
                    const valueLabel = document.createElementNS('http://www.w3.org/2000/svg', 'text');
                    valueLabel.setAttribute('x', x);
                    valueLabel.setAttribute('y', bottom - visibleBarHeight - 8);
                    valueLabel.setAttribute('text-anchor', 'middle');
                    valueLabel.setAttribute('class', options.valueLabelClass || 'series-value-label');
                    valueLabel.textContent = options.valueFormatter
                        ? options.valueFormatter(point.value)
                        : new Intl.NumberFormat('vi-VN').format(point.value);
                    this.svg.appendChild(valueLabel);
                }
            } else {
                linePoints.push(`${x},${y}`);
            }

            if (index % labelStep === 0 || index === validPoints.length - 1) {
                const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
                label.setAttribute('x', x);
                label.setAttribute('y', bottom + 24);
                label.setAttribute('text-anchor', 'middle');
                label.setAttribute('class', options.xLabelClass || 'series-x-label');
                const displayLabel = options.labelFormatter
                    ? options.labelFormatter(point)
                    : point.label;
                label.textContent = displayLabel.length > 12
                    ? `${displayLabel.slice(0, 11)}…`
                    : displayLabel;
                const fullLabel = document.createElementNS('http://www.w3.org/2000/svg', 'title');
                fullLabel.textContent = point.label;
                label.appendChild(fullLabel);
                this.svg.appendChild(label);
            }

            if (chartType === 'line') {
                const pointMarker = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
                pointMarker.setAttribute('cx', x);
                pointMarker.setAttribute('cy', y);
                pointMarker.setAttribute('r', '4');
                pointMarker.setAttribute('fill', color);
                pointMarker.setAttribute('class', 'series-point');
                const tooltip = document.createElementNS('http://www.w3.org/2000/svg', 'title');
                tooltip.textContent = `${point.label}: ${new Intl.NumberFormat('vi-VN').format(point.value)} ${unit}`;
                pointMarker.appendChild(tooltip);
                this.svg.appendChild(pointMarker);
            }
        });

        if (chartType === 'line') {
            const line = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
            line.setAttribute('points', linePoints.join(' '));
            line.setAttribute('class', 'series-line');
            line.setAttribute('stroke', color);
            this.svg.insertBefore(line, this.svg.firstChild);
        }

        this.renderSeriesLegend(title, color);
    }

    renderOrdersBulletChart(data) {
        const completed = Math.max(0, Number(data.center?.value) || 0);
        const target = Math.max(1, Number(data.target) || 20);
        const scaleMaximum = Math.max(target, Math.ceil(completed / target) * target);
        const width = 1000;
        const height = 320;
        const track = { x: 60, y: 145, width: 880, height: 34 };
        const valueWidth = Math.min(completed / scaleMaximum, 1) * track.width;
        const targetX = track.x + (target / scaleMaximum) * track.width;
        const valueX = track.x + valueWidth;
        const format = (value) => new Intl.NumberFormat('vi-VN').format(value);

        this.createChartSvg('dashboard-bullet-svg', width, height, 'Số đơn hoàn thành - biểu đồ tiến độ mục tiêu');
        this.svg.style.width = '100%';
        this.svg.style.maxWidth = '100%';
        this.svg.style.height = 'auto';

        const heading = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        heading.setAttribute('x', track.x);
        heading.setAttribute('y', 83);
        heading.setAttribute('class', 'bullet-value');
        heading.textContent = `${format(completed)} / ${format(target)} đơn`;
        this.svg.appendChild(heading);

        const background = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
        background.setAttribute('x', track.x);
        background.setAttribute('y', track.y);
        background.setAttribute('width', track.width);
        background.setAttribute('height', track.height);
        background.setAttribute('rx', '17');
        background.setAttribute('class', 'bullet-track');
        this.svg.appendChild(background);

        if (valueWidth > 0) {
            const progress = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
            progress.setAttribute('x', track.x);
            progress.setAttribute('y', track.y);
            progress.setAttribute('width', Math.max(0, valueWidth));
            progress.setAttribute('height', track.height);
            progress.setAttribute('rx', '17');
            progress.setAttribute('class', 'bullet-progress');
            this.svg.appendChild(progress);
        }

        const marker = document.createElementNS('http://www.w3.org/2000/svg', 'line');
        marker.setAttribute('x1', targetX);
        marker.setAttribute('x2', targetX);
        marker.setAttribute('y1', track.y - 12);
        marker.setAttribute('y2', track.y + track.height + 12);
        marker.setAttribute('class', 'bullet-target-marker');
        this.svg.appendChild(marker);

        const completionMarker = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        completionMarker.setAttribute('cx', valueX);
        completionMarker.setAttribute('cy', track.y + track.height / 2);
        completionMarker.setAttribute('r', '7');
        completionMarker.setAttribute('class', 'bullet-completion-marker');
        this.svg.appendChild(completionMarker);

        [
            { x: track.x, anchor: 'start', label: '0' },
            { x: targetX, anchor: targetX === track.x + track.width ? 'end' : 'middle', label: `Mục tiêu ${format(target)}` },
            ...(scaleMaximum > target ? [{ x: track.x + track.width, anchor: 'end', label: format(scaleMaximum) }] : []),
        ].forEach((tick) => {
            const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
            label.setAttribute('x', tick.x);
            label.setAttribute('y', track.y + track.height + 42);
            label.setAttribute('text-anchor', tick.anchor);
            label.setAttribute('class', 'bullet-axis-label');
            label.textContent = tick.label;
            this.svg.appendChild(label);
        });

        const note = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        note.setAttribute('x', width / 2);
        note.setAttribute('y', 267);
        note.setAttribute('text-anchor', 'middle');
        note.setAttribute('class', 'bullet-note');
        note.textContent = completed >= target
            ? `Đã đạt ${Math.round((completed / target) * 100)}% mục tiêu`
            : `Còn ${format(target - completed)} đơn để đạt mục tiêu`;
        this.svg.appendChild(note);

        this.renderSeriesLegend('Đơn hoàn thành', '#8B5CF6');
    }

    renderSeriesLegend(label, color) {
        const legend = document.querySelector('.dashboard-chart-legend');
        if (!legend) return;
        legend.innerHTML = '';
        const item = document.createElement('div');
        item.className = 'legend-item';
        const marker = document.createElement('span');
        marker.className = 'legend-color';
        marker.style.backgroundColor = color;
        const text = document.createElement('div');
        text.className = 'legend-text';
        text.textContent = label;
        item.append(marker, text);
        legend.appendChild(item);
    }

    render() {
        let data = this.chartData[this.selectedMode];
        if (!data) {
            this.showEmptyState();
            return;
        }

        if (this.selectedMode === 'revenue') {
            this.renderSeriesChart(this.chartData.period_stats || [], 'revenue', '#3B82F6', 'bar', 'đ', 'Doanh thu theo thời gian');
            return;
        }
        if (this.selectedMode === 'orders') {
            this.renderOrdersBulletChart(data);
            return;
        }
        if (this.selectedMode === 'phones') {
            this.renderCategorySalesChart(data);
            return;
        }
        if (this.selectedMode === 'products') {
            this.renderNewProductsColumnChart(data);
            return;
        }
        if (this.selectedMode === 'completed_revenue') {
            const dailyPoints = Object.entries(data.daily_breakdown || {})
                .sort(([firstDate], [secondDate]) => firstDate.localeCompare(secondDate))
                .map(([date, point]) => ({ ...point, date, label: point.date }));
            this.renderSeriesChart(
                dailyPoints,
                'revenue',
                '#10B981',
                'bar',
                'đ',
                'Doanh thu đơn hoàn thành theo ngày',
                {
                    slotWidth: 82,
                    barMaxWidth: 48,
                    barRatio: 0.62,
                    showAllLabels: true,
                    showValueLabels: true,
                    labelFormatter: (point) => point.label.slice(0, 5),
                    valueFormatter: (value) => new Intl.NumberFormat('vi-VN', {
                        notation: 'compact',
                        maximumFractionDigits: 1,
                    }).format(value),
                    valueLabelClass: 'daily-revenue-value-label',
                    xLabelClass: 'daily-revenue-x-label',
                    barClass: 'daily-revenue-bar',
                    barGradient: true,
                    dailyRevenueDetails: true,
                }
            );
            return;
        }
        if (this.selectedMode === 'users') {
            this.renderSeriesChart(this.chartData.period_stats || [], 'new_users', '#3B82F6', 'line', 'tài khoản', 'Người dùng mới theo thời gian');
            return;
        }
        if (!data.segments || data.segments.length === 0) {
            this.showEmptyState();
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

        this.renderLegend(this.chartData[this.selectedMode]);
    }

    renderLegend(data) {
        const legend = document.querySelector('.dashboard-chart-legend');
        if (!legend) return;
        legend.innerHTML = '';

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
            const unit = this.selectedMode === 'users'
                ? 'tài khoản'
                : this.selectedMode === 'phones'
                    ? 'sản phẩm'
                    : this.selectedMode === 'products'
                        ? 'sản phẩm'
                        : 'mục';
            const countText = segment.count !== undefined ? `${segment.count} ${unit}` : `${segment.value}%`;
            text.innerHTML = `<strong>${segment.label}</strong><span>${countText}</span>`;
            item.appendChild(text);
            legend.appendChild(item);
        });
    }

    showDailyRevenueTooltip(event, point) {
        let tooltip = this.container.querySelector('.daily-revenue-tooltip');
        if (!tooltip) {
            tooltip = document.createElement('div');
            tooltip.className = 'chart-tooltip daily-revenue-tooltip';
            tooltip.setAttribute('role', 'tooltip');
            tooltip.setAttribute('aria-live', 'polite');
            this.container.appendChild(tooltip);
        }

        const format = (value) => new Intl.NumberFormat('vi-VN').format(Number(value) || 0);
        const appendRow = (parent, label, value, className = '') => {
            const row = document.createElement('div');
            row.className = `daily-revenue-tooltip-row${className ? ` ${className}` : ''}`;
            const rowLabel = document.createElement('span');
            rowLabel.textContent = label;
            const rowValue = document.createElement('strong');
            rowValue.textContent = value;
            row.append(rowLabel, rowValue);
            parent.appendChild(row);
        };

        tooltip.replaceChildren();
        const heading = document.createElement('div');
        heading.className = 'chart-tooltip-header';
        heading.textContent = `Ngày ${point.label}`;
        tooltip.appendChild(heading);
        appendRow(tooltip, 'Doanh thu', `${format(point.revenue)} đ`, 'daily-revenue-tooltip-total');
        appendRow(tooltip, 'Đơn hoàn thành', format(point.orders));

        const categories = Array.isArray(point.categories) ? point.categories : [];
        if (categories.length) {
            const categoryHeading = document.createElement('div');
            categoryHeading.className = 'daily-revenue-tooltip-section';
            categoryHeading.textContent = 'Sản phẩm theo danh mục';
            tooltip.appendChild(categoryHeading);
            categories.forEach((category) => {
                appendRow(tooltip, category.label, `${format(category.quantity)} sản phẩm`);
            });
        } else {
            const empty = document.createElement('div');
            empty.className = 'daily-revenue-tooltip-empty';
            empty.textContent = 'Không có sản phẩm trong đơn hoàn thành ngày này.';
            tooltip.appendChild(empty);
        }

        tooltip.classList.add('active');
        const targetRect = event.currentTarget.getBoundingClientRect();
        const halfTooltipWidth = tooltip.offsetWidth / 2;
        const hasPointerCoordinates = event.type !== 'focus'
            && Number.isFinite(event.clientX)
            && Number.isFinite(event.clientY);
        const targetCenter = hasPointerCoordinates
            ? event.clientX
            : targetRect.left + targetRect.width / 2;
        const targetY = hasPointerCoordinates
            ? event.clientY
            : targetRect.top + targetRect.height / 2;
        const viewportWidth = document.documentElement.clientWidth;
        const left = Math.max(
            halfTooltipWidth + 8,
            Math.min(targetCenter, viewportWidth - halfTooltipWidth - 8),
        );
        const topAbove = targetY - tooltip.offsetHeight - 10;
        const preferredTop = topAbove >= 8
            ? topAbove
            : targetY + 10;
        const maxTop = Math.max(8, document.documentElement.clientHeight - tooltip.offsetHeight - 8);
        const top = Math.max(8, Math.min(preferredTop, maxTop));
        tooltip.style.left = `${left}px`;
        tooltip.style.top = `${top}px`;
    }

    showTooltip(event, segment) {
        let tooltip = this.container.querySelector('.chart-tooltip');
        if (!tooltip) {
            tooltip = document.createElement('div');
            tooltip.className = 'chart-tooltip';
            this.container.appendChild(tooltip);
        }

        const unit = this.selectedMode === 'users'
            ? 'tài khoản'
            : this.selectedMode === 'phones'
                ? 'sản phẩm'
                : this.selectedMode === 'products'
                    ? 'sản phẩm'
                    : 'mục';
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
    const title = document.getElementById('chart-mode-title');
    const subtitle = document.getElementById('chart-mode-subtitle');
    if (!title || !subtitle) return;

    if (selectedMode === 'users') {
        title.textContent = 'Người dùng';
        subtitle.textContent = 'Số tài khoản đăng ký theo thời gian đã chọn.';
    } else if (selectedMode === 'products') {
        title.textContent = 'Sản phẩm mới trong kỳ';
        subtitle.textContent = 'Phân bố sản phẩm được tạo theo danh mục trong khoảng thời gian đã chọn.';
    } else if (selectedMode === 'orders') {
        title.textContent = 'Số đơn hoàn thành';
        subtitle.textContent = 'Số đơn hoàn thành theo thời gian đã chọn.';
    } else if (selectedMode === 'phones') {
        title.textContent = 'Số sản phẩm bán';
        subtitle.textContent = 'Số lượng sản phẩm bán theo từng danh mục trong khoảng thời gian đã chọn.';
    } else if (selectedMode === 'completed_revenue') {
        title.textContent = 'Doanh thu đơn hoàn thành';
        subtitle.textContent = 'Doanh thu từng ngày trong khoảng đã chọn. Cuộn ngang để xem thêm ngày.';
    } else {
        title.textContent = 'Doanh thu';
        subtitle.textContent = 'Doanh thu đơn hoàn thành theo thời gian đã chọn.';
    }
}

function dateToDayFirst(value) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    return match ? `${match[3]}/${match[2]}/${match[1]}` : '';
}

function dateToLocalIso(date) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
}

function shiftDateByMonths(date, amount) {
    const shifted = new Date(date.getFullYear(), date.getMonth() + amount, 1);
    const lastDay = new Date(shifted.getFullYear(), shifted.getMonth() + 1, 0).getDate();
    shifted.setDate(Math.min(date.getDate(), lastDay));
    return shifted;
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
    const endDate = connectDayFirstDate(
        document.getElementById('to_date_display'),
        document.getElementById('to_date'),
        document.querySelector('[data-date-picker="to_date"]')
    );

    const timeUnitLabels = {
        day: { quick: 'Hôm nay', custom: 'Theo ngày' },
        week: { quick: '7 ngày gần nhất', custom: 'Theo tuần' },
        month: { quick: '1 tháng gần nhất', custom: 'Theo tháng' },
    };
    const updateTimeUnitLabels = (isCustom) => {
        timeUnitSelect?.querySelectorAll('option').forEach((option) => {
            option.textContent = timeUnitLabels[option.value]?.[isCustom ? 'custom' : 'quick'] || option.textContent;
        });
    };
    updateTimeUnitLabels(statsScopeInput?.value === 'custom');

    const updateDateRangeForTimeUnit = () => {
        if (!startDate || !endDate || !timeUnitSelect || !statsScopeInput) return;

        const today = new Date();
        const from = new Date(today);
        if (timeUnitSelect.value === 'week') {
            from.setDate(from.getDate() - 7);
        } else if (timeUnitSelect.value === 'month') {
            from.setTime(shiftDateByMonths(today, -1).getTime());
        }

        const fromIso = dateToLocalIso(from);
        const todayIso = dateToLocalIso(today);
        startDate.dateValue.value = fromIso;
        startDate.displayInput.value = dateToDayFirst(fromIso);
        startDate.displayInput.setAttribute('aria-invalid', 'false');
        startDate.displayInput.setCustomValidity('');
        endDate.dateValue.value = todayIso;
        endDate.displayInput.value = dateToDayFirst(todayIso);
        endDate.displayInput.setAttribute('aria-invalid', 'false');
        endDate.displayInput.setCustomValidity('');

        const statsDateInput = document.getElementById('stats_date');
        if (statsDateInput) statsDateInput.value = todayIso;
        statsScopeInput.value = 'custom';
        updateTimeUnitLabels(true);
    };

    if (dashboardForm && statsScopeInput) {
        dashboardForm.querySelectorAll('#from_date, #to_date, #from_date_display, #to_date_display').forEach((input) => {
            input.addEventListener('input', () => {
                statsScopeInput.value = 'custom';
                updateTimeUnitLabels(true);
            });
            input.addEventListener('change', () => {
                statsScopeInput.value = 'custom';
                updateTimeUnitLabels(true);
            });
        });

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
            statsScopeInput.value = 'custom';
        });
    }

    if (dashboardForm && statsScopeInput && timeUnitSelect) {
        timeUnitSelect.addEventListener('change', () => {
            updateDateRangeForTimeUnit();
        });
    }

    const chartData = parseChartData(chartContainer);
    const selectedMode = chartContainer.dataset.selectedMode || 'completed_revenue';
    const chart = new DashboardDonutChart(chartContainer, chartData, selectedMode);

    setModeButtons(selectedMode);
    document.querySelectorAll('.kpi-card[data-chart-mode]').forEach((card) => {
        card.classList.toggle('active', card.dataset.chartMode === selectedMode);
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

}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initializeDashboardChart);
} else {
    initializeDashboardChart();
}
