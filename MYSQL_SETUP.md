# Hướng Dẫn Chuyển Đổi Sang MySQL

## Các Bước Thực Hiện:

### 1. Cài Đặt Gói Yêu Cầu
```bash
pip install -r requirements.txt
```

### 2. Cấu Hình MySQL
Mở MySQL Command Line hoặc MySQL Workbench và chạy lệnh:
```sql
CREATE DATABASE huyphatstore CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

### 3. Cập Nhật Mật Khẩu MySQL (settings.py)
Mở file `huyphatstore/settings.py` và cập nhật:
```python
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': 'huyphatstore',
        'USER': 'root',
        'PASSWORD': 'your_password',  # ← Thay đổi mật khẩu MySQL của bạn
        'HOST': 'localhost',
        'PORT': '3306',
    }
}
```

### 4. Chạy Migrations
```bash
python manage.py migrate
```

### 5. Kiểm Tra Kết Nối
```bash
python manage.py check
```

### 6. Chạy Server
```bash
python manage.py runserver
```

## Lưu Ý:
- Đảm bảo MySQL Server đang chạy trước khi thực hiện migrate
- Thay đổi mật khẩu `your_password` thành mật khẩu MySQL của bạn
- Nếu gặp lỗi charset, đảm bảo database được tạo với `utf8mb4` encoding

## Thanh Toán Chuyển Khoản Qua VietQR

Checkout tạo QR compact riêng cho từng đơn từ VietQR, tự điền số tiền và nội dung chuyển khoản:

- Ngân hàng: OCB
- Số tài khoản: `SEPKITZAC123`
- Chủ tài khoản: `HUYNH GIA HUY`
- Nội dung chuyển khoản bắt đầu bằng `CKDHHUYPHATSTORE` và gồm mã đơn, ví dụ `CKDHHUYPHATSTORE 123`.

QR sử dụng tài khoản OCB ở trên và tự điền số tiền đơn hàng cùng nội dung `CKDHHUYPHATSTORE <mã đơn>`. Khi SePay gửi webhook giao dịch tiền vào, website kiểm tra mã đơn trong nội dung chuyển khoản, số tiền và trạng thái đơn trước khi tự đánh dấu đã thanh toán. Trang thanh toán tự cập nhật trạng thái sau khi server xác nhận.

Để chạy theo mô hình SePay → PHP/MySQL trên x10 → Django lấy giao dịch:

1. Kết nối tài khoản ngân hàng nhận tiền với SePay và tạo webhook sự kiện **Tiền vào**. URL nhận webhook của SePay là `https://huyphatstore.x10.mx/sepay_bridge/webhook.php` (không phải `pull.php`), định dạng JSON và xác thực API Key. Nếu đang lọc theo mã thanh toán, cấu hình mã mới `CKDHHUYPHATSTORE`.
2. Trong `config.php` trên x10, cấu hình thông tin MySQL, `$SEPAY_API_KEY` trùng với API Key trong SePay và `$BRIDGE_TOKEN` là một token ngẫu nhiên mạnh. Không dùng chung hai khóa này.
3. Trong `.env` trên máy chạy Django, đặt các giá trị sau; `SEPAY_BRIDGE_TOKEN` phải giống `$BRIDGE_TOKEN` trong `config.php`:

   ```dotenv
   SEPAY_BRIDGE_PULL_URL=https://huyphatstore.x10.mx/sepay_bridge/pull.php
   SEPAY_BRIDGE_ACK_URL=https://huyphatstore.x10.mx/sepay_bridge/acknowledge.php
   SEPAY_BRIDGE_TOKEN=đặt-cùng-token-ngẫu-nhiên-với-config-php
   SEPAY_BRIDGE_POLL_INTERVAL=5
   ```

   Nếu `pull.php` hoặc `acknowledge.php` trả HTTP 401, hãy tải `sepay_bridge/bridge_auth.php`, `sepay_bridge/pull.php` và `sepay_bridge/acknowledge.php` lên cùng thư mục `public_html/sepay_bridge/` trên x10, giữ nguyên `config.php`, rồi thử lại. Django gửi token qua cả `Authorization` và `X-Bridge-Token`; endpoint nhận qua `HTTP_AUTHORIZATION`, `REDIRECT_HTTP_AUTHORIZATION`, `HTTP_X_BRIDGE_TOKEN` hoặc `getallheaders()`. Không ghi token ra log.

