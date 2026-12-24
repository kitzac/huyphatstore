(function () {
    function initializeDiscountLimit() {
        const discountType = document.getElementById("id_discount_type");
        const discountValue = document.getElementById("id_discount_value");

        if (!discountType || !discountValue) {
            return;
        }

        function updatePercentageLimit() {
            if (discountType.value === "percent") {
                discountValue.max = "100";
                if (discountValue.value !== "" && Number(discountValue.value) > 100) {
                    discountValue.value = "100";
                }
            } else {
                discountValue.removeAttribute("max");
            }
        }

        discountType.addEventListener("change", updatePercentageLimit);
        discountValue.addEventListener("input", updatePercentageLimit);
        updatePercentageLimit();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initializeDiscountLimit, { once: true });
    } else {
        initializeDiscountLimit();
    }
})();
