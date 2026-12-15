# PLAN: Xây dựng chức năng Cải tiến Skill từ lịch sử chỉnh sửa HTML Animation

## 1. Mục tiêu

Xây dựng chức năng **Cải tiến Skill**, cho phép AI phân tích những thay đổi giữa kết quả video ban đầu và kết quả video hiện tại dựa trên lịch sử chat chỉnh sửa các Phase HTML Animation.

AI tổng hợp và liệt kê những thay đổi lớn. Người dùng lựa chọn những thay đổi muốn giữ lại thông qua chat. Sau đó, AI đồng bộ các thay đổi được lựa chọn vào Skill gốc để tái sử dụng cho những lần tạo video tiếp theo.

Mục tiêu là giúp Skill ngày càng hoàn thiện thông qua quá trình sử dụng và chỉnh sửa video thực tế, giảm việc người dùng phải lặp lại các yêu cầu chỉnh sửa ở những video sau.

## 2. Bổ sung giao diện

### 2.1. Nút Cải tiến Skill

- Tên nút: **Cải tiến Skill**.
- Icon: Sparkles.
- Vị trí: Bên trái nút “Xuất video” tại khu vực Preview HTML Animation.
- Thiết kế đồng nhất với giao diện hiện tại.
- Chỉ cho phép sử dụng khi đã có kết quả HTML Animation và không có tiến trình chỉnh sửa HTML Animation đang chạy.

### 2.2. Khung chat Cải tiến Skill

Khi người dùng bấm nút “Cải tiến Skill”, hệ thống mở một khung chat riêng.

Khung chat bao gồm:

- Tiêu đề: Cải tiến Skill.
- Tên Skill đang được sử dụng để tạo video hiện tại.
- Khu vực hiển thị nội dung phân tích và phản hồi của AI.
- Ô nhập nội dung chat.
- Nút gửi tin nhắn.
- Nút đóng khung chat.

Khung chat này chỉ phục vụ việc phân tích, trao đổi và cập nhật Skill gốc, không trực tiếp chỉnh sửa các Phase HTML Animation hiện tại.

Không cần thiết kế checkbox hoặc giao diện lựa chọn phức tạp. Người dùng lựa chọn các mục cần cập nhật bằng cách chat trực tiếp với AI.

## 3. Thu thập dữ liệu đầu vào

Khi người dùng mở chức năng Cải tiến Skill, hệ thống tự động xác định và thu thập:

### 3.1. Skill gốc

- ID của Skill được sử dụng để tạo video.
- Nội dung Skill tại thời điểm tạo video ban đầu, nếu có lưu.
- Nội dung Skill hiện tại trong hệ thống.

Sử dụng ID để xác định chính xác Skill cần cập nhật, không xác định chỉ dựa vào tên Skill.

### 3.2. Lịch sử chat chỉnh sửa các Phase HTML Animation

Thu thập toàn bộ lịch sử chat chỉnh sửa HTML Animation thuộc video hiện tại, bao gồm:

- Phase được chỉnh sửa.
- Yêu cầu chỉnh sửa của người dùng.
- Phản hồi và kết quả chỉnh sửa của AI.
- Thứ tự các lần chỉnh sửa.
- Trạng thái chỉnh sửa thành công hoặc thất bại, nếu có.

Đây là nguồn dữ liệu chính để AI phân tích những thay đổi.

### 3.3. Dữ liệu HTML Animation

- HTML Animation ban đầu của các Phase trước khi chỉnh sửa, nếu có lưu.
- HTML Animation hiện tại của các Phase.

Dữ liệu này được sử dụng để đối chiếu và xác minh những thay đổi đã thực sự được áp dụng.

Không cần tạo lại video từ Skill gốc, không cần sinh lại ảnh PNG và không cần xuất video mới để thực hiện việc so sánh.

## 4. Logic AI phân tích sự thay đổi

### 4.1. Nguyên tắc phân tích

