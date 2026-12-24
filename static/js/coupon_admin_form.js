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

    function initializeRecommendationProduct() {
        const recommendationToggle = document.getElementById("id_is_recommendation_voucher");
        const recommendationSection = document.querySelector(
            "#content-main .coupon-section--recommendation"
        );
        const recommendationHeading = recommendationSection?.querySelector(":scope > h2");
        const recommendationRow = recommendationSection?.querySelector(
            ":scope > .field-is_recommendation_voucher"
        );
        const productRow = recommendationSection?.querySelector(
            ":scope > .field-recommendation_product"
        );

        if (
            !recommendationToggle ||
            !recommendationHeading ||
            !recommendationRow ||
            !productRow
        ) {
            return;
        }

        const checkboxRow = recommendationToggle.closest(".flex-container");
        const checkboxLabel = checkboxRow?.querySelector(
            `label[for="${recommendationToggle.id}"]`
        );
        if (!checkboxRow || !checkboxLabel) {
            return;
        }

        const toggle = document.createElement("span");
        toggle.className = "coupon-recommendation-toggle";
        toggle.append(recommendationToggle, checkboxLabel);
        recommendationHeading.replaceChildren(toggle);
        recommendationRow.hidden = true;

        function updateProductVisibility() {
            productRow.hidden = !recommendationToggle.checked;
        }

        recommendationToggle.addEventListener("change", updateProductVisibility);
        updateProductVisibility();
    }

    function initializeCouponForm() {
        initializeDiscountLimit();
        initializeRecommendationProduct();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initializeCouponForm, { once: true });
    } else {
        initializeCouponForm();
    }
})();
