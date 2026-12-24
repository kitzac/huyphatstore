document.addEventListener('DOMContentLoaded', () => {
    const modal = document.querySelector('[data-recommendation-modal]');
    if (!modal) return;

    const form = modal.querySelector('[data-recommendation-claim-form]');
    const productName = modal.querySelector('[data-recommendation-product]');
    const offer = modal.querySelector('[data-recommendation-offer]');
    const result = modal.querySelector('[data-recommendation-result]');
    const toast = document.querySelector('[data-recommendation-toast]');
    const toastMessage = toast.querySelector('[data-recommendation-toast-message]');
    const submitButton = form.querySelector('button[type="submit"]');
    let activeTrigger = null;
    let toastTimer = null;

    const formatMoney = (value) => `${new Intl.NumberFormat('vi-VN').format(Number(value) || 0)}đ`;

    const showSuccessToast = (message) => {
        window.clearTimeout(toastTimer);
        toastMessage.textContent = message;
        toast.hidden = false;
        toastTimer = window.setTimeout(() => {
            toast.hidden = true;
        }, 4000);
    };

    const markVoucherSaved = () => {
        if (!activeTrigger) return;

        const savedState = document.createElement('div');
        savedState.className = 'recommendation-voucher-saved';
        savedState.setAttribute('role', 'status');

        const icon = document.createElement('span');
        icon.className = 'recommendation-voucher-saved__icon';
        icon.setAttribute('aria-hidden', 'true');
        const check = document.createElement('i');
        check.className = 'fa-solid fa-circle-check';
        icon.append(check);

        const message = document.createElement('span');
        const title = document.createElement('strong');
        title.textContent = 'Voucher đã sẵn sàng';
        const instruction = document.createElement('span');
        instruction.textContent = 'Hãy sử dụng voucher của bạn';
        message.append(title, instruction);
        savedState.append(icon, message);

        activeTrigger.replaceWith(savedState);
        activeTrigger = null;
    };

    const closeModal = () => {
        modal.hidden = true;
        document.body.classList.remove('recommendation-modal-open');
        if (activeTrigger) activeTrigger.focus();
    };

    document.querySelectorAll('[data-recommendation-voucher]').forEach((trigger) => {
        trigger.addEventListener('click', () => {
            activeTrigger = trigger;
            form.dataset.claimUrl = trigger.dataset.claimUrl;
            productName.textContent = trigger.dataset.productName;

            const discount = trigger.dataset.discountType === 'fixed'
                ? `Giảm ${formatMoney(trigger.dataset.discountValue)}`
                : `Giảm ${trigger.dataset.discountValue}%`;
            const cap = trigger.dataset.discountCap
                ? `, tối đa ${formatMoney(trigger.dataset.discountCap)}`
                : '';
            const minimum = Number(trigger.dataset.minimumOrder) > 0
                ? `Đơn hàng sản phẩm cần đạt ${formatMoney(trigger.dataset.minimumOrder)}.`
                : 'Không yêu cầu giá trị đơn hàng tối thiểu.';

            offer.textContent = `${discount}${cap}. ${minimum}`;
            result.textContent = '';
            result.dataset.state = '';
            submitButton.disabled = false;
            submitButton.textContent = 'Nhận voucher';
            modal.hidden = false;
            document.body.classList.add('recommendation-modal-open');
            modal.querySelector('.recommendation-modal-close').focus();
        });
    });

    modal.querySelectorAll('[data-recommendation-close]').forEach((closeButton) => {
        closeButton.addEventListener('click', closeModal);
    });

    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && !modal.hidden) closeModal();
    });

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (!form.dataset.claimUrl) return;

        submitButton.disabled = true;
        submitButton.textContent = 'Đang nhận voucher...';
        result.textContent = '';
        result.dataset.state = '';

        try {
            const csrfToken = form.querySelector('[name="csrfmiddlewaretoken"]').value;
            const response = await fetch(form.dataset.claimUrl, {
                method: 'POST',
                headers: {
                    'Accept': 'application/json',
                    'X-CSRFToken': csrfToken,
                },
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Không thể nhận voucher lúc này.');

            const expiry = new Date(data.expires_at).toLocaleString('vi-VN');
            result.textContent = `Mã của bạn: ${data.code} — dùng trước ${expiry}.`;
            result.dataset.state = 'success';
            showSuccessToast(data.created ? 'Đã lưu voucher của bạn.' : 'Voucher đã được lưu.');
            submitButton.textContent = data.created ? 'Đã lưu voucher' : 'Voucher đã được lưu';
            markVoucherSaved();
        } catch (error) {
            result.textContent = error.message || 'Không thể kết nối để nhận voucher.';
            result.dataset.state = 'error';
            submitButton.textContent = 'Thử nhận lại';
            submitButton.disabled = false;
        }
    });
});