AI sử dụng lịch sử chat chỉnh sửa các Phase HTML Animation để xác định những thay đổi giữa kết quả video ban đầu và kết quả video hiện tại.

AI cần xác định:

- Trạng thái trước khi chỉnh sửa.
- Những yêu cầu thay đổi của người dùng.
- Trạng thái cuối cùng sau khi chỉnh sửa.
- Những thay đổi lớn có khả năng tái sử dụng trong Skill gốc.

Không đơn thuần tóm tắt lại lịch sử chat.

### 4.2. Tổng hợp thay đổi cuối cùng

Nếu một thuộc tính được chỉnh sửa nhiều lần, AI phải tổng hợp thành một thay đổi duy nhất, phản ánh kết quả cuối cùng.

Ví dụ lịch sử chỉnh sửa:

- Lần 1: Đổi màu chủ đạo từ vàng sang xanh dương.
- Lần 2: Đổi màu xanh dương sang trắng.
- Lần 3: Tăng kích thước chữ.
- Lần 4: Khôi phục kích thước chữ ban đầu.
- Lần 5: Thêm hiệu ứng xoay camera.
- Lần 6: Giảm tốc độ xoay camera.

Kết quả AI phân tích:

1. Màu sắc chủ đạo: Từ vàng sang trắng.
2. Chuyển động camera: Từ camera cố định sang camera xoay chậm quanh đối tượng.

Không liệt kê màu xanh dương vì đây là trạng thái trung gian đã bị thay thế.

Không liệt kê thay đổi kích thước chữ vì kết quả cuối cùng đã được khôi phục về trạng thái ban đầu.

### 4.3. Loại bỏ những thay đổi không còn hiệu lực

AI không đưa vào danh sách:

- Những yêu cầu chỉnh sửa chưa được thực hiện.
- Những chỉnh sửa thất bại.
- Những thay đổi đã bị hủy bỏ.
- Những thay đổi đã được khôi phục về trạng thái ban đầu.
- Những thay đổi trùng lặp.
- Những thay đổi nhỏ không có ý nghĩa đối với việc tái sử dụng Skill.

Nếu thiếu dữ liệu để xác minh một thay đổi, AI cần ghi rõ thay đổi đó chưa được xác minh, không tự khẳng định đã áp dụng thành công.

### 4.4. Nhóm các thay đổi liên quan

Nếu nhiều Phase có cùng một thay đổi về phong cách hoặc kỹ thuật, AI cần gộp thành một mục chung.

Ví dụ:

- Phase 1: Đổi nền sang trắng.
- Phase 2: Đổi nền sang trắng.
- Phase 3: Đổi nền sang trắng.

AI chỉ cần liệt kê một mục:

**1. Màu sắc nền: Chuyển từ nền màu vàng sang nền màu trắng.**

Nếu thay đổi chỉ áp dụng cho một Phase hoặc một nhóm Phase nhất định, AI ghi rõ phạm vi để người dùng cân nhắc trước khi đồng bộ.

### 4.5. Phân loại nội dung thay đổi

AI có thể phân tích các nhóm thay đổi sau, không giới hạn trong danh sách cố định:

- Màu sắc chủ đạo.
- Màu sắc nền.
- Phong cách thiết kế.
- Bố cục trình bày.
- Hình thức minh họa.
- Typography.
- Chuyển động camera.
- Hiệu ứng animation.
- Tốc độ chuyển động.
- Hiệu ứng chuyển cảnh.
- Cách xuất hiện của đối tượng.
- Cách hiển thị chú thích.
- Đồng bộ animation với lời đọc.
- Kỹ thuật dựng HTML, CSS, JavaScript.
- Các quy tắc khác được phát hiện từ lịch sử chỉnh sửa.

## 5. Định dạng phản hồi đầu tiên của AI

Ngay khi khung chat Cải tiến Skill được mở, hệ thống tự động gửi dữ liệu cần thiết cho AI để phân tích.

