(function () {
    const widget = document.getElementById('comparison-widget');
    if (!widget) return;

    const tray = widget.querySelector('.comparison-tray');
    const productsContainer = widget.querySelector('.comparison-tray-products');
    const countLabel = widget.querySelector('.comparison-count');
    const openLink = widget.querySelector('.comparison-open');
    const hideButton = widget.querySelector('.comparison-hide');
    const restoreButton = widget.querySelector('.comparison-restore');
    const restoreCount = widget.querySelector('.comparison-restore-count');
    const toast = widget.querySelector('.comparison-toast');
    const csrfInput = widget.querySelector('input[name="csrfmiddlewaretoken"]');
    let items = [];
    let isCollapsed = false;
    let toastTimer;

    function showToast(message, isError) {
        toast.textContent = message;
        toast.classList.toggle('is-error', Boolean(isError));
        toast.classList.add('is-visible');
        window.clearTimeout(toastTimer);
        toastTimer = window.setTimeout(function () {
            toast.classList.remove('is-visible');
        }, 2800);
    }

    function render() {
        const hasItems = items.length > 0;
        tray.hidden = !hasItems || isCollapsed;
        restoreButton.hidden = !hasItems || !isCollapsed;
        hideButton.setAttribute('aria-expanded', String(!isCollapsed));
        restoreButton.setAttribute('aria-expanded', String(!isCollapsed));
        restoreCount.textContent = '(' + items.length + ')';
        productsContainer.replaceChildren();

        items.forEach(function (item) {
            const card = document.createElement('div');
            card.className = 'comparison-tray-item';
            const image = document.createElement('img');
            image.alt = '';
            if (item.image) image.src = item.image;
            const name = document.createElement('span');
            name.textContent = item.name;
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'comparison-remove';
            remove.dataset.compareRemove = String(item.id);
            remove.setAttribute('aria-label', 'Xóa ' + item.name);
            remove.textContent = '×';
            card.append(image, name, remove);
            productsContainer.appendChild(card);
        });

        for (let slot = items.length; slot < 3; slot += 1) {
            const emptySlot = document.createElement('div');
            emptySlot.className = 'comparison-tray-slot';
            emptySlot.textContent = 'Thêm sản phẩm';
            productsContainer.appendChild(emptySlot);
        }

        countLabel.textContent = items.length + '/3 sản phẩm';
        openLink.setAttribute('aria-disabled', items.length < 2 ? 'true' : 'false');
        openLink.setAttribute('aria-label', items.length < 2
            ? 'Chọn ít nhất 2 sản phẩm để so sánh'
            : 'Mở bảng so sánh sản phẩm');

        document.querySelectorAll('[data-compare-add]').forEach(function (button) {
            const selected = items.some(function (item) {
                return String(item.id) === button.dataset.productId;
            });
            button.classList.toggle('is-selected', selected);
            button.querySelector('span').textContent = selected ? 'Đã chọn' : 'So sánh';
            button.disabled = !selected && items.length >= 3;
            button.title = button.disabled
                ? 'Danh sách đã đủ 3 sản phẩm. Hãy xóa một sản phẩm trước.'
                : '';
        });
    }

    function syncState() {
        return fetch(widget.dataset.stateUrl, { credentials: 'same-origin' })
            .then(function (response) {
                if (!response.ok) throw new Error('Không thể tải danh sách so sánh.');
                return response.json();
            })
            .then(function (data) {
                items = data.items || [];
                render();
            })
            .catch(function () {
                showToast('Không thể tải danh sách so sánh. Vui lòng tải lại trang.', true);
            });
    }

    function post(url, payload) {
        return fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrfInput ? csrfInput.value : ''
            },
            body: JSON.stringify(payload || {})
        }).then(function (response) {
            return response.json().then(function (data) {
                if (!response.ok || !data.success) {
                    items = data.items || items;
                    render();
                    throw new Error(data.message || 'Không thể cập nhật danh sách so sánh.');
                }
                items = data.items || [];
                render();
                return data;
            });
        });
    }

    document.addEventListener('click', function (event) {
        const addButton = event.target.closest('[data-compare-add]');
        if (addButton) {
            event.preventDefault();
            event.stopPropagation();
            if (addButton.disabled) return;
            post(widget.dataset.addUrl, { product_id: addButton.dataset.productId })
                .then(function (data) {
                    showToast(data.message, false);
                })
                .catch(function (error) {
                    showToast(error.message, true);
                });
            return;
        }

        const removeButton = event.target.closest('[data-compare-remove]');
        if (removeButton) {
            post(widget.dataset.removeUrl, { product_id: removeButton.dataset.compareRemove })
                .then(function (data) {
                    showToast(data.message, false);
                })
                .catch(function (error) {
                    showToast(error.message, true);
                });
            return;
        }

        if (event.target.closest('.comparison-clear')) {
            post(widget.dataset.clearUrl)
                .then(function (data) {
                    showToast(data.message, false);
                })
                .catch(function (error) {
                    showToast(error.message, true);
                });
        }
    });

    openLink.addEventListener('click', function (event) {
        if (items.length < 2) {
            event.preventDefault();
            showToast('Vui lòng chọn ít nhất 2 sản phẩm cùng loại.', true);
        }
    });

    hideButton.addEventListener('click', function () {
        isCollapsed = true;
        render();
        restoreButton.focus();
    });

    restoreButton.addEventListener('click', function () {
        isCollapsed = false;
        render();
        hideButton.focus();
    });

    syncState();
})();
