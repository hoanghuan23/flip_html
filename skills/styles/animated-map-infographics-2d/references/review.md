# Kiểm duyệt

Đối chiếu từng cảnh với các khung trong `references/golden/` về cách trình bày: dòng địa danh có vạch màu, tiêu đề hai dòng với dòng 2 cùng màu tuyến, tuyến dày có mũi tên và nút trắng, nhãn đường dọc theo đường, câu chú thích dưới, dòng nguồn và thanh tiến độ. Khung phải là 16:9 với bản đồ phủ toàn khung.

Không đạt nếu:

- có panel đặc che một phần bản đồ, hoặc dùng ảnh vệ tinh, hoặc khung dọc;
- nền không phải ảnh từ `bake_basemap`, hoặc dùng nền sáng khi brief không yêu cầu;
- tuyến lệch khỏi mặt đường trên nền, hoặc nối thẳng giữa các mốc khi đã có dữ liệu `fetch_roads`;
- vẽ cả hai làn của một đường đôi thành hai nét song song;
- một tuyến đổi màu giữa các cảnh, hoặc dòng 2 tiêu đề không cùng màu tuyến đang kể;
- nhãn chồng nhau, đè lên nút, bị cắt ở mép khung hoặc nhỏ hơn 22 px;
- thiếu dòng "© OpenStreetMap contributors";
- toạ độ, khoảng cách hay mốc thời gian không có trong nội dung, nguồn hoặc dữ liệu công cụ;
- tổng thời lượng từ 90 giây trở lên.

Kiểm tra frame lúc tuyến đang vẽ và lúc hoàn chỉnh: tuyến vẽ theo đúng hướng đi, mũi tên cùng chiều, vùng nhìn chứa trọn tuyến đang kể.
