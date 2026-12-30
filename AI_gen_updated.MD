## Mục tiêu

Dừng thử nghiệm A/B và chuyển VideoStudio sang kiến trúc **Agent-first, Style-guided**. Đưa khả năng nghiên cứu, sáng tạo, thực thi và tự sửa lỗi của Codex IDE vào giao diện hiện tại.

Sử dụng một cơ chế Codex Agent chung cho cả bốn phong cách đã có skill:

- Character Cartoon - 2D.
- Data Visualization.
- Storytelling Cartoon - 2D.
- Animated Map Infographics - 2D.

## Cơ chế thực thi

- Backend cung cấp input gốc, phong cách đã chọn, skill, tài nguyên và yêu cầu đầu ra.
- Codex tự nghiên cứu dữ liệu, xây dựng kịch bản, lời thoại, phân cảnh, tạo asset, viết code, render, kiểm tra và sửa lỗi. Việc tổng hợp giọng nói do backend Python đảm nhiệm thông qua VieNeu-TTS hiện có.
- Tái sử dụng toàn bộ cơ chế VieNeu-TTS, cấu hình giọng đọc và xử lý âm thanh hiện có.
- Backend Python tự động tạo file audio từ lời thoại do Codex cung cấp, không cần gọi thêm AI để thực hiện tác vụ TTS.
- Codex cung cấp lời thoại cho backend Python thông qua cơ chế gọi VieNeu-TTS hiện có. Backend trả đường dẫn audio và thời lượng thực tế để Codex xây dựng timeline, animation và lip sync; không tự ước lượng thời lượng lời thoại khi hoàn thiện video.
- Không khởi tạo thêm session AI riêng để xử lý TTS, âm thanh hoặc lip sync nếu công cụ hiện có đã đáp ứng được.
- Tái sử dụng audio đã tạo nếu lời thoại và cấu hình giọng đọc không thay đổi, tránh tạo lại khi sửa hình ảnh hoặc animation.
- Không xây dựng hệ thống TTS mới, không sử dụng dịch vụ tạo giọng bên ngoài.
- Codex tự lựa chọn renderer và công cụ phù hợp với phong cách, không ép Motion Canvas hay HyperFrames.
- Skill đóng vai trò định hướng phong cách, nhận diện nhân vật và quy chuẩn chất lượng, không phải pipeline thực thi cứng nhắc.
- Ưu tiên một session xuyên suốt video, cho phép tiếp tục session khi chỉnh sửa.
- Cho phép Codex đọc source code, sử dụng shell, mạng, compiler, Chrome và các công cụ cần thiết trong phạm vi quyền được cấp.
- Bỏ cơ chế ép trả JSON chứa code từng phase và các schema trung gian không cần thiết.
- Mỗi video có workspace riêng, không tự ý sửa source code production hoặc tài nguyên dùng chung.

- Sử dụng model và reasoning effort từ cấu hình `.env` hiện có:
  - `CODEX_MODEL=gpt-6-sol`
  - `CODEX_REASONING_EFFORT=medium`
- Không hardcode model hoặc reasoning effort trong source code, không tự ý thay đổi hoặc fallback sang model khác.
- Áp dụng cấu hình này thống nhất cho cả bốn phong cách và toàn bộ session Codex.
- Khi thay đổi cấu hình trong `.env` và nạp lại cấu hình backend, các job mới phải sử dụng giá trị mới mà không cần sửa code.
- Ghi log model và reasoning effort thực tế khi khởi tạo session để thuận tiện kiểm tra. Nếu cấu hình không hợp lệ hoặc model không khả dụng, báo lỗi rõ ràng.

## Giao diện và tiến độ

Giữ nguyên giao diện, quy trình sử dụng và các chức năng hiện tại.

- Phase nào hoàn thành thì hiển thị preview ngay, không chờ toàn bộ video.
- Codex chủ động báo cáo tiến độ và kết quả qua event hoặc manifest. Backend tiếp nhận, kiểm tra và cập nhật giao diện.
- Nếu phase được sửa lại, cập nhật preview phiên bản mới.
- Hỗ trợ HTML riêng từng phase hoặc một HTML timeline xuyên suốt có thể xem theo từng đoạn.
- Giữ các chức năng xem trước, audio, xuất MP4, chỉnh sửa và quản lý dự án.
- Tách biệt việc hiển thị tiến độ khỏi việc điều phối thực thi AI.

