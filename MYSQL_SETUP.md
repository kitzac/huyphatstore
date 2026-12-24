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