Người dùng không cần nhập câu lệnh yêu cầu phân tích.

AI trả về danh sách các thay đổi lớn, được đánh số thứ tự rõ ràng để người dùng dễ lựa chọn.

Ví dụ:

---

Tôi đã phân tích lịch sử chỉnh sửa các Phase HTML Animation của video hiện tại và phát hiện 5 thay đổi chính:

**1. Màu sắc chủ đạo**

- Trước: Sử dụng màu vàng làm màu sắc chủ đạo.
- Hiện tại: Sử dụng màu trắng làm màu sắc chủ đạo.

**2. Chuyển động camera**

- Trước: Camera cố định.
- Hiện tại: Camera xoay nhẹ quanh đối tượng để thể hiện cấu trúc 3D.

**3. Hiệu ứng tháo lắp**

- Trước: Các bộ phận xuất hiện đồng thời.
- Hiện tại: Các bộ phận được tách ra và lắp lại theo trình tự.

**4. Phong cách chú thích**

- Trước: Chú thích bằng văn bản thông thường.
- Hiện tại: Sử dụng đường dẫn mảnh kết nối chú thích với đối tượng tương ứng.

**5. Tốc độ animation**

- Trước: Chuyển động nhanh và đột ngột.
- Hiện tại: Chuyển động chậm, mượt mà và dễ quan sát.

Bạn muốn cập nhật những mục nào vào Skill gốc?

---

Nội dung phản hồi cần ngắn gọn, tập trung vào những thay đổi thực tế, không giải thích dài dòng hoặc tự đề xuất những thay đổi không xuất hiện trong quá trình chỉnh sửa video.

## 6. Người dùng lựa chọn nội dung cập nhật

Người dùng có thể chat trực tiếp với AI bằng ngôn ngữ tự nhiên.

Ví dụ:

- Cập nhật mục 1, 2.
- Đồng bộ mục 1, 3, 5 vào Skill gốc.
- Cập nhật tất cả.
- Cập nhật tất cả trừ mục 4.
- Chỉ cập nhật phần màu sắc và chuyển động camera.
- Cập nhật mục 1 nhưng ưu tiên màu trắng thay vì bắt buộc sử dụng màu trắng.
- Giải thích rõ hơn mục 3.
- Phân tích lại mục 2.

AI cần hiểu chính xác các mục mà người dùng đang đề cập trong danh sách phân tích.

Các mục đã được đánh số phải giữ nguyên định danh trong phiên chat để tránh cập nhật nhầm nội dung.

Khi người dùng chỉ yêu cầu giải thích hoặc trao đổi thêm, AI không được tự động cập nhật Skill.

Khi người dùng đưa ra yêu cầu cập nhật rõ ràng, AI tiến hành đồng bộ trực tiếp các mục được lựa chọn.

Không bắt buộc thêm bước xác nhận nếu yêu cầu đã rõ ràng.

## 7. Logic đồng bộ vào Skill gốc

### 7.1. Xác định đúng Skill

Hệ thống sử dụng Skill ID gắn với video hiện tại để xác định Skill cần cập nhật.

Không tạo một Skill mới khi người dùng yêu cầu cải tiến Skill gốc.

### 7.2. Chuyển đổi thay đổi thành chỉ dẫn tái sử dụng

AI không sao chép nguyên văn lịch sử chat vào Skill.

AI cần chuyển đổi những thay đổi được lựa chọn thành các chỉ dẫn, quy tắc hoặc phương pháp có thể tái sử dụng khi tạo video mới.

Ví dụ người dùng lựa chọn:

**Mục 1: Màu sắc chủ đạo từ vàng sang trắng.**

Nội dung Skill trước cập nhật:

“Sử dụng màu vàng làm màu sắc chủ đạo khi minh họa đối tượng kỹ thuật 3D.”

Nội dung Skill sau cập nhật:

