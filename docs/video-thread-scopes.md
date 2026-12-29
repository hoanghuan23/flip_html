Đợt 1: thread theo công việc và journal usage
============================================

Thread văn bản dùng isolatedDynamicTools với một công cụ task_complete. Prompt và
PNG được truyền trực tiếp vào turn/start; không có shell, plugin, skill catalog hay
quyền đọc lịch sử task khác. Mỗi lần review, pose_plan, library_lookup và mouth_layout
mở thread mới. Animation cùng phase giữ thread cho các lần sửa. Sinh ảnh có thread
theo asset recipe; retry kiểm tra PNG dùng tiếp đúng thread asset đó. Cache và tiêu
chí review không thay đổi. App Server không hỗ trợ thì báo lỗi, không tự hạ sang
transport không giữ được các bảo đảm này.

Ngoại lệ có chủ đích: work_kind=research có thêm research_search và research_read
do Python phục vụ. Vẫn là thread cô lập, không bật shell/network trực tiếp hay plugin
cho model. Host chỉ đọc HTTP/HTTPS công khai, kiểm tra redirect, giới hạn dung lượng,
phân trang, số lần gọi và deadline; I/O chạy ngoài protocol reader để usage/cancel
không bị chặn. Completion sources_reported phải dẫn URL đã đọc trong đúng tác vụ.
Các trang là dữ liệu không tin cậy. Bản trích phục vụ planner giữ cùng nguồn;
research_evidence.json của tác vụ lưu nội dung tải về. Các work_kind khác không có
công cụ đọc/tìm web. Yêu cầu source-only bỏ qua bước research như trước.

Journal nằm cạnh token_usage.json, kể cả chế độ lưu file không dùng DB. Các snapshot
started/progress/final có chung id: lấy dòng cuối theo id, tuyệt đối không cộng mọi
dòng. Progress được flush/fsync. Tiến trình cha hoàn tất các lượt dang dở sau khi
worker đồ họa đã dừng, với termination=cancelled/interrupted và usage_complete=false.
DB chỉ nhận final; replay vẫn khử trùng theo id. Journal không chứa prompt, base64,
tool output hoặc nội dung suy luận.

Các trường chính: work_kind, asset_id/asset_key, phase, thread_id, turn_id, resumed,
model_steps, tool_calls, image_tool_calls, context_start_tokens/context_end_tokens,
input_tokens, fresh_input_tokens, cached_input_tokens, output_tokens, usage_complete.
resumed chỉ việc dùng tiếp thread đang sống, không phải API thread/resume.

Số bước chính xác lấy từ metadata post sampling trong SQLite log CLI, chỉ khi giữ đủ
submission đầu và sample kết thúc. Nếu thiếu, model_steps=null; usage_updates và
model_steps_estimate ghi riêng số total usage khác nhau, không coi notification là
bước chính xác. Có thể bổ sung số bước sau bằng script so sánh và --codex-logs.
Context là số đo sau sampling đầu/cuối quan sát được, không phải kích thước input
trước lần sampling đầu. Trường nguồn đo ghi rõ điều này.

So sánh job VNeID trước/sau (chưa chạy lại AI)
--------------------------------------------

Baseline tổng đã điều tra: 22 lượt; input 12.193.608, cached 11.990.717, input không
cached 202.891, output 46.079; tổng 12.239.687. Baseline chỉ hoàn tất hai cảnh trước
khi bị hủy, không đại diện chi phí toàn bộ sáu cảnh.

Trước khi chạy lại, sao chép token_usage.json và các artifact cảnh 1–2 của thư mục:
storage/previews/canh-giac-cuoc-goi-gia-cong-an--a3590a200c6d4b72b1b0dcb2ce61929b
sang thư mục baseline riêng. Chạy lại bằng job/output mới, cùng kich_ban.json,
render_config.json, model/effort và audio. Resume trên output cũ sẽ trúng cache và
không phải phép so sánh hợp lệ. Ghi rõ cache thư viện/ảnh nào được tái sử dụng; nếu
khác trạng thái cache, so sánh thêm riêng animation và review của cảnh 1–2.

Lệnh offline, từ thư mục gốc dự án (thay các đường dẫn ví dụ):

```powershell
.venv/Scripts/python.exe -B -m scripts.compare_video_usage `
  --before baseline/token_usage.json `
  --after new-output/usage_calls.jsonl `
  --phases 1 2 `
  --codex-logs "$env:USERPROFILE/.codex/logs_2.sqlite"
```

Script chỉ đọc file/SQLite, không gọi AI. Đối chiếu tổng token theo stage/phase,
input không cached, cached, output, số lượt, số thread, bước/tool/context từng lượt.
Số thiếu giữ null, lượt dang dở được đếm riêng. Giữ lại SQLite log sớm vì CLI có
thể xoay/xóa phần đầu history chẩn đoán.

Chất lượng: đối chiếu PNG render ở đầu/giữa/cuối cảnh 1–2 và cartoon-review.json.
Kiểm tra identity/trang phục, điện thoại trong tay An, cỡ cảnh two-shot/close-up,
hướng nhìn Bình, khẩu hình, phụ đề và bố cục. So cả kết quả đầu lẫn sau sửa, số lần
review không đạt. Không dùng tiết kiệm token làm bằng chứng chất lượng hình giữ nguyên.

Test offline:

```powershell
$env:PYTHONUTF8='1'
$env:VIDEO_AI_BACKEND='http'
.venv/Scripts/python.exe -B -m unittest backend.test_codex_cli backend.test_script_agent backend.character_kit.test_token_usage backend.test_codex_sampling_metrics backend.test_video_usage_comparison
```

Các test transport thay Codex bằng tiến trình Python giả; fixture text/image thay
dịch vụ AI. Test hard-kill kiểm tra journal còn dữ liệu sau khi worker bị kết thúc.
