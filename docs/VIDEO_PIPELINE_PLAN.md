# Kế hoạch cải tiến luồng dựng video cho Codex

Hãy đọc code hiện tại, thực hiện các thay đổi dưới đây và chạy kiểm thử cục bộ. Giữ model đang cấu hình, Motion Canvas, HyperFrames và thư viện nhân vật. Ưu tiên tận dụng các lần gọi AI hiện có. Dùng dữ liệu giả lập hoặc tài nguyên có sẵn khi kiểm thử. Người dùng sẽ chạy thử video thật sau khi nhận bản sửa.

## Mục tiêu vòng này

Với một mô tả ngắn, chương trình cần giữ đúng góc máy, bố cục và điểm tiếp xúc khi nhân vật cử động nhẹ. Áp dụng quy tắc chung cho các cảnh tương tự. Không viết nhánh đặc biệt dựa trên từ khóa “người que” hoặc “laptop”.

## 1. Giữ ý đồ cảnh quay từ kịch bản đến ảnh

- Trong `plant_kurzge.py`, với cảnh diễn xuất thuộc `visual_script`, yêu cầu LLM xác định bố cục, ánh sáng, điểm tựa, phần đứng yên và cử động biểu cảm trước khi chọn asset. Cho phép một cử động nhỏ phù hợp khi người dùng chỉ mô tả cảm xúc. Tôn trọng yêu cầu đứng yên và các chỉ dẫn cụ thể.
- Biểu diễn riêng cỡ cảnh, hướng nhìn và độ cao máy. Giữ tương thích với `camera.view` cũ. Có thể dùng `camera.detail` trong vòng này. Tránh ép góc 3/4 hơi cao thành góc ngang hoặc nhìn thẳng từ trên xuống.
- Trong `png_assets.py`, `image_specs()` hiện thu thập góc máy theo đích của action, còn `asset_prompt()` chưa dùng `camera_views`. Truyền mô tả ngắn về góc máy, hướng sáng và vị trí tương đối cho cả nền và đồ vật tĩnh có mặt trong cảnh. Tách rõ vật cần vẽ và vật chỉ dùng làm mốc. Nếu hai cảnh cần hai góc nhìn không tương thích, dùng biến thể phù hợp và cập nhật khóa cache.

## 2. Chọn cách dựng theo chuyển động thực tế

- Trong `motion_policy.py` và `png_assets.py`, phân biệt đổi biểu cảm, cử động khớp và di chuyển cả vật thể. Một lần chớp mắt không được mặc định ép nhân vật thường dùng PNG sang hình học ở mọi cảnh. Giữ lựa chọn vẽ bằng code khi có chủ đích. Kiểm tra các lần gọi lại `normalize_assets()` để tránh ghi đè quyết định trước đó.
- Trong `character_composition.py`, giữ nguyên điều kiện an toàn của `static_composites`. Bổ sung cách lập bố cục cho nhân vật thường khi thiếu `character_media`. Nhóm những vật luôn đứng yên cùng nhau khi phù hợp. Tách phần cần điều khiển độc lập và giữ đúng thứ tự che khuất.
- Với chuyển động nhỏ, dùng chung một hệ tọa độ cho người và đạo cụ. Ví dụ, giữ bàn, ghế và laptop cố định, đặt khuỷu tay trên mặt bàn và giữ tay tiếp xúc với cằm khi đầu hạ nhẹ. Ưu tiên cách đơn giản nhất mà renderer hiện hỗ trợ. Với kit, dùng đúng media đã duyệt hoặc cơ chế tạo motion hiện có. Không di chuyển cả cụm để giả lập cúi đầu.
- Khi chỉ cần ảnh tĩnh, cho phép gộp phần minh họa phù hợp. Chữ, biểu đồ và các vật cần chỉnh riêng vẫn có lớp độc lập. Giữ nguyên hành vi của ảnh nền tải lên và tránh vẽ trùng đạo cụ.