“Ưu tiên sử dụng màu trắng làm màu sắc chủ đạo khi minh họa đối tượng kỹ thuật 3D.”

Không lưu các nội dung mang tính riêng biệt của video như số thứ tự Phase, tên đối tượng cụ thể hoặc chủ đề video, trừ khi người dùng yêu cầu rõ ràng.

### 7.3. Cập nhật đúng vị trí trong Skill

AI đọc nội dung Skill hiện tại và thực hiện:

- Nếu đã có quy tắc tương ứng: Chỉnh sửa hoặc thay thế quy tắc đó.
- Nếu chưa có quy tắc tương ứng: Bổ sung vào phần phù hợp.
- Nếu có quy tắc trùng lặp: Hợp nhất nội dung.
- Nếu có quy tắc mâu thuẫn trực tiếp với thay đổi được chọn: Điều chỉnh quy tắc liên quan để tránh xung đột.

Không ghi thêm quy tắc mới một cách máy móc khiến Skill chứa nhiều chỉ dẫn mâu thuẫn.

### 7.4. Bảo toàn nội dung Skill

Chỉ cập nhật những nội dung liên quan đến các mục mà người dùng lựa chọn.

Không được:

- Viết lại toàn bộ Skill.
- Tự ý thay đổi phong cách gốc.
- Xóa các quy tắc không liên quan.
- Đồng bộ những mục người dùng không lựa chọn.
- Tự ý bổ sung các cải tiến ngoài yêu cầu.
- Thay đổi kết quả HTML Animation hiện tại.

Ưu tiên sử dụng cơ chế cập nhật từng phần thay vì ghi đè toàn bộ nội dung Skill.

### 7.5. Lưu Skill

Sau khi xử lý nội dung:

- Kiểm tra tính hợp lệ của Skill sau cập nhật.
- Lưu nội dung mới vào đúng Skill gốc.
- Đảm bảo các lần tạo video tiếp theo sử dụng nội dung Skill mới nhất.
- Lưu bản sao nội dung Skill trước cập nhật để có thể khôi phục khi cần.

Nếu Skill đã bị chỉnh sửa bởi một tiến trình khác trong lúc khung chat đang mở, cần đọc lại nội dung mới nhất trước khi cập nhật để tránh ghi đè mất dữ liệu.

## 8. Phản hồi sau khi cập nhật

Sau khi hệ thống lưu Skill thành công, AI phản hồi trong khung chat.

Ví dụ:

---

**Đã cập nhật Skill thành công.**

Skill: 3D Technical Animation.

Các nội dung đã đồng bộ:

**1. Màu sắc chủ đạo**

Ưu tiên sử dụng màu trắng thay cho màu vàng.

**2. Chuyển động camera**

Ưu tiên camera xoay nhẹ quanh đối tượng để thể hiện cấu trúc 3D.

Các nội dung khác của Skill được giữ nguyên.

Những thay đổi này sẽ được áp dụng cho các lần tạo video tiếp theo.

---

Người dùng có thể tiếp tục chat để cập nhật thêm các mục còn lại mà không cần đóng và mở lại khung chat.

AI chỉ thông báo cập nhật thành công khi hệ thống đã thực sự lưu thành công nội dung Skill.

## 9. Xử lý các trường hợp đặc biệt

### 9.1. Chưa có lịch sử chỉnh sửa

AI phản hồi:

“Video hiện tại chưa có lịch sử chỉnh sửa HTML Animation. Chưa phát hiện thay đổi nào để cải tiến Skill.”

Không tự tạo ra các đề xuất thay đổi.

### 9.2. Không có thay đổi đáng kể

AI thông báo chưa phát hiện thay đổi có ý nghĩa để đồng bộ vào Skill gốc.

### 9.3. Người dùng chọn mục không tồn tại

AI thông báo mục không hợp lệ và yêu cầu người dùng lựa chọn lại.

### 9.4. Mục đã được đồng bộ

