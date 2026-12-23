# Benchmark chuẩn bị tư thế và chuyển động nhân vật

Kiểm tra ngày 23-12-2026 trên gateway Codex cục bộ với model `gpt-5.6-luna`.
Các lượt trước lấy từ nhật ký thực tế, đối chiếu nội dung prompt và usage của
Codex CLI. Các lượt sau gọi endpoint mới trên cùng ảnh đã lưu. Chất lượng
được đối chiếu với verdict cũ và xem trực tiếp mẫu sinh lại.

## Kiểm duyệt cùng ảnh đầu vào

Bộ mẫu gồm năm lượt kiểm duyệt của hai nhân vật. Ba mẫu là tư thế đứng hoặc
chuyển động chỉ tay, hai mẫu là tư thế ngồi tương tác với bàn/laptop từng
bị từ chối. Kết quả đối chiếu theo từng request HTTP.

| Cấu hình | Tổng token | Tổng thời gian (giây) | HTTP | Bước model | Gọi công cụ | Khớp verdict cũ |
|---|---:|---:|---:|---:|---:|---:|
| Gateway cũ, high | 604.763 | 264,33 | 5 | 29 | 24 | 5/5 |
| Thread độc lập, giữ prompt cũ, high | 51.096 | 131,56 | 5 | 5 | 0 | 5/5 |
| Thread độc lập, prompt đã rút gọn, high | 44.829 | 87,28 | 5 | 5 | 0 | 4/5 |
| Thread độc lập, prompt đã rút gọn, low | 42.117 | 46,14 | 5 | 5 | 0 | 5/5 |

Mức giảm tổng token của cấu hình high cuối là 92,6%. Thời gian trong bảng
là tổng thời gian từng request, vì có các nhóm benchmark chạy song song.
Input cũ có 527.557 token từ cache. Các thread mới trên bộ mẫu không có
cached input. Mức giảm token không quy đổi trực tiếp thành chi phí tiền.

| Mẫu | Trước | Độc lập, prompt rút gọn high | Prompt rút gọn low |
|---|---:|---:|---:|
| Tư thế đứng thân thiện | 117.523 | 8.099 | 7.691 |
| Chuyển động chỉ tay | 45.716 | 11.615 | 11.421 |
| Tư thế đứng chỉ tay | 119.359 | 8.158 | 7.820 |
| Tư thế ngồi làm việc có lỗi | 196.773 | 9.552 | 8.651 |
| Tư thế ngồi sửa lại còn lỗi | 125.392 | 7.405 | 6.534 |

Hai mẫu lỗi nghiêm trọng vẫn bị từ chối ở mọi cấu hình. Một pose chỉ tay
được duyệt ở luồng cũ với cảnh báo tỷ lệ thân/chân và bị cấu hình high mới
đánh giá là lỗi tỷ lệ. Các reviewer mới cũng có số mục lỗi khác nhau
trên cùng ảnh. Mẫu benchmark nhỏ chưa đủ để chứng minh độ chính xác
tương đương trên mọi loại nhân vật. Giữ high làm mặc định. Benchmark low
ban đầu có lỗi HTTP 502 khi chạy đồng thời; chạy lại tuần tự đã hoàn thành.

## Lập kế hoạch

Chạy lại điều kiện dùng trực tiếp cue trên sáu cue của kịch bản thời tiết.
Bốn cue tĩnh đủ dữ liệu tạo được `ChatPlan` tại chỗ, mỗi cue dưới 1 ms
trong phép đo này, bỏ bốn request planner và 82.496 token lịch sử.
Hai motion vẫn cần mô tả frame trung gian.

Benchmark planner rút gọn với model thật trên dữ liệu đã lưu, trước khi
bổ sung câu nhắc về mật độ mẫu phù hợp thời gian:

| Mẫu | Token trước | Token planner mới | Thời gian trước/sau (giây) | Frame trước/sau |
|---|---:|---:|---:|---:|
| Nâng tay chỉ | 23.769 | 17.750 | 78,12 / 59,89 | 8 / 8 |
| Hạ tay kết thúc | 22.078 | 17.008 | 47,14 / 47,22 | 8 / 5 |
| Ngồi tương tác mặt bàn | 42.397 | 18.033 | 23,95 / 24,14 | Pose / Pose |

Ba lượt sau đều trả được plan hợp lệ. Tổng token giảm 40,2%. Lượt hạ tay
có số frame khác, chưa sinh lại ảnh cho kế hoạch đó để xác định độ mượt.
Planner chọn frame dựa vào động tác và thời gian, không đặt trần số frame
của một chuyển động. Các sheet riêng có kích thước phù hợp provider.

## Sinh và duyệt ảnh mới

Dùng ảnh nguồn và yêu cầu từ hai cue thực tế, lưu mọi kết quả vào thư mục
tạm. Mẫu static dựng trực tiếp bằng Python. Mẫu motion dùng kế hoạch tám
frame đã benchmark ở trên, được đưa vào `motion_plan`.

| Mẫu | Request planner/sinh/duyệt | Tổng token | Thời gian (giây) | Kết quả |
|---|---|---:|---:|---|
| Pose trực tiếp | 0 / 1 / 1 | 16.593 | 82,83 | Đạt kỹ thuật và ngữ nghĩa |
| Motion tám frame, thử đầu | 0 / 1 / 1 | 22.361 | 77,45 | AI cho đạt; xem ảnh phát hiện thêm túi |
| Motion tám frame, tham chiếu ngoại hình từ pose đã duyệt | 0 / 1 / 1 | 23.962 | 70,78 | Đạt kỹ thuật và ngữ nghĩa |

Lượt thử thứ hai của motion có ảnh ngoại hình đã duyệt từ shot liền trước.
Quan sát contact sheet xác nhận cả tám frame giữ bộ áo khoác, không có
chiếc túi xuất hiện trong lượt thử đầu, có diễn tiến nâng tay và chỉ rõ.
Tham chiếu ngoại hình này đã được nối vào luồng `prepare_media` cho các
shot tiếp theo. Yêu cầu pose, góc nhìn, tiếp xúc và quyền sở hữu đạo cụ
của cue hiện tại vẫn là dữ liệu quyết định tư thế mới.

Token motion trong bảng chỉ tính sinh và duyệt, vì plan đã có sẵn.
Nếu phải gọi planner rút gọn như mẫu đầu, cộng 17.750 token. Log cũ của
pose tương ứng dùng 146.743 token (ba request). Log cũ của motion dùng
95.999 token (bốn request, gồm một sinh ảnh lỗi 502 và một retry).

## Chạy lại benchmark

Từ thư mục `flip_html`, dùng `benchmark_character_media.py` để replay
prompt và ảnh từ thư mục turn đã lưu và log CLI tương ứng. Chọn nhiều
`--case` để dùng chung bộ mẫu. Cần gateway `../codex_server` và phiên
Codex hợp lệ. Mỗi biến thể chạy model thật.

```bash
python benchmark_character_media.py --gateway ../codex_server --jobs 1 \
  --case "$TURN_DIRECTORY" "$CLI_ROLLOUT" \
  --variant isolated_same_prompt --variant compact_same_effort --variant compact_low
```

Kết quả JSONL có verdict, issue, thời gian, usage, bước model và số lượt
dùng công cụ. Đối chiếu lỗi cụ thể và đánh giá ảnh đầu ra cùng với tỷ lệ
khớp verdict trước khi đổi model hoặc effort mặc định.
