# Kế hoạch triển khai chỉnh sửa HTML Animation bằng AI

## Mục tiêu

Thêm nút **Chỉnh sửa animation** tại mục 3 của Studio. Người dùng mô tả thay đổi cho cả video và có thể đính kèm một hoặc nhiều ảnh PNG, JPG, JPEG hoặc WEBP. Backend tự lấy kịch bản, cấu hình render, asset và mã nguồn animation từ bản xem trước hiện tại. AI tự xác định đối tượng, thay đổi cần thiết và các phase liên quan.

Hỗ trợ sửa chữ, thêm hoặc xóa đối tượng, thay hình, đổi bố cục, bối cảnh, biểu cảm, hiệu ứng, hướng và tốc độ chuyển động, hoặc sửa diễn biến câu chuyện. Dùng phong cách và phiên bản cấu hình đã lưu cùng preview. Phase là đơn vị xử lý nội bộ. Giao diện có một điểm gửi yêu cầu cho cả video và tự chuyển sang kết quả mới sau khi job thành công.

## Điểm tích hợp hiện có

| Thành phần | Cách sử dụng |
| --- | --- |
| [PreviewPanel.tsx](../frontend/src/PreviewPanel.tsx), [useVideoJobs.ts](../frontend/src/useVideoJobs.ts), [previewState.ts](../frontend/src/previewState.ts) | Đặt nút cạnh preview, chặn các thao tác xung đột và ưu tiên bản chỉnh sửa khi polling job video cũ. |
| [phase_edit_worker.py](../backend/phase_edit_worker.py), [phase_edits.py](../backend/phase_edits.py) | Tách các phần tái sử dụng để kiểm chứng preview đầu vào, lấy ảnh từ preview, biên dịch và kiểm tra scene, đóng gói snapshot. Các route ghi sửa từng đoạn tiếp tục trả `410`. |
| [motion_canvas_motion.py](../motion_canvas_motion.py), [png_assets.py](../png_assets.py), [character_media.py](../character_media.py) | Dùng pipeline Motion Canvas để tạo ảnh hoặc media theo yêu cầu, cập nhật TSX, biên dịch và kiểm tra kết quả. HTML là đầu ra được tạo từ TSX và bundle. |
| [image_store.py](../backend/image_store.py), [project_state.py](../backend/project_state.py), [state.py](../backend/state.py) | Dùng kho ảnh dự án, trạng thái job, phiên bản hiện hành và cơ chế khôi phục dự án sau khi tải lại trang. |
| [script_revisions.py](../backend/script_revisions.py), [narration.py](../backend/narration.py), [jobs.py](../backend/jobs.py) | Tái sử dụng kiểm tra kịch bản, đồng bộ lời đọc khi cần và xuất MP4 từ snapshot mới. |

## 1. Nhận yêu cầu và theo dõi job

- Thêm `POST /api/animation-edits` và mô tả trong OpenAPI. Nhận `projectId`, `baseSnapshotId`, `requestId`, `instruction` và `referenceImageIds` tùy chọn. Tải ảnh qua `POST /api/images` với `kind: "reference"`, sau đó gửi ID sang job. Ảnh đính kèm thuộc riêng lượt sửa. Dùng giới hạn ảnh hiện có, xác minh định dạng theo nội dung và kiểm tra tất cả ID thuộc đúng dự án.
- Trả `202` cùng `id`, `status` và `stage`. Dùng `GET /api/projects/{project_id}/state` để theo dõi. Bổ sung trạng thái `animationEdit` của lượt mới nhất, gồm `id`, `baseSnapshotId`, `status`, `stage`, `error` và `resultSnapshotId` khi có. Luồng SSE hiện có có thể gửi cùng dữ liệu. Giai đoạn job gồm chờ, phân tích, tạo asset, dựng animation, kiểm tra và lưu.
- Kiểm tra quyền sở hữu, preview Motion Canvas đã hoàn chỉnh và có đủ source và tài nguyên, cùng phiên bản preview và kịch bản hiện hành. Trả `409` nếu bản gốc đã thay đổi hoặc dự án đang có thao tác có thể ghi đè cùng kết quả. Gửi lại cùng `requestId` và cùng dữ liệu thì trả job đã tạo. Cùng ID với dữ liệu khác thì trả `409`.
- Trên giao diện, khóa nút gửi khi job đang chạy, hiện tiến độ và tiếp tục theo dõi sau khi tải lại trang hoặc đổi dự án. Người dùng có thể xem bản preview đã lưu trong lúc chờ. Nếu job lỗi, giữ nội dung yêu cầu và ảnh đính kèm để gửi lại.