AI nhận biết mục đã được cập nhật, tránh bổ sung trùng lặp vào Skill.

### 9.5. Không xác định được Skill gốc

AI thông báo không tìm thấy Skill tương ứng.

Không tự ý cập nhật sang Skill khác.

### 9.6. Lỗi lưu Skill

AI thông báo cập nhật thất bại, giữ nguyên Skill trước đó và cho phép người dùng thử lại.

### 9.7. Có chỉnh sửa HTML Animation mới

Khi video tiếp tục được chỉnh sửa sau lần phân tích trước, chức năng Cải tiến Skill cần sử dụng lịch sử và kết quả mới nhất khi thực hiện phân tích lại.

Không sử dụng danh sách thay đổi cũ để đại diện cho kết quả video mới.

## 10. Luồng xử lý tổng thể

1. Người dùng chọn Skill và tạo video.
2. Hệ thống tạo các Phase HTML Animation.
3. Người dùng chat chỉnh sửa các Phase HTML Animation.
4. Hệ thống lưu lịch sử chỉnh sửa và kết quả tương ứng.
5. Người dùng bấm nút Cải tiến Skill.
6. Hệ thống mở khung chat.
7. Hệ thống cung cấp lịch sử chỉnh sửa, Skill gốc và dữ liệu HTML Animation cần thiết cho AI.
8. AI phân tích và tổng hợp những thay đổi cuối cùng.
9. AI trả về danh sách thay đổi được đánh số.
10. Người dùng chat lựa chọn các mục muốn cập nhật.
11. AI chuyển đổi các mục được chọn thành chỉ dẫn có tính tái sử dụng.
12. AI cập nhật các phần tương ứng trong Skill gốc.
13. Hệ thống lưu Skill.
14. AI thông báo kết quả cập nhật.
15. Những lần tạo video tiếp theo sử dụng Skill đã được cải tiến.

## 11. Yêu cầu nghiệm thu

- Nút Cải tiến Skill xuất hiện bên trái nút Xuất video.
- Bấm nút sẽ mở khung chat riêng.
- AI tự động phân tích lịch sử chat chỉnh sửa các Phase HTML Animation.
- AI xác định được sự khác biệt giữa kết quả ban đầu và kết quả hiện tại.
- AI tổng hợp được những thay đổi lớn và đánh số từng mục.
- AI loại bỏ các thay đổi trung gian, thất bại hoặc đã bị hoàn tác.
- Người dùng lựa chọn các mục cần đồng bộ hoàn toàn bằng chat.
- AI chỉ cập nhật những mục được người dùng lựa chọn.
- Nội dung được cập nhật vào đúng Skill gốc.
- Các quy tắc không liên quan được giữ nguyên.
- Không phát sinh các quy tắc trùng lặp hoặc mâu thuẫn do cập nhật.
- Không làm thay đổi video hiện tại.
- Không cần tạo lại video để phân tích.
- Skill sau cập nhật có thể được tái sử dụng ngay trong những lần tạo video tiếp theo.
- Không ảnh hưởng đến quy trình tạo video, chỉnh sửa Phase HTML Animation và xuất video hiện có.

## 12. Nguyên tắc triển khai

Tận dụng tối đa hệ thống chat chỉnh sửa Phase HTML Animation và cơ chế quản lý Skill hiện có.

Không xây dựng lại pipeline tạo video.

Không phát sinh thêm các bước xử lý không cần thiết.

Chức năng Cải tiến Skill cần hoạt động theo đúng nguyên tắc:

**Lịch sử chỉnh sửa → Phân tích thay đổi → Liệt kê các mục → Người dùng lựa chọn bằng chat → Đồng bộ Skill gốc → Tái sử dụng.**

Người dùng là người quyết định những kiến thức nào được lưu vào Skill. AI chỉ đóng vai trò phân tích, tổng hợp, khái quát hóa và thực hiện cập nhật theo yêu cầu.