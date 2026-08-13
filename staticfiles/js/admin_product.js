/**
 * Real-time price calculation for Product admin
 * Automatically updates selling price when original_price or discount_percent changes
 */

document.addEventListener('DOMContentLoaded', function() {
    const originalPriceInput = document.querySelector('input[name="original_price"]');
    const discountInput = document.querySelector('input[name="discount_percent"]');
    const priceInput = document.querySelector('input[name="price"]');
    
    // Create a preview element
    let previewElement = document.createElement('div');
    previewElement.id = 'price-preview';
    previewElement.style.cssText = `
        margin-top: 8px;
        padding: 12px;
        background-color: #f0f8ff;
        border-left: 4px solid #2196F3;
        border-radius: 4px;
        font-size: 14px;
        display: none;
    `;
    
    // Insert preview after price field
    if (priceInput && priceInput.parentElement) {
        priceInput.parentElement.appendChild(previewElement);
    }
    
    /**
     * Calculate and display price preview
     */
    function updatePricePreview() {
        if (!originalPriceInput || !discountInput) {
            previewElement.style.display = 'none';
            return;
        }
        
        const originalPrice = parseFloat(originalPriceInput.value) || 0;
        const discount = parseFloat(discountInput.value) || 0;
        
        if (originalPrice <= 0) {
            previewElement.style.display = 'none';
            return;
        }
        
        // Calculate selling price: price = original_price * (100 - discount) / 100
        const calculatedPrice = Math.floor(originalPrice * (100 - discount) / 100);
        
        // Format currency
        const formatCurrency = (value) => {
            return value.toLocaleString('vi-VN') + 'đ';
        };
        
        // Calculate discount amount
        const discountAmount = originalPrice - calculatedPrice;
        
        // Update preview
        previewElement.innerHTML = `
            <strong>💡 Dự kiến giá bán:</strong><br>
            <span style="color: #d32f2f; font-size: 16px; font-weight: bold;">
                ${formatCurrency(calculatedPrice)}
            </span>
            <br>
            <small style="color: #666;">
                Giá gốc: ${formatCurrency(originalPrice)} | 
                Giảm: ${discount}% (${formatCurrency(discountAmount)})
            </small>
        `;
        previewElement.style.display = 'block';
        
        // Auto-update price field
        priceInput.value = calculatedPrice;
    }
    
    // Listen for changes
    if (originalPriceInput) {
        originalPriceInput.addEventListener('input', updatePricePreview);
        originalPriceInput.addEventListener('change', updatePricePreview);
    }
    
    if (discountInput) {
        discountInput.addEventListener('input', updatePricePreview);
        discountInput.addEventListener('change', updatePricePreview);
    }
    
    // Initial calculation on page load
    updatePricePreview();
});