## 2. Phân tích toàn video và xác định phạm vi sửa

- Đọc kịch bản hiệu lực, cấu hình phong cách đã chụp lúc render, `png_assets.json`, media nhân vật và `phase_*.tsx`/`phase_*.scene.json` của snapshot gốc. Lập chỉ mục theo ID phase, ID đối tượng, asset logic, biến thể góc nhìn hoặc tư thế, chữ hiển thị và nguồn sử dụng trong code. Với video dài, dùng chỉ mục toàn video để xác định phạm vi, rồi nạp đầy đủ mã nguồn và các khung hình cần xem cho những phase liên quan.
- AI trả kế hoạch JSON có schema. Kế hoạch xác định mục tiêu sửa, asset tạo hoặc thay thế, cập nhật kịch bản nếu cần, các phase ảnh hưởng trực tiếp, các phase cần sửa do dùng chung asset hoặc nối tiếp hành động, và tiêu chí kiểm tra kết quả. Backend xác nhận ID, loại thao tác và phạm vi trước khi chạy các bước tốn tài nguyên. Nếu thiếu thông tin để chọn đúng đối tượng, trả câu hỏi làm rõ và giữ preview hiện tại.
- Mở rộng phạm vi theo các liên kết thật trong kịch bản và code. Khi sửa vị trí, tỷ lệ, hướng hoặc trạng thái cuối của một đối tượng, kiểm tra đầu vào của đoạn nối tiếp và các nhánh dùng chung trạng thái. Tôn trọng các điểm cắt chủ ý, chuyển cảnh và đổi góc máy.

## 3. Sửa dữ liệu và dựng preview

- **Ảnh và đối tượng.** Dùng ảnh đính kèm làm mẫu để AI vẽ lại đối tượng, kết hợp mô tả và phong cách đã lưu. Kiểm tra hình dáng, góc nhìn, vùng trong suốt, tỷ lệ và điểm neo. Gen các biến thể cần thiết theo góc nhìn và tư thế, sau đó tái sử dụng cùng biến thể ở mọi phase phù hợp. Với nhân vật dùng kit, dùng pipeline tư thế và khung chuyển động PNG và cập nhật các cue liên quan. Ảnh tham chiếu chỉ xuất hiện trực tiếp nếu người dùng yêu cầu rõ việc chèn ảnh.
- **Kịch bản và lời đọc.** Với thay đổi về hình ảnh hoặc chuyển động, cập nhật asset, TSX và metadata hình ảnh cần thiết. Khi yêu cầu đổi nội dung hoặc diễn biến, áp dụng thay đổi vào một bản kịch bản ứng viên và kiểm tra toàn bộ trước khi dựng. Chỉ tạo lại lời đọc bị thay đổi. Đồng bộ thời lượng và mốc chuyển động của các đoạn liên quan khi lời đọc hoặc nhịp kể thay đổi.
- **Biên dịch chọn lọc.** Sửa TSX dựa trên code hiện tại và biên dịch các đoạn bị ảnh hưởng. `compile_scene` nhúng ảnh và media vào bundle, nên phase dùng asset đã đổi phải được biên dịch lại dù TSX của phase đó giữ nguyên. Tái sử dụng bundle của các đoạn còn lại. Đóng gói lại HTML bọc và metadata bằng fingerprint mới để trình phát và trình xuất video đọc cùng bộ dữ liệu.
- **Kiểm tra.** Dùng kiểm tra hiện có cho schema kịch bản, manifest, TSX, text layout, thời lượng, playback và chuyển động. So sánh khung cuối và đầu tại các điểm nối bị ảnh hưởng, tập trung vào nhận diện, vị trí, tỷ lệ, hướng và hành động của đối tượng. Cho phép sửa lại phần lỗi với số lần giới hạn. Chỉ tạo snapshot hoàn chỉnh khi cả bản preview vượt kiểm tra.

