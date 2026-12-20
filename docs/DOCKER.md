# Chạy backend bằng Docker

Dùng Docker ở chế độ Linux containers và Docker Compose v2. Image chạy FastAPI, Motion Canvas, Chromium, HyperFrames, FFmpeg và VieNeu trên CPU. Backend phục vụ API, Swagger và tài nguyên media do API tạo.

## Khởi động

Nếu chưa có `.env.docker`, sao chép cấu hình mẫu từ thư mục gốc. Dùng `Copy-Item` trên PowerShell hoặc `cp` trên Bash.

```powershell
Copy-Item .env.docker.example .env.docker
```

Nếu dùng mật khẩu từ mẫu, đổi `POSTGRES_PASSWORD` trong `.env.docker` trước khi khởi động. Dùng ký tự an toàn cho URL như chữ cái, chữ số, `-` và `_` để Compose ghép URL mặc định. Điền biến `CODEX_*` và `IMAGE_*` nếu cần tạo nội dung bằng provider thật. VieNeu tải model vào cache ở lần tổng hợp giọng nói đầu tiên.

```sh
docker compose --env-file .env.docker up -d --build --wait
docker compose --env-file .env.docker ps
```

Mở [Swagger trên cổng 8001](http://127.0.0.1:8001/docs). `GET /api/health` trả `ready: true` khi các công cụ render có mặt và `storage: postgres` với cấu hình mặc định. PostgreSQL nằm trên mạng nội bộ của Compose. Giữ một container backend cho mỗi schema vì các worker xử lý hàng đợi trong tiến trình API.

Để dùng PostgreSQL bên ngoài, đặt `AGENT_DATABASE_URL` với URL kết nối từ bên trong container. Dùng `AGENT_DATABASE_URL=` nếu muốn lưu trạng thái bằng file. Trong cả hai trường hợp, chỉ khởi động `backend`.

```sh
docker compose --env-file .env.docker up -d --build --wait --no-deps backend
```

Backend tự áp migration lúc khởi động. Với schema đã có dữ liệu, kiểm tra và sao lưu theo tài liệu database trước khi chuyển. Image dùng SQL với dấu xuống dòng LF. Một database đã áp migration từ file CRLF trên Windows có thể báo sai checksum khi chuyển sang image. Giữ ledger và đối chiếu nguồn migration đã áp dụng trước khi chuyển đổi. [Hướng dẫn database](DATABASE.md)

Các volume giữ PostgreSQL, media, cache model, catalog phong cách và thư viện nhân vật của user mặc định qua các lần tạo lại container. Catalog trong volume được khởi tạo từ image ở lần đầu. Khi nâng phiên bản, hợp nhất các thay đổi catalog do bản phát hành cung cấp với dữ liệu đã lưu nếu cần. PostgreSQL 18 dùng volume tại `/var/lib/postgresql`. [Tài liệu image PostgreSQL](https://hub.docker.com/_/postgres)

Để dừng stack và giữ dữ liệu, dùng `docker compose --env-file .env.docker down`. Để xem lỗi khởi động hoặc migration, dùng `docker compose --env-file .env.docker logs backend postgres`.

## Kiểm thử API và xuất video

Chạy bằng một project Compose mới để tách database và volume kiểm thử. File mẫu cung cấp mật khẩu dành cho stack này. Cổng backend của stack test được Docker cấp động qua `docker compose run --publish 127.0.0.1::8001`.

```sh
docker compose --env-file .env.docker.example -p flip-api-test up -d --wait postgres
docker compose --env-file .env.docker.example -p flip-api-test build backend
docker compose --env-file .env.docker.example -p flip-api-test run -d --rm --no-deps --name flip-api-test-backend --publish 127.0.0.1::8001 backend
docker port flip-api-test-backend 8001/tcp
```

Đợi cột trạng thái của `docker ps --filter name=flip-api-test-backend` báo `healthy`, rồi chạy smoke test qua HTTP. Bài test kiểm tra tài liệu API, trạng thái render, catalog, dự án, validation, upload PNG và sự kiện SSE đầu tiên. Mỗi lần chạy thêm một ảnh thử vào storage của stack.

```sh
docker exec flip-api-test-backend python -m backend.docker_smoke
```

Chạy bộ test API bằng file và bộ test PostgreSQL dưới đây. Các test PostgreSQL tạo schema tạm. Test render dùng AI giả lập, WAV mẫu và công cụ render thật để kiểm tra pipeline, tải MP4, HTTP Range và khôi phục sau khi tạo lại ứng dụng với cùng dữ liệu.

```sh
docker compose --env-file .env.docker.example -p flip-api-test run --rm --no-deps -e AGENT_DATABASE_URL= -e AGENT_SERVICE_TOKEN= backend python -m unittest backend.test_api backend.test_projects backend.test_project_events backend.test_image_store backend.test_scripts backend.test_script_revisions backend.test_videos
docker compose --env-file .env.docker.example -p flip-api-test run --rm --no-deps -e AGENT_DATABASE_URL= -e AGENT_SERVICE_TOKEN= -e AGENT_TEST_DATABASE_URL=postgresql://flip:flip_test_local@postgres:5432/agent_gen_video_animation -e AGENT_TEST_REAL_RENDER=1 backend python -m unittest backend.test_database
```

Sau khi kiểm thử, dừng container test và stack. Các volume được giữ lại để có thể kiểm tra dữ liệu hoặc chạy lại.

```sh
docker stop flip-api-test-backend
docker compose --env-file .env.docker.example -p flip-api-test down --remove-orphans
```