## Thông số video và tài nguyên

- Video ngang 16:9, Full HD 1920 × 1080, 30 FPS.
- Thời lượng mặc định 45-60 giây, tối đa 90 giây.
- Timeout ban đầu 30 phút cho toàn bộ job, có thể cấu hình.
- Codex tự quyết định số lượng phase và cách triển khai.
- Backend quản lý session, tiến độ, tài nguyên, ngân sách token, hủy tác vụ và nghiệm thu đầu ra.
- Theo dõi riêng cached input, uncached input và output token.
- Kiểm tra trước dependency, Chrome, sandbox và môi trường thực thi để tránh lỗi không cần thiết.
- Tận dụng session hiện tại, không gửi lại toàn bộ prompt, skill và tài nguyên không cần thiết ở mỗi lượt thực thi.
- Tái sử dụng asset, audio và kết quả trung gian hợp lệ. Chỉ tạo lại những thành phần thực sự cần thay đổi.
- Phát hiện vòng lặp sửa lỗi không hiệu quả hoặc tiêu thụ token bất thường. Khi vượt ngân sách được cấu hình, dừng an toàn, lưu tiến độ và báo cáo nguyên nhân.
- Không tự động chạy lại toàn bộ job khi chỉ một thành phần gặp lỗi.

## Nguyên tắc triển khai

- Tận dụng tối đa bốn skill, golden reference, nhân vật, asset, component, renderer và công cụ nghiên cứu, bản đồ, hình ảnh, TTS, lip sync, âm thanh hiện có.
- Không xây bốn pipeline riêng, không tạo framework hoặc renderer mới.
- Không hardcode theo một chủ đề cụ thể.
- Ưu tiên thay đổi tối thiểu, giữ pipeline cũ để có thể quay lại khi cần.
- Không mở rộng phạm vi ngoài mục tiêu.
- Codex được tự chủ lựa chọn cách thực thi trong phạm vi renderer, skill và công cụ hiện có. Không tự ý bổ sung framework, dependency lớn hoặc thay đổi kiến trúc ngoài phạm vi nhiệm vụ.
- Các tác vụ có thể xử lý ổn định bằng Python hoặc công cụ hiện có thì ưu tiên thực thi trực tiếp, không sử dụng AI không cần thiết.

## Nghiệm thu

- Chỉ kiểm thử tạo một video hoàn chỉnh với phong cách **Character Cartoon - 2D**.
- Chủ đề kiểm thử: “Tại sao bầu trời có màu xanh?”
- Sử dụng nhân vật Xeko, skill, golden reference và tài nguyên hiện có, lời thuyết trình tiếng Việt.
- Thời lượng 45–60 giây, video ngang 16:9, Full HD 1920 × 1080, 30 FPS.
- Sử dụng model và reasoning effort được cấu hình trong `.env`.
- Kiểm thử thông qua luồng Agent-first mới của VideoStudio, đúng quy trình người dùng thực tế. Không dựng video thủ công bên ngoài pipeline để làm đẹp kết quả.
- Đánh giá chất lượng hình ảnh, bố cục, chuyển động, âm thanh, lip sync, tính nhất quán nhân vật, preview từng phase, khả năng tự sửa lỗi và xuất MP4.
- Với ba phong cách còn lại, chỉ kiểm tra tích hợp skill, cấu hình, đường dẫn tài nguyên và khả năng sử dụng luồng Agent-first chung. Không chạy tạo video, sinh ảnh hoặc render để tiết kiệm token. Tôi sẽ tự kiểm thử thực tế sau.
- Không hardcode chủ đề kiểm thử hoặc xây dựng cơ chế thực thi riêng cho Character Cartoon - 2D. Kiến trúc vẫn phải hỗ trợ đầy đủ cả bốn phong cách.
- Báo cáo kết quả kiểm thử, thời gian thực thi, lượng token tiêu thụ, lỗi phát sinh và những phần chưa được nghiệm thu thực tế. Không báo thành công khi chưa có sản phẩm hợp lệ.

**Mục tiêu cuối cùng:** Người dùng nhập nội dung, chọn phong cách, Codex tự chủ hoàn thành video với chất lượng gần tương đương khi giao nhiệm vụ trực tiếp trong Codex IDE.

**Phong cách định hướng sản phẩm, AI quyết định cách thực thi, backend quản lý tiến độ và nghiệm thu kết quả.**
