# Database dùng chung và nhiều user

Agent video dùng cùng bộ bảng với các agent khác (`backend/migrations/0001_shared.sql`).
Có ba cách chạy:

| Cách chạy | Biến cần đặt | Trạng thái tác vụ | Key AI |
|---|---|---|---|
| Như cũ | Không | `storage/**/job.json` | `.env` |
| Một người, có Postgres | `AGENT_DATABASE_URL` | Postgres | `.env` |
| Nhiều user | Thêm `AGENT_SERVICE_TOKEN`, `AGENT_KEY_SECRET` | Postgres | Riêng từng user |

## Cài đặt

1. Tạo database **mới**. Không dùng lại database đang chứa bảng của ứng dụng khác; chương trình sẽ từ chối.

   ```sql
   CREATE DATABASE agent_platform;
   ```

2. Thêm vào `.env`:

   ```dotenv
   AGENT_DATABASE_URL=postgresql://TEN:MAT_KHAU@DIA_CHI:5432/agent_platform
   AGENT_SERVICE_TOKEN=
   AGENT_KEY_SECRET=
   ```

   Tạo mỗi giá trị bí mật bằng một lần chạy riêng:

   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

   Giữ kỹ `AGENT_KEY_SECRET`. Mất hoặc đổi giá trị này thì mọi user phải nhập lại key.

3. Cài thư viện rồi chạy như bình thường. Bảng được tạo tự động ở lần chạy đầu.

   ```bash
   python -m pip install -r requirements.txt
   python -m uvicorn backend.app:app --host 127.0.0.1 --port 8001
   ```

`GET /api/health` trả `"storage": "postgres"` khi đã dùng database.

Biến tùy chọn:

| Biến | Ý nghĩa |
|---|---|
| `VIDEO_USER_ID` | `user_id` sở hữu dữ liệu nằm ngay trong `storage/`. Mặc định là `local`. Đặt **trước** lần chạy đầu với database |
| `VIDEO_MAX_WORKERS` | Số tác vụ cùng loại chạy một lúc, tính chung mọi user. Mặc định 1. Mỗi user vẫn chỉ chạy một tác vụ mỗi loại |
| `VIDEO_AI_ENDPOINTS` | Các địa chỉ AI khác user được chọn, dạng `ten=http://.../generate`, cách nhau bằng dấu phẩy |

## Hệ thống lớn gọi agent

Khi có `AGENT_SERVICE_TOKEN`, mọi API trừ `/api/health` cần hai header:

```http
X-Service-Token: <AGENT_SERVICE_TOKEN>
X-User-Id: <user_id của hệ thống lớn>
```

Backend của hệ thống lớn kiểm tra đăng nhập rồi tự thêm hai header này. Không đưa service token xuống trình duyệt:
ai có token đều gọi được dưới tên bất kỳ user nào. Giao diện web có sẵn của project không gửi hai header này,
nên ở cách chạy nhiều user phải đi qua backend của hệ thống lớn.

Mỗi user có thư mục, dự án, tác vụ và thư viện nhân vật riêng. User khác gọi đúng ID cũng nhận 404.

## Provider và key của user

```http
POST /api/provider-configs
{"name": "Key của tôi", "model": "ten-model", "apiKey": "...", "endpointId": "default", "isDefault": true}
```

- `GET /api/provider-configs` liệt kê, `DELETE /api/provider-configs/<id>` xóa key.
- Key được mã hóa trước khi lưu. API chỉ trả bốn ký tự cuối.
- Thứ tự chọn: cấu hình gắn với dự án (`projects.provider_config_id`, hiện chưa có API để đặt), cấu hình mặc định,
  rồi cấu hình mới nhất của chính user đó.
- User chưa có key thì tác vụ báo lỗi. Agent không dùng key trong `.env` hay key của user khác.
- `endpointId=default` là `CODEX_API_URL`. Máy chủ AI ở địa chỉ này phải chấp nhận key của từng user.

## Dữ liệu nằm ở đâu

| Dữ liệu | Nơi lưu |
|---|---|
| Trạng thái tác vụ, lịch sử trạng thái | `jobs`, `job_events` |
| Kịch bản, từng cảnh, bản xem trước, MP4: mọi phiên bản | `versions`; bản đang chọn ở `selections` |
| JSON phân loại và nghiên cứu nội dung | `versions`, `step_key = 'analysis'` |
| Chat sửa kịch bản, sửa cảnh, tạo phong cách | `messages` |
| Token đã dùng | `usage` |
| HTML, PNG, âm thanh, MP4 | Đĩa; bảng `files` giữ đường dẫn |
| Tác vụ và chat tạo nhân vật, danh mục phong cách | Vẫn là file. Danh mục phong cách dùng chung cho mọi user |
| Bản nháp đang gõ trên web | Trình duyệt |

Trong cùng dự án, nội dung, model và prompt không đổi thì bước phân loại và nghiên cứu lấy lại JSON đã lưu, không gọi AI.

## Dữ liệu cũ

Lần chạy đầu, các `job.json` trong `storage/` được nhập vào database cho `VIDEO_USER_ID`. File cũ giữ nguyên,
lần sau không nhập trùng. Từ đó chương trình ghi vào Postgres, nên bỏ `AGENT_DATABASE_URL` thì chỉ thấy lại
dữ liệu có trước lúc chuyển. Sao lưu cần cả database và thư mục `storage/`.

## Giới hạn hiện tại

- Một database chỉ chạy một tiến trình API video. Tiến trình thứ hai sẽ bị từ chối.
- Máy chủ dừng giữa chừng thì tác vụ đang chạy bị báo lỗi, phải bấm chạy lại. Kết quả các bước đã xong vẫn còn.

## Kiểm thử

```bash
AGENT_TEST_DATABASE_URL=postgresql://... python -m unittest backend.test_database
```

Mỗi test tạo một schema tạm rồi xóa. Chỉ trỏ tới database thử nghiệm.
