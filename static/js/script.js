// Notification function for global use
function showNotification(message, type = 'success') {
    const notifEl = document.getElementById('notification');
    if (!notifEl) return;
    
    notifEl.textContent = message;
    notifEl.className = 'notification ' + (type === 'error' ? 'error' : '');
    notifEl.style.display = 'block';
    
    setTimeout(() => {
        notifEl.style.display = 'none';
    }, 3000);
}

document.addEventListener('click', async function(event) {
    if (!(event.target instanceof Element)) return;

    const button = event.target.closest('[data-add-to-cart]');
    if (!button || button.disabled) return;

    event.preventDefault();
    event.stopPropagation();

    const csrfToken = document.cookie
        .split('; ')
        .find(cookie => cookie.startsWith('csrftoken='))
        ?.split('=')[1];

    if (!csrfToken) {
        showNotification('Không thể xác thực yêu cầu. Vui lòng tải lại trang và thử lại.', 'error');
        return;
    }

    button.disabled = true;
    try {
        const response = await fetch(button.dataset.addToCartUrl, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': decodeURIComponent(csrfToken)
            },
            body: JSON.stringify({
                product_id: button.dataset.addToCart,
                quantity: 1
            })
        });
        const data = await response.json();

        if (!response.ok || !data.success) {
            showNotification(data.message || 'Không thể thêm sản phẩm vào giỏ hàng.', 'error');
            if (data.redirect_url) {
                window.location.href = data.redirect_url;
            }
            return;
        }

        showNotification(data.message, 'success');
        const cartCount = document.getElementById('cart-count');
        if (cartCount && Number.isFinite(data.cart_count)) {
            cartCount.textContent = data.cart_count;
        }
    } catch (error) {
        console.error('Unable to add product to cart:', error);
        showNotification('Có lỗi khi thêm sản phẩm vào giỏ hàng. Vui lòng thử lại.', 'error');
    } finally {
        button.disabled = false;
    }
});

// Address form functionality removed
// slide---------------------------------------------------------------
let imgNumber = []
let imgContainer = null
let dotWrap = null

let index = 0
let autoSlide
let userPaused = false

function initSlider(){
  imgNumber = document.querySelectorAll('.slide-content-left-top a')
  imgContainer = document.querySelector('.slide-content-left-top')
  dotWrap = document.querySelector('.slide-content-left-bottom')
  console.debug('initSlider start', {imgCount: imgNumber.length, imgContainerExists: !!imgContainer, dotWrapExists: !!dotWrap})
  if(!dotWrap){
    const leftCol = document.querySelector('.slide-content-left')
    if(leftCol){
      dotWrap = document.createElement('ul')
      dotWrap.className = 'slide-content-left-bottom'
      leftCol.appendChild(dotWrap)
      console.debug('Created fallback dotWrap')
    }
  }
  if(!imgContainer || imgNumber.length === 0 || !dotWrap){
    console.warn('Slider initialization aborted: missing DOM elements', {imgContainer: !!imgContainer, imgCount: imgNumber.length, dotWrap: !!dotWrap})
    return
  }

  imgContainer.style.width = '100%'
  imgContainer.style.display = 'flex'
  imgNumber.forEach(slide => {
    slide.style.flex = '0 0 100%'
    slide.style.maxWidth = '100%'
    slide.style.display = 'block'
  })

  let dots = Array.from(dotWrap.querySelectorAll('li'))
  if (dots.length !== imgNumber.length) {
    dotWrap.innerHTML = ''
    imgNumber.forEach((_, i) => {
      const li = document.createElement('li')
      li.textContent = `tieu de ${i+1}`
      dotWrap.appendChild(li)
    })
    dots = Array.from(dotWrap.querySelectorAll('li'))
  }

  dots.forEach((dot, i) => {
    dot.classList.toggle('active', i === 0)
    dot.addEventListener('click', () => {
      index = i
      slider(index)
      pauseAuto()
    })
  })

  const btnRight = document.querySelector('.fa-chevron-right')
  const btnLeft = document.querySelector('.fa-chevron-left')
  btnRight?.addEventListener('click', () => {
    index++
    if(index >= imgNumber.length) index = 0
    slider(index)
    pauseAuto()
  })
  btnLeft?.addEventListener('click', () => {
    index--
    if(index < 0) index = imgNumber.length - 1
    slider(index)
    pauseAuto()
  })

  startAuto()
  console.debug('initSlider done')
}

