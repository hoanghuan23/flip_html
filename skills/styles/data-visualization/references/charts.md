# Hình học và chuyển động biểu đồ

## Quy tắc chung

Dùng cùng một phép ánh xạ dữ liệu cho mark, trục và nhãn. Tọa độ Motion Canvas
tính từ tâm; trên canvas 1920×1080, góc trái trên là (-960, -540).
Chừa chỗ cho tiêu đề, nhãn giá trị trên đỉnh, legend và ghi chú trước khi chia
plot area. Chọn miền trục từ toàn bộ dữ liệu sẽ xuất hiện trong cảnh, rồi giữ
miền đó cố định khi reveal. Nếu đổi miền để phân tích, phải cho thấy trục đổi.
Không dùng độ cao tối thiểu giả cho giá trị 0 hoặc nối đường qua điểm thiếu.

Với miền [min, max], `y(v) = bottom - (v-min)/(max-min)*plotHeight`.
Xử lý miền rỗng hoặc min=max bằng một miền hữu hạn có nhãn; không chia cho 0.
Ưu tiên 4–5 khoảng chia dễ đọc. Giữ đúng dấu âm, đơn vị, thứ tự thời gian và độ
chính xác nguồn. Nhãn giá trị tiền dùng định dạng Việt Nam khi phù hợp; không
đếm sai độ chính xác rồi dừng ở số khác nguồn.

## Cột: so sánh theo kỳ hoặc nhóm

- Miền trục chứa 0; cột bắt đầu ở `y(0)`. Số âm mọc xuống dưới đường 0.
- Cột cùng độ rộng, cách đều, thường rộng 120–170 px cho 5 nhóm. Chỉ bo nhẹ;
  không để phần bo làm biến dạng cột rất thấp. Không cắt mất đỉnh hoặc số trên cột.
- Dùng `createSignal(0)` cho giá trị đang hiện `v`. Với cột dương:
  `height = y(0)-y(v)`, `centerY = (y(0)+y(v))/2`, nhãn ở `y(v)-40`.
  Hoặc dùng `offset={[0,1]}` để neo đáy tại baseline.
- Reveal tuần tự theo cue từng nhóm; animate v tới giá trị đích với easing nhẹ
  không overshoot. Signal nhãn và cột phải dùng cùng giá trị, không hai timer riêng.
- Highlight cột cuối bằng ngọc khi lời đọc kết luận. Không recolor chuỗi khác
  nếu màu đã có ý nghĩa trong legend.
- Khi giữ biểu đồ qua ranh giới phase, dùng lại đúng hàm ánh xạ, baseline, miền
  trục, vị trí nhóm và giá trị cuối của phase trước. Không thay tọa độ tâm cột
  bằng tọa độ đỉnh: đáy cột phải luôn ở `y(0)`, kể cả trong fade chuyển cảnh;
  nhãn vẫn ở trên đỉnh cột. Giữ cả thẻ số, ghi chú và nguồn cho tới khi nhóm cũ
  mờ đi, tránh bố cục nhảy ngay ở khung đầu phase sau.

## Đường: xu hướng, biên lợi nhuận và dự báo

- Trục X phải thể hiện khoảng cách thời gian thật; điểm ở đúng tọa độ dữ liệu.
  Dùng polyline hoặc nội suy không overshoot. Đường cong trang trí không được
  ngụ ý điểm dữ liệu không có trong nguồn.
- `Line`/`Spline` với `end` tăng 0→1 để vẽ đường; marker và nhãn chỉ xuất hiện
  khi đường đến điểm đó. Nét chính 6–8 px, marker 14–20 px tại 1080p.
- Trục Y cho tỷ lệ phải ghi `%`. Có thể dùng miền khác 0 cho line nếu giới hạn
  trục luôn đọc được. Với hai mốc 8% và 24%, chỉ có hai quan sát: không tự tạo
  tỷ suất các năm ở giữa. Một đoạn nối thể hiện thay đổi giữa hai mốc.
- Dự báo nối từ mốc thực tế cuối cùng, dùng nét đứt và nhãn “Dự báo”. Trục Y
  bao trùm cả phần dự báo. Không biến số dự báo thành thành tích đã đạt.
- Hai đại lượng khác đơn vị không dùng chung một trục không giải thích; ưu
  tiên tách cảnh hoặc dùng hai panel có nhãn rõ ràng.

## Donut: cơ cấu của một tổng

- Chỉ dùng cho các nhóm không chồng lấp, cùng một tổng. Tổng phần trăm phải
  khớp 100% trong sai số làm tròn nguồn; không tự chuẩn hóa để che số liệu sai.
- Góc nhóm = `share/100*360`. Dùng `Circle` với `closed={false}`, `startAngle`,
  `endAngle` và stroke riêng cho từng cung; bắt đầu ở -90°, cộng dồn góc theo
  thứ tự legend. `size` là đường kính đường tâm nét, không phải bán kính.
- Ở 1080p, bán kính ngoài khoảng 260–290 px, bề dày vòng khoảng 85–100 px.
  Dùng đầu nét phẳng, vạch phân cách mảnh màu nền; không thêm khoảng hở lớn
  hay đầu bo làm góc thị giác sai tỷ lệ.
- Animate `endAngle` tới góc kết thúc từng nhóm; legend nhóm đó fade in theo
  cue. Giữ vòng tròn chưa giới thiệu ở trạng thái trống hoặc màu nền.
- Tổng nằm trong tâm, đơn vị bên dưới; legend ở phải gồm swatch, tên và phần
  trăm căn phải. Với ví dụ tham khảo: trực tuyến ngọc 55%, cửa hàng xanh 30%,
  dịch vụ khác tím 15%, tổng 80 tỷ đồng. Không gán tổng 80 cho một câu chuyện khác.

## Con số kết luận

Một số lớn, một nhãn ngắn. Counter tới số chính xác rồi giữ ổn định. Đường/mũi
tên tăng trưởng phía sau chỉ là phụ trợ có tương phản thấp; nếu không có trục
thì không trình bày nó như đường dữ liệu định lượng. Có thể zoom nhóm số từ
1→1.04 trong 0.6–0.9 giây, giữ nhãn và ghi chú trong safe area.

Tăng từ 10 lên 80 là **gấp 8 lần**, tương đương **+700%** so với mốc đầu:
`(80/10-1)*100`. Không ghi +800%. Từ 8% lên 24% là **+16 điểm phần trăm**;
nếu nói tăng tương đối thì là +200%. Dùng cách diễn đạt đúng lời đọc và có cơ sở.

## Nhịp chuyển động

Đặt cue từ voice timing đã đo, không lấy số từ ví dụ làm lịch cố định. Gợi ý
khi đủ thời gian: tiêu đề/trục 0.3–0.5 s; mỗi mark 0.6–1.0 s; legend 0.2–0.35 s;
kết luận giữ 0.8–1.5 s. Ưu tiên đủ thời gian đọc khi phase ngắn; giảm số lần
chuyển động thay vì nén nhiều chart vào một cảnh. Dùng `yield*`/`all()`/`chain()`
hoặc tween đã join; tổng thời gian chờ và animation không vượt phase duration.