4. Chạy `.\.venv\Scripts\python.exe manage.py runserver` hoặc `.\.venv\Scripts\python.exe run_store.py` để tự khởi động Django cùng poller; không cần mở terminal thứ hai. Lệnh sẽ hỏi `pull.php` mỗi 5 giây. `SEPAY_BRIDGE_TOKEN` phải được đặt trong `.env` và khớp với `$BRIDGE_TOKEN` trên x10; nếu thiếu, poller sẽ báo lỗi và server không khởi động để tránh tạo cảm giác tự động xác nhận trong khi chưa kết nối. Nhấn Ctrl+C để dừng cả hai. Mặc định server chạy tại `127.0.0.1:8000`; với `manage.py runserver`, có thể truyền địa chỉ theo cú pháp Django. Server không tự reload khi sửa code, nên cần khởi động lại. Máy tính phải bật và có Internet. Nếu Django xác nhận giao dịch nhưng việc ack lỗi, lần polling sau sẽ nhận diện giao dịch trùng, không tạo thanh toán lần hai, rồi thử ack lại.
5. SePay chỉ hỗ trợ webhook cho các loại tài khoản/giao dịch được dịch vụ hỗ trợ. Hãy dùng chức năng gửi thử của SePay và kiểm tra log webhook, sau đó xác nhận giao dịch thử nhỏ trước khi sử dụng thật.

PHP bridge chỉ lưu giao dịch tiền vào từ webhook đã xác thực. Django kiểm tra nội dung `CKDHHUYPHATSTORE <mã đơn>`, số tiền chính xác và trạng thái đơn trước khi đánh dấu đã thanh toán. Giao dịch sai số tiền, không khớp mã đơn, đơn đã hủy hoặc đã thanh toán sẽ không được xác nhận tự động. Các endpoint `pull.php` và `acknowledge.php` chỉ dành cho Django; không nhập chúng làm URL webhook trong SePay.

Trang khách không còn nút báo đã chuyển khoản; hệ thống chỉ đánh dấu đã thanh toán sau khi Django lấy được giao dịch từ bridge và xác minh nội dung, số tiền. Nếu bridge mất kết nối, đơn sẽ vẫn chờ thanh toán; quản trị viên có thể đối soát dự phòng. Để các mốc hết hạn đơn được xử lý cả khi khách không mở trang, hãy chạy `python manage.py expire_unpaid_orders` định kỳ mỗi phút bằng Windows Task Scheduler. QR được tạo từ dịch vụ ảnh VietQR; webhook giao dịch được cung cấp riêng bởi SePay.

## Quản Lý Tồn Kho

Chạy migration để tạo các trường tồn kho và bảng lịch sử biến động:

```bash
python manage.py migrate
```

Sản phẩm mới bắt đầu với tồn kho bằng 0. Quản trị viên cập nhật số lượng tại **Admin → Quản lý tồn kho**; nhập số dương để nhận hàng, số âm để ghi giảm hoặc kiểm kê. Mỗi thay đổi lưu người thực hiện, lý do, số lượng thay đổi và tồn sau giao dịch. Có thể đặt ngưỡng cảnh báo sắp hết trong trang chỉnh sửa sản phẩm.

Khi khách đặt hàng, hệ thống khóa các sản phẩm theo thứ tự ID, kiểm tra lại tồn kho và giá từ cơ sở dữ liệu, rồi giữ hàng và ghi nhật ký trong cùng một giao dịch. Đơn bị hủy do hết thời gian thanh toán sẽ hoàn tồn đúng một lần. Đơn giao xong giữ nguyên số lượng đã xuất. Khách không thể thêm vượt tồn kho hoặc hoàn tất checkout khi giỏ hàng không đủ số lượng.

Sau khi cập nhật tồn kho, kiểm tra cảnh báo **Sắp hết hàng** và **Đã hết hàng** trên dashboard/trang quản lý tồn. Khi nâng cấp cơ sở dữ liệu đang có sản phẩm, tồn kho ban đầu mặc định bằng 0; cần nhập số lượng thực tế trước khi mở bán.

## Ảnh và Video Trong Đánh Giá

Khách đã nhận sản phẩm có thể đính kèm tối đa 5 ảnh JPG/PNG/WebP (5 MB mỗi ảnh) và 1 video MP4/WebM (25 MB) cùng nội dung đánh giá. Tệp được lưu dưới `media/reviews/`; chạy `python manage.py migrate` để tạo bảng liên kết media đánh giá. Khi triển khai trên máy khác, cần giữ thư mục media bền vững và cấu hình máy chủ phục vụ các tệp này.