## 4. Lưu kết quả và xuất MP4

- Dựng trong vùng riêng theo job. Lưu kịch bản ứng viên, asset manifest, TSX, bundle, HTML và báo cáo kiểm tra vào cùng bộ kết quả. Tách file đang xử lý khỏi các route preview và export. Kiểm tra lại `baseSnapshotId` và kịch bản hiện hành tại thời điểm chốt. Nếu một lần tạo hoặc chỉnh sửa khác đã thay đổi nguồn, loại kết quả của job cũ và trả trạng thái xung đột.
- Với PostgreSQL, dùng `jobs` và các phiên bản `script`, `assets`, `preview` trong `versions`. Đề xuất thêm giá trị `animation_edits` vào ràng buộc `jobs.kind` bằng migration nhỏ. Ghi kết quả và cập nhật các lựa chọn hiện hành trong cùng giao dịch. Khi đổi nội dung, lưu kịch bản theo quy ước ID và bản ghi hiện có để `/api/scripts`, lần sửa tiếp theo và pipeline tạo video đọc được. Với chế độ lưu file, dùng bản ghi hoàn tất của job làm mốc commit và đưa cùng điều kiện đó vào luồng khôi phục dự án, đọc kịch bản và phục vụ preview. Phiên bản lưu nội bộ phục vụ tính nhất quán và truy xuất kết quả.
- Khi commit thành công, Studio cập nhật snapshot, `scriptId` và nội dung kịch bản nếu có thay đổi. Gallery chung ở mục 2 lấy ảnh của bản mới qua manifest đã xuất bản và route tài nguyên preview hiện có. Chặn phản hồi đến muộn của job video cũ ghi đè bản vừa chỉnh sửa. Lượt sửa tiếp theo lấy bản mới làm nguồn.
- **Xuất MP4** tiếp tục gọi `POST /api/exports`, dùng `snapshotId` vừa chỉnh sửa. Bản MP4 đã xuất trước đó vẫn tải được theo job xuất cũ. Khi sửa hoặc kiểm tra thất bại, preview, kịch bản và MP4 hiện hành vẫn sử dụng được.

## Trình tự triển khai và nghiệm thu

| Thứ tự | Hạng mục | Tiêu chí nghiệm thu |
| --- | --- | --- |
| 1 | API, trạng thái job và vùng dựng riêng | Gửi lặp chỉ tạo một job. Ảnh hoặc preview khác dự án bị từ chối. Hai lượt sửa song song từ cùng nguồn chỉ có thể chốt một kết quả. Job tiếp tục theo dõi được sau khi tải lại. |
| 2 | Sửa chữ, bố cục và chuyển động | Một yêu cầu sửa được các đoạn liên quan trong cùng lượt. Kết quả đáp ứng yêu cầu và giữ các bundle không bị ảnh hưởng. |
| 3 | Sửa ảnh bằng tham chiếu và media | Với yêu cầu thay ô tô bằng ảnh mẫu, preview có ô tô được vẽ lại theo Character Cartoon ở mọi đoạn liên quan. Góc nhìn, tỷ lệ, điểm neo và chuyển động phù hợp. Số lượt gen ảnh tương ứng các biến thể thực sự thay đổi. |
| 4 | Sửa diễn biến và đồng bộ dữ liệu | Kịch bản, lời đọc, manifest và preview khớp nhau. Lỗi gen, lỗi compile, lỗi kiểm tra hoặc lỗi lưu giữa chừng đều giữ bản đang dùng. Kiểm thử cả PostgreSQL và lưu file. |
| 5 | Giao diện và xuất video | Kiểm tra từ gửi yêu cầu đến preview, tải lại, sửa tiếp, xem gallery và xuất MP4 từ đúng snapshot. Chạy hồi quy luồng tạo video ban đầu và đọc dữ liệu sửa từng đoạn đã lưu. |
