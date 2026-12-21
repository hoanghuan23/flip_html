# Chạy backend bằng Docker

Dùng Docker ở chế độ Linux containers và Docker Compose v2. Image chạy FastAPI, Motion Canvas, Three.js, Chromium, HyperFrames, FFmpeg và VieNeu. Chromium hỗ trợ dựng WebGL bằng SwiftShader trong container CPU. Backend phục vụ API, Swagger và tài nguyên media do API tạo.

## Build và chạy với PostgreSQL đã có

Chạy từ thư mục gốc của dự án. Tạo `.env.docker` với các URL AI dành cho container. Nạp `.env` trước để dùng chung cấu hình database, token và model, sau đó nạp `.env.docker` để áp dụng thiết lập Docker. Địa chỉ PostgreSQL phải truy cập được từ container. VieNeu tải model vào cache ở lần tổng hợp giọng nói đầu tiên. [Cách Compose đọc biến môi trường](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/)

```sh
docker compose --env-file .env --env-file .env.docker config --quiet
docker compose build backend
docker compose --env-file .env --env-file .env.docker up -d --wait backend
```

Nếu `AGENT_DATABASE_URL` để trống hoặc chưa được đặt, backend lưu trạng thái bằng file trong volume `media`. Mở [Swagger trên cổng 8001](http://127.0.0.1:8001/docs). `GET /api/health` trả `ready: true` khi các công cụ render có mặt và báo `storage: postgres` hoặc `storage: file` theo cấu hình. Giữ một container backend cho mỗi schema vì các worker xử lý hàng đợi trong tiến trình API.

Đặt `CODEX_API_URL`, `IMAGE_API_BASE_URL` và `CODEX_IMAGE_API_URL` trong `.env.docker`. Compose nạp file này vào backend qua `env_file`. Nếu dùng tên file khác, đặt `BACKEND_ENV_FILE` thành đường dẫn tương ứng. Địa chỉ `localhost` hoặc `127.0.0.1` trong URL trỏ tới chính container. Với Docker Desktop, dùng `host.docker.internal` làm hostname và giữ cổng, đường dẫn hiện có. Với Docker Engine trên Linux, có thể thêm `host.docker.internal:host-gateway` vào `services.backend.extra_hosts` và cấu hình dịch vụ AI lắng nghe trên địa chỉ mà container truy cập được. [Kết nối tới máy host trong Docker Desktop](https://docs.docker.com/desktop/features/networking/networking-how-tos/#connect-a-container-to-a-service-on-the-host) và [mạng Docker Compose](https://docs.docker.com/compose/how-tos/networking/#custom-dns-with-extra_hosts).

Backend tự áp migration lúc khởi động. Với schema đã có dữ liệu, kiểm tra và sao lưu theo tài liệu database trước khi chuyển. Image dùng SQL với dấu xuống dòng LF. Một database đã áp migration từ file CRLF trên Windows có thể báo sai checksum khi chuyển sang image. Giữ ledger và đối chiếu nguồn migration đã áp dụng trước khi chuyển đổi. [Hướng dẫn database](DATABASE.md)

Để xem lỗi khởi động, dùng `docker compose logs backend`. Để dừng backend và giữ dữ liệu, dùng `docker compose down`.

Image đặt `VIDEO_SOFTWARE_WEBGL=1` để HyperFrames dùng SwiftShader cho dự án có cảnh Three.js.

## Chạy với PostgreSQL trong Docker

Sao chép `.env.docker.example` thành `.env.docker` bằng `cp` trên Bash hoặc `Copy-Item` trên PowerShell. Đổi `POSTGRES_PASSWORD` trước khi chạy stack sử dụng thực tế. Dùng chữ cái, chữ số, dấu gạch ngang hoặc gạch dưới để Compose ghép URL. Điền biến `CODEX_*` và `IMAGE_*` nếu cần tạo nội dung bằng provider thật.

```sh
docker compose --env-file .env.docker -f compose.yaml -f compose.postgres.yaml up -d --build --wait
```

File `compose.postgres.yaml` cho backend dùng dịch vụ `postgres` trên mạng nội bộ của Compose. Các volume giữ PostgreSQL, media, cache model, catalog phong cách và thư viện nhân vật của user mặc định qua các lần tạo lại container. Catalog trong volume được khởi tạo từ image ở lần đầu. Khi nâng cấp, ứng dụng thêm các mục còn thiếu từ gói sáu phong cách Explainer Video và giữ các mục hiện có. PostgreSQL 18 dùng volume tại `/var/lib/postgresql`. [Tài liệu image PostgreSQL](https://hub.docker.com/_/postgres)

Để xem log hoặc dừng stack, giữ nguyên các tham số `--env-file` và `-f` rồi thay `up -d --build --wait` bằng `logs backend postgres` hoặc `down`.

## Kiểm thử API và xuất video

Chạy bằng một project Compose mới để tách database và volume kiểm thử. File mẫu cung cấp mật khẩu dành cho stack này. Cổng backend của stack test được Docker cấp động qua `docker compose run --publish 127.0.0.1::8001`.

```sh
export BACKEND_ENV_FILE=.env.docker.example
docker compose --env-file .env.docker.example -f compose.yaml -f compose.postgres.yaml -p flip-api-test up -d --wait postgres
docker compose --env-file .env.docker.example -p flip-api-test build backend
docker compose --env-file .env.docker.example -f compose.yaml -f compose.postgres.yaml -p flip-api-test run -d --rm --no-deps --name flip-api-test-backend --publish 127.0.0.1::8001 backend
docker port flip-api-test-backend 8001/tcp
```

Đợi cột trạng thái của `docker ps --filter name=flip-api-test-backend` báo `healthy`, rồi chạy smoke test qua HTTP. Bài test kiểm tra tài liệu API, trạng thái render, catalog, dự án, validation, upload PNG và sự kiện SSE đầu tiên. Mỗi lần chạy thêm một ảnh thử vào storage của stack.

```sh
docker exec flip-api-test-backend python -m backend.docker_smoke
```

Chạy bộ test API bằng file và bộ test PostgreSQL dưới đây. Các test PostgreSQL tạo schema tạm. Test render dùng AI giả lập, WAV mẫu và công cụ render thật để kiểm tra pipeline, tải MP4, HTTP Range và khôi phục sau khi tạo lại ứng dụng với cùng dữ liệu.

```sh
docker compose --env-file .env.docker.example -p flip-api-test run --rm --no-deps -e AGENT_DATABASE_URL= -e AGENT_SERVICE_TOKEN= backend python -m unittest backend.test_api backend.test_projects backend.test_project_events backend.test_image_store backend.test_scripts backend.test_script_revisions backend.test_videos
docker compose --env-file .env.docker.example -f compose.yaml -f compose.postgres.yaml -p flip-api-test run --rm --no-deps -e AGENT_DATABASE_URL= -e AGENT_SERVICE_TOKEN= -e AGENT_TEST_DATABASE_URL=postgresql://flip:flip_test_local@postgres:5432/agent_gen_video_animation -e AGENT_TEST_REAL_RENDER=1 backend python -m unittest backend.test_database
```

Sau khi kiểm thử, dừng container test và stack. Các volume được giữ lại để có thể kiểm tra dữ liệu hoặc chạy lại.

```sh
docker stop flip-api-test-backend
docker compose --env-file .env.docker.example -f compose.yaml -f compose.postgres.yaml -p flip-api-test down --remove-orphans
unset BACKEND_ENV_FILE
```