## 3. Kiểm tra cảnh đã ghép

- Trong `motion_canvas_motion.py`, kiểm tra đường truyền `reference_images` đến model. Nếu có hỗ trợ và người dùng bật tùy chọn, gửi một ảnh thu nhỏ tổng hợp các asset liên quan, có nhãn ID, ngay trong lần gọi viết TSX. Khi không hỗ trợ, dùng kích thước, vùng ảnh nhìn thấy và điểm neo. Không mặc định phát sinh thêm lượt gọi AI.
- Sửa `motion_checks()` để hành động có diễn biến ở giữa dù đầu và cuối giống nhau vẫn được kiểm tra. Cho phép tách chuyển động thành hai nhịp nếu cần. Lấy mẫu ngay lúc mắt nhắm hoặc đầu cúi thấp nhất, tránh bắt buộc cảnh đứng yên phải chuyển động.
- Lưu ảnh kiểm tra tại các mốc trước, trong và sau hành động. Ghi lại phương pháp dựng đã chọn, lý do đổi phương pháp và cảnh báo nếu không thực hiện được. Phân biệt kiểm tra tự động với đánh giá bằng mắt.

## 4. Kiểm thử trước khi bàn giao

| Tình huống | Điều kiện đạt |
|---|---|
| Nền và bàn không có action riêng | Prompt ảnh vẫn nhận góc nhìn và hướng sáng chung. |
| Cùng nhân vật ở hai cảnh, chỉ cảnh sau chớp mắt | Cảnh đầu giữ cách dựng đã chọn. Nhân vật không đổi tạo hình ngoài ý muốn. |
| Mắt mở → nhắm → mở | Kiểm tra được trạng thái giữa. Bản giả lập đứng yên phải bị phát hiện khi kịch bản yêu cầu chớp mắt. |
| Nhân vật thường và nhân vật kit | Cả hai nhánh giữ đúng điểm tựa. Đạo cụ chỉ xuất hiện một lần. Cụm tĩnh không nhận motion cue. |
| Dự án cũ, ảnh tải lên, biểu đồ và cảnh có lời đọc | Vẫn đọc được dữ liệu cũ, không làm lệch thời lượng hoặc mất nội dung. |

Chạy các test liên quan và dựng preview cục bộ bằng tài nguyên có sẵn nếu môi trường cho phép. Báo cáo ngắn các file đã sửa, lệnh test, kết quả, mục chưa kiểm chứng và cách bật tùy chọn mới. Không kết luận chất lượng thị giác đã cải thiện chỉ vì code biên dịch thành công.

## 5. Người dùng chạy thử sau khi sửa

**Lần đầu giữ nguyên đầu vào gốc**, không thêm hành động để xem chương trình tự diễn giải cảm xúc ra sao.

> video Nhân vật Người que ngồi trước bàn làm việc, một tay chống cằm, mắt nhìn vào màn hình laptop với vẻ mệt mỏi. Bên trái có cửa sổ nhìn ra bầu trời đêm với ánh trăng. Góc quay trung cảnh, chính diện chếch 3/4, hơi hướng từ trên xuống, nhìn thấy nhân vật, mặt bàn và cửa sổ.

Giữ cùng model, phong cách, tỷ lệ khung hình và seed nếu có. Đối chiếu với video cũ của chương trình. Quan sát cửa sổ bên trái, góc máy, nét mặt mệt mỏi, tiếp xúc tay–cằm và khuỷu tay–bàn. Kiểm tra xem bàn và laptop có bị kéo theo người hay không.

**Nếu biểu cảm còn thiếu**, chạy lại chỉ với một câu bổ sung “Trong 5 giây, nhân vật chớp mắt chậm một lần rồi hơi cúi đầu, tay vẫn đỡ cằm, máy quay cố định.” Đối chiếu `kich_ban.json`, prompt ảnh, ảnh kiểm tra và video để xác định chi tiết mất ở bước lập kịch bản, tạo hình hay diễn hoạt.
