# Khởi tạo PostgreSQL cho Agent Video

Database giữ tên `agent_gen_video_animation`. Migration áp vào schema hiện hành của kết nối, mặc định thường là `public`. Dùng một tiến trình Uvicorn cho mỗi schema vì hàng đợi chạy trong tiến trình API. PostgreSQL 18.7 là phiên bản dùng để kiểm thử.

## Khởi tạo database sạch

Tạo database bằng tài khoản có quyền phù hợp nếu tên này chưa tồn tại. Cấp cho role ứng dụng quyền kết nối, tạo đối tượng trong schema và sử dụng các đối tượng được tạo.

```bash
createdb agent_gen_video_animation
python -m pip install -r requirements.txt
```

Đặt biến môi trường hoặc cấu hình trong `.env` cục bộ. Dùng URL của role ứng dụng và mã hóa theo URI các ký tự đặc biệt trong thông tin đăng nhập.

```dotenv
AGENT_DATABASE_URL=postgresql://TEN:MAT_KHAU@MAY_CHU:5432/agent_gen_video_animation
```

```bash
python -m backend.database inspect
python -m backend.database init
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8001
```

`init` áp migration theo checksum và có thể chạy lại. Startup cũng áp cùng migration. `GET /api/health` trả `storage: postgres` khi đã cấu hình PostgreSQL. Bỏ `AGENT_DATABASE_URL` để dùng chế độ file. Hai chế độ đọc lịch sử riêng; việc đổi chế độ không có bước nhập job, preview hay ảnh tải lên cũ. File và catalog hiện có vẫn ở trên đĩa.

## Dùng schema khởi tạo đã gộp

Database mới dùng [schema khởi tạo 10 bảng](../backend/migrations/video/0001_video_schema.sql). Database đã áp đủ bốn migration video cũ với checksum khớp có thể khởi động trực tiếp bằng bản hiện tại. Backend dùng ledger cũ để xác nhận schema và giữ nguyên các mốc đã ghi.

Nếu database mới áp một phần chuỗi migration cũ, dừng API và chạy `python -m backend.database init` từ bản `4958968` để hoàn tất chuỗi đó trước khi chạy bản hiện tại. Sao lưu PostgreSQL và storage trước khi chạy phần migration còn thiếu.

## Thay bộ 16 bảng cũ trong database hiện tại

1. Dừng tiến trình ghi vào schema. Chạy `python -m backend.database inspect` bằng URL của database đích. Kiểm tra tên database, schema, tên bảng, cột, số dòng và các phụ thuộc. Báo cáo chỉ chứa metadata và số dòng, cùng mã xác nhận của lần kiểm kê.
2. Sau khi chủ dữ liệu xác nhận thay đúng bộ bảng trong báo cáo, chạy lệnh bên dưới. Cần `pg_dump` và `pg_restore` có phiên bản tương thích với máy chủ, cùng quyền đọc các đối tượng cần sao lưu.
3. Lệnh kiểm tra lại mã xác nhận, giữ khóa ghi trên các bảng cũ, tạo bản sao custom-format và kiểm tra danh mục lưu trữ bằng `pg_restore --list`. Sau đó lệnh thay đúng các bảng đã nhận diện và view đi kèm trong một giao dịch dùng `RESTRICT`. Nếu schema khác mẫu 16 bảng hoặc còn phụ thuộc bên ngoài, tiếp tục kiểm kê trước khi thay. Bản sao lưu còn dùng được khi giao dịch thay thế rollback.

```bash
python -m backend.database replace-legacy \
  --confirm MA_KIEM_KE_DA_DUOC_XAC_NHAN \
  --backup-file /duong/dan/an-toan/agent_gen_video_animation-truoc-khi-thay.dump
```

Lệnh yêu cầu một đường dẫn sao lưu mới. Kiểm tra khả năng phục hồi bản sao trên database thử nghiệm bằng `pg_restore`. Khi sao lưu môi trường đang chạy mới, giữ cả PostgreSQL và thư mục lưu media cùng một mốc nhất quán. Xem [thiết kế](database/THIET-KE.md) để biết các thư mục cần giữ.

## Người dùng và provider

- Một người dùng cục bộ sử dụng `VIDEO_USER_ID` nếu đặt, mặc định là `local`. Worker lấy cấu hình AI máy chủ qua các biến `CODEX_*` và `IMAGE_*`.
- Để chạy nhiều user, cấu hình `AGENT_SERVICE_TOKEN` dài ít nhất 32 ký tự và `AGENT_KEY_SECRET` là 64 ký tự hex ngẫu nhiên. Có thể tạo từng giá trị bằng `python -c "import secrets; print(secrets.token_hex(32))"`. Gateway xác thực người dùng rồi thêm `X-Service-Token` và `X-User-Id` trên yêu cầu backend. Giữ service token ở gateway và giữ khóa mã hóa để giải mã lại các cấu hình đã lưu.
- `POST /api/provider-configs` nhận `name`, `model`, `apiKey`, `endpointId`, `isDefault` và `agentId` tùy chọn. Các phạm vi agent là `video`, `style`, `character`, hoặc bỏ trống để dùng chung cho chính user đó. Hệ thống ưu tiên cấu hình mặc định của agent, sau đó cấu hình mặc định chung của user. `endpointId=default` dùng `CODEX_API_URL`. Các endpoint được phép khác cấu hình qua `VIDEO_AI_ENDPOINTS` theo dạng `id=url,id2=url2`.
- `GET /api/provider-configs` chỉ trả metadata và bốn ký tự cuối của key. `DELETE /api/provider-configs/<id>` thu hồi key đã mã hóa và giữ định danh phục vụ lịch sử usage.
- `VIDEO_STORAGE_DIR` đặt gốc lưu media, mặc định là `storage/`. Giữ quyền truy cập theo user và cấu hình đường dẫn nhất quán giữa các lần chạy. API dùng PostgreSQL để xác định kết quả đã công bố, sau đó xác minh file dưới đúng thư mục của user.

## Kiểm thử

```bash
python docs/database/make_erd.py
AGENT_TEST_DATABASE_URL='postgresql://...' python -m unittest backend.test_database -v
AGENT_TEST_DATABASE_URL='postgresql://...' AGENT_TEST_REAL_RENDER=1 python -m unittest \
  backend.test_database.DatabaseTests.test_real_video_render_and_restart -v
psql "$AGENT_TEST_DATABASE_URL" -X -v ON_ERROR_STOP=1 -f docs/database/schema_test.sql
```

Bộ test tạo schema tạm trên database thử nghiệm. Test render dùng Node, Motion Canvas, Chrome, HyperFrames và FFmpeg/ffprobe. API AI và mẫu sóng thoại được giả lập cục bộ. Các file `schema.sql` và `ERD.drawio` được sinh từ bộ migration chạy thực tế.
