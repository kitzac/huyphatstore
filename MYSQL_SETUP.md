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

Checkout tạo mã QR theo số tiền và mã đơn, dùng thông tin tài khoản OCB:

- Ngân hàng: OCB
- Số tài khoản: `0016100024418008`
- Chủ tài khoản: `HUYNH GIA HUY`
- Nội dung chuyển khoản bắt đầu bằng `HUYPHATSTORE` và gồm mã đơn, ví dụ `HUYPHATSTORE 123`.

Khách quét QR bằng ứng dụng ngân hàng bất kỳ, sau đó báo đã chuyển khoản và có thể nhập mã giao dịch cùng thời gian giao dịch. Báo chuyển khoản chỉ đưa giao dịch vào mục **Chờ xác nhận thanh toán** trong admin; đơn chỉ được đánh dấu đã thanh toán sau khi cửa hàng đối soát và xác nhận.

Giao dịch chờ xác nhận sẽ tự chuyển thất bại sau 5 phút nếu cửa hàng chưa xử lý. Khách có 15 phút để bấm **Thanh toán lại** trong lịch sử đơn hàng; nếu hết thời gian mà không bắt đầu thanh toán lại, đơn sẽ bị hủy. Lần thanh toán lại cần được báo và đối soát như bình thường.

Để các mốc thời gian được xử lý kể cả khi khách không mở trang, hãy chạy lệnh `python manage.py expire_unpaid_orders` định kỳ mỗi phút bằng Windows Task Scheduler (chương trình: Python trong môi trường ảo; tham số: `manage.py expire_unpaid_orders`; thư mục bắt đầu: thư mục dự án). Trang lịch sử đơn hàng, trang thanh toán và mục admin cũng kiểm tra các hạn khi được mở. QR được tạo từ dịch vụ ảnh VietQR; tích hợp hiện tại không tự kiểm tra biến động số dư OCB.
