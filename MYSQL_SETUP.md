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
