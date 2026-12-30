# Kiểm duyệt

Đối chiếu giá trị, đơn vị, thời kỳ, nhãn và chú giải với nguồn. Kiểm tra cột từ baseline, cung theo tỷ trọng, miền trục ổn định và dự báo phân biệt rõ. Với sơ đồ, kiểm tra quan hệ và chiều mũi tên. Giữ ít nhất một nhãn, trục hoặc yếu tố mở đầu ở frame 0. Kiểm tra chữ, thứ tự xuất hiện và khoảng giữ cuối quanh từng cue.
Đối chiếu với các khung trong `references/golden/`: dòng phụ và vạch teal dưới tiêu đề, thẻ KPI viền cùng màu số chính, dòng nguồn khi có nguồn. Không đạt nếu sang cảnh mới mà không làm mờ nội dung cũ trước khi dựng nội dung mới, hoặc tổng thời lượng từ 90 giây trở lên.
Không đạt nếu: một nhãn giá trị hiện "0" hoặc "0%" khi mark của nó chưa mọc; biểu đồ chính chiếm chưa tới khoảng 60% chiều rộng vùng nội dung hoặc nửa khung bị bỏ trống; chữ nhỏ hơn 26 px ở 1080p (dòng phụ và chú thích thẻ KPI từ 28 px); video kết thúc mà không có cảnh kết luận.
