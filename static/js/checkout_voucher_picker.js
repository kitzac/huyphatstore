(() => {
    const dialog = document.getElementById("checkout-voucher-picker");
    const trigger = document.getElementById("checkout-voucher-picker-trigger");
    const triggerLabel = document.getElementById("checkout-voucher-picker-label");
    const selectionStatus = document.getElementById("checkout-voucher-selection-status");
    const couponInput = document.getElementById("coupon_code");
    const couponMode = document.querySelector('input[name="benefit_mode"][value="coupon"]');

    if (!dialog || !trigger || !triggerLabel || !couponInput || !couponMode) {
        return;
    }

    const closeButton = dialog.querySelector(".checkout-voucher-picker__close");

    const updateTriggerState = () => {
        trigger.disabled = !couponMode.checked;
    };

    trigger.addEventListener("click", () => {
        if (typeof dialog.showModal === "function") {
            dialog.showModal();
        }
    });

    closeButton.addEventListener("click", () => dialog.close());
    dialog.addEventListener("click", event => {
        if (event.target === dialog) {
            dialog.close();
        }
    });

    dialog.addEventListener("click", event => {
        const selectButton = event.target.closest("[data-coupon-code]");
        if (!selectButton) {
            return;
        }

        const code = selectButton.dataset.couponCode;
        couponMode.checked = true;
        couponMode.dispatchEvent(new Event("change", { bubbles: true }));
        couponInput.value = code;
        couponInput.dispatchEvent(new Event("input", { bubbles: true }));
        couponInput.dispatchEvent(new Event("change", { bubbles: true }));
        triggerLabel.textContent = `Đã chọn: ${code}`;
        if (selectionStatus) {
            selectionStatus.textContent = "Voucher sẽ được kiểm tra và áp dụng vào đơn hàng.";
        }
        dialog.close();
    });

    couponMode.addEventListener("change", () => {
        updateTriggerState();
        if (!couponMode.checked) {
            triggerLabel.textContent = "Chọn voucher của tôi";
            if (selectionStatus) {
                selectionStatus.textContent = "";
            }
        }
    });
    couponInput.addEventListener("input", () => {
        if (couponInput.value.trim().toUpperCase() === triggerLabel.textContent.replace("Đã chọn: ", "")) {
            return;
        }
        triggerLabel.textContent = "Chọn voucher của tôi";
        if (selectionStatus) {
            selectionStatus.textContent = "";
        }
    });
    updateTriggerState();
})();
