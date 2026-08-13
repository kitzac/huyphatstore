document.addEventListener('DOMContentLoaded', function () {
    var categoryField = document.querySelector('select[name="category"]');
    var brandField = document.querySelector('select[name="brand"]');

    if (!categoryField || !brandField) {
        return;
    }

    var brandOptionsData = {};
    try {
        brandOptionsData = JSON.parse(brandField.getAttribute('data-brand-options') || '{}');
    } catch (e) {
        console.error('Invalid brand options JSON:', e);
    }

    function updateBrandOptions() {
        var selectedCategory = categoryField.value;
        var options = brandOptionsData[selectedCategory] || [];
        var currentValue = brandField.value;

        brandField.innerHTML = '';
        var defaultOption = document.createElement('option');
        defaultOption.value = '';
        defaultOption.textContent = '--- Chọn hãng ---';
        brandField.appendChild(defaultOption);

        options.forEach(function (brand) {
            var option = document.createElement('option');
            option.value = brand;
            option.textContent = brand;
            brandField.appendChild(option);
        });

        if (currentValue && options.indexOf(currentValue) !== -1) {
            brandField.value = currentValue;
        } else {
            brandField.value = '';
        }
    }

    categoryField.addEventListener('change', updateBrandOptions);
    updateBrandOptions();
});
