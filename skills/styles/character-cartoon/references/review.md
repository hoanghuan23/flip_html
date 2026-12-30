# Xeko và bảng
Kiểm tra Xeko đứng trọn người ở bên trái, giữ chân, thân và đầu cố định. Chỉ tay và khẩu hình chuyển động.
Xeko phải đổi sang tư thế chỉ tay về phía bảng khi bảng dựng ý mới hoặc nhấn một giá trị, rồi trở về tư thế đứng; ảnh tư thế sinh thêm phải đúng nhận diện với `source.png`, cùng tỷ lệ và vị trí chân. Không đạt nếu Xeko giữ một tư thế suốt video.
Khẩu hình: miệng Xeko phải mở theo `mouth_states` khi có lời đọc và đóng khi ngắt nghỉ; lớp miệng nằm khít trên mặt, không lộ viền hay lệch màu. Không đạt nếu Xeko nói mà miệng không động.
Mặt bảng trắng phải rõ ràng, trống và đủ không gian cho nội dung bài học. Viền bảng hòa hợp với bối cảnh. Chữ, hình và sơ đồ hiện đúng lời đọc, gọn trong lòng bảng.
Đối chiếu bảng với các khung trong `references/golden/`: tiêu đề có vạch đỏ dọc, đỏ `#D61F3C` cho giá trị chính, xám xanh cho giá trị so sánh.
Không đạt nếu đổi ý trên bảng mà không làm mờ nội dung cũ rồi dựng dần nội dung mới (cột và vòng mọc từ 0, số đếm lên), hoặc tổng thời lượng từ 90 giây trở lên.

# Kiểm duyệt

Kiểm tra dấu hiệu nhận diện qua các pose, biểu cảm đúng nhịp, silhouette dễ đọc, chân có điểm trụ, tay giữ đúng đạo cụ và pose kết thúc khớp với cảnh tiếp theo.
