# Kiểm duyệt

Đối chiếu từng cảnh với các khung trong `references/golden/`: nền minh họa kín khung, nét viền nâu, màu pastel ấm, nhận diện Bình và An giữ nhất quán.

Liệt kê cỡ cảnh của mọi cảnh có nhân vật rồi kiểm tra. Không đạt nếu:

- ít hơn 3 cỡ cảnh khác nhau;
- một nhân vật có lời thoại mà không có cảnh cận của chính mình;
- cùng một cỡ cảnh của cùng một người lặp quá 2 cảnh liền nhau, hoặc một cỡ cảnh chiếm quá 1/3 số cảnh có nhân vật;
- cảnh cận được tạo bằng cách phóng to ảnh toàn thân hay ảnh hai người, mặt bị vỡ nét.

Khẩu hình: người đang nói phải mở miệng theo `mouth_states`, đóng khi ngắt nghỉ; người nghe giữ miệng đóng; lớp miệng khít mặt, không lộ viền hay lệch màu. Cắt cận vùng miệng ở một frame trạng thái `2` để so. Không đạt nếu nhân vật nói mà miệng không động; miệng mở nhỏ hơn miệng trong ảnh gốc hoặc để lộ miệng gốc bên dưới; ảnh gốc của người nói đã há sẵn miệng; hoặc miệng được vẽ bằng CSS, SVG hay hình khối code thay vì cắt từ ảnh sửa.

Khung xen không đạt nếu có nhãn "Ảnh minh họa do AI tạo", hoặc thẻ danh sách chỉ có chữ trơn mà không có icon hay ảnh nhỏ cho từng mục.

Phụ đề không che mặt; chữ không bị cắt ở mép khung. Không đạt nếu tổng thời lượng từ 90 giây trở lên.