function slider(i){
  const shiftPercent = i * 100
  imgContainer.style.transform = `translateX(-${shiftPercent}%)`
  console.debug('slider -> i, shiftPercent, containerWidth, slideCount', i, shiftPercent, imgContainer.clientWidth, imgNumber.length)
  document.querySelector('.slide-content-left-bottom li.active')?.classList.remove('active')
  const dots = document.querySelectorAll('.slide-content-left-bottom li')
  if(dots[i]) dots[i].classList.add('active')
}

function startAuto(){
  if(userPaused) return
  clearInterval(autoSlide)
  autoSlide = setInterval(()=>{
    index++
    if(index >= imgNumber.length) index = 0
    slider(index)
  }, 4000)
}

function resetAuto(){
  if(!userPaused) startAuto()
}

function pauseAuto(){
  console.debug('pauseAuto called, stopping autoplay')
  userPaused = true
  clearInterval(autoSlide)
}

window.addEventListener('load', initSlider)
//slide product-------------------------------------------------
const rightbtntwo=document.querySelector('.fa-chevron-right-two')
const leftbtntwo=document.querySelector('.fa-chevron-left-two')
const imgnumbertwo=document.querySelectorAll('.slide-product-one-content-items')
let productIndex = 0
//console.log(imgnumbertwo.length)
rightbtntwo?.addEventListener("click",function(){
  productIndex = productIndex + 1
  if(productIndex > imgnumbertwo.length - 1){
    productIndex = 0
  }
  document.querySelector('.slide-product-one-content-items-content').style.right = productIndex * 100 + "%"
})
leftbtntwo?.addEventListener("click",function(){
  productIndex = productIndex - 1
  if(productIndex < 0){
    productIndex = imgnumbertwo.length - 1
  }
  document.querySelector('.slide-product-one-content-items-content').style.right = productIndex * 100 + "%"
})

// Carousel cho "San SALE moi ngay" được chuyển đổi thành static grid - không cần JS






//distric--------------------------------------------------
const provinceSelect = document.getElementById('province');
const districtSelect = document.getElementById('district');
const wardSelect = document.getElementById('ward');

if (provinceSelect && districtSelect && wardSelect) {
  // Load danh sách Tỉnh/Thành phố
  fetch('https://provinces.open-api.vn/api/p/')
    .then(res => res.json())
    .then(data => {
      data.forEach(province => {
        const opt = document.createElement('option');
        opt.value = province.code;
        opt.textContent = province.name;
        provinceSelect.appendChild(opt);
      });
    });

  provinceSelect.addEventListener('change', () => {
    const provinceCode = provinceSelect.value;
    districtSelect.innerHTML = '<option value="">-- Chọn quận/huyện --</option>';
    wardSelect.innerHTML = '<option value="">-- Chọn phường/xã --</option>';

    if (!provinceCode) return;

    fetch(`https://provinces.open-api.vn/api/p/${provinceCode}?depth=2`)
      .then(res => res.json())
      .then(data => {
        data.districts.forEach(district => {
          const opt = document.createElement('option');
          opt.value = district.code;
          opt.textContent = district.name;
          districtSelect.appendChild(opt);
        });
      });
  });

  districtSelect.addEventListener('change', () => {
    const districtCode = districtSelect.value;
    wardSelect.innerHTML = '<option value="">-- Chọn phường/xã --</option>';

    if (!districtCode) return;

    fetch(`https://provinces.open-api.vn/api/d/${districtCode}?depth=2`)
      .then(res => res.json())
      .then(data => {
        data.wards.forEach(ward => {
          const opt = document.createElement('option');
          opt.value = ward.code;
          opt.textContent = ward.name;
          wardSelect.appendChild(opt);
        });
      });
  });
}
