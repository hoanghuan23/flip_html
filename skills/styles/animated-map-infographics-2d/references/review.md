# Kiểm duyệt

Đối chiếu từng cảnh với các khung trong `references/golden/` về cách trình bày: dòng địa danh có vạch màu, tiêu đề hai dòng với dòng 2 cùng màu tuyến, tuyến dày có mũi tên và nút trắng, nhãn đường dọc theo đường, câu chú thích dưới và thanh tiến độ. Khung phải là 16:9 với bản đồ phủ toàn khung.

Không đạt nếu:

- có panel đặc che một phần bản đồ, hoặc khung dọc;
- nền không phải ảnh từ `bake_basemap`; dùng nền sáng khi yêu cầu không nhắc "nền sáng", hoặc nền vệ tinh khi yêu cầu không nhắc "vệ tinh";
- tuyến lệch khỏi mặt đường trên nền, cắt qua mặt nước, nhà hay khu đất không có đường, hoặc không lấy từ `route_path`/`fetch_roads`;
- nút hoặc nhãn địa danh không nằm đúng vị trí của nó trên nền (vd nhãn cây cầu nằm giữa mặt hồ);
- vẽ cả hai làn của một đường đôi thành hai nét song song;
- một tuyến đổi màu giữa các cảnh, hoặc dòng 2 tiêu đề không cùng màu tuyến đang kể;
- nhãn chồng nhau, đè lên nút, bị cắt ở mép khung hoặc nhỏ hơn 22 px;
- tuyến, nút hay nhãn đè lên tiêu đề hoặc câu chú thích;
- `render_frames` báo problems (ảnh 404, lỗi JavaScript) hoặc ảnh nền không hiện;
- có dòng nguồn bản đồ trên khung ("© OpenStreetMap contributors", "OpenMapTiles", "OpenFreeMap", "Esri"…);
- toạ độ, khoảng cách hay mốc thời gian không có trong nội dung, nguồn hoặc dữ liệu công cụ;
- tổng thời lượng từ 90 giây trở lên;
- có đoạn từ 3 giây trở lên khung gần như không đổi, hoặc tuyến/điểm chính của cảnh chỉ là một chấm nhỏ ở mép khung.

Kiểm tra trên khung `render_frames` lúc đầu cảnh, lúc tuyến đang vẽ và lúc hoàn chỉnh: tuyến vẽ theo đúng hướng đi, mũi tên cùng chiều, vùng nhìn chứa trọn tuyến đang kể.
