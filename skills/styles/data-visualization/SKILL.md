---
name: data-visualization
description: Create premium animated charts and data stories with a deep navy background, blue and teal marks, precise scales and narration-led reveals. Use this visual style for business reports, economic explainers and quantitative comparisons rendered with Motion Canvas TypeScript/TSX.
---

# Premium Animated Data Visualization

Thiết kế đồ họa dữ liệu hiện đại, rõ ràng và chuyên nghiệp như video phân tích
kinh tế, tài chính và diễn giải thông tin. Chọn biểu đồ, sơ đồ, infographic hoặc
timeline theo dữ kiện người dùng cung cấp. Tài nguyên ảnh dùng để minh họa.
Không sao chép giao diện chat, viền thẻ trắng, nút tải xuống, thanh tua hoặc chữ
“SCENE” trong ảnh vào khung video.

## Ngôn ngữ hình ảnh

- Nền navy sâu `#141824`, phủ toàn khung. Mặt phẳng sạch, không texture hoặc HUD.
- Xanh dương `#2860E8` cho chuỗi chính; xanh ngọc `#2ACDB5` cho điểm kết luận,
  kỳ gần nhất hoặc nhóm nổi bật. Tím `#A78BFA` cho nhóm thứ ba khi cần.
  Giữ ý nghĩa màu nhất quán; legend dùng đúng màu của mark tương ứng.
- Trắng `#F8FAFC` cho tiêu đề và số chính; xám xanh `#94A3B8` cho trục, năm,
  đơn vị và nhãn phụ; lưới `#334155` mảnh, nét đứt, nằm sau dữ liệu.
- Font `Inter` hỗ trợ tiếng Việt. Ở 1920×1080: tiêu đề 56–68 px, số trên cột
  48–60 px, nhãn trục/legend 34–42 px, đơn vị/ghi chú 28–32 px, con số kết luận
  180–240 px. Dùng weight 600–700 cho số và tiêu đề, 400–500 cho nhãn.
- Bố cục thoáng: safe margin 96 px, một thông điệp chính mỗi cảnh. Tiêu đề ở
  trên trái, biểu đồ chiếm phần giữa, đơn vị và nguồn nếu có đặt gọn bên dưới.
  Cột bo nhẹ 16–24 px ở kích thước 1080p; không viền đen dày, bóng nặng hay 3D.
- Khung mặc định 1920×1080, 16:9, 30 FPS. Kích thước hoặc FPS do người dùng chỉ
  định được ưu tiên; ứng dụng quản lý cấu hình render.

## Golden references

Mở và xem kỹ các khung trong `references/golden/` trước khi lập kịch bản và trước
mỗi lần tự kiểm tra. Đây là chuẩn về bố cục, màu, thứ bậc chữ và loại biểu đồ;
không sao chép chữ, số liệu hay đề tài của khung mẫu.

- `01-concept-diagram.jpg`: sơ đồ khái niệm có thẻ nút viền màu và mũi tên.
- `02-bars-with-kpi.jpg`: cột so sánh bên trái, hai thẻ KPI bên phải, dải kết luận dưới.
- `03-donut-share.jpg`: donut cơ cấu, legend kèm phần trăm, thẻ phụ viền màu.
- `04-kpi-cards.jpg`: ba thẻ KPI viền xanh dương/teal/tím, số lớn cùng màu viền.
- `05-columns-milestone.jpg`: cột có nhãn trong cột và thẻ mốc bên phải.
- `06-diverging-bars.jpg`: thanh ngang hai chiều quanh trục 0, thẻ kết luận dưới.

## Mẫu trình bày

- **Tiêu đề**: tiêu đề trắng đậm trên trái, ngay dưới là một dòng phụ nhỏ màu xám
  `#94A3B8` mô tả thước đo/kỳ, kèm một vạch ngắn màu teal `#2ACDB5` dưới tiêu đề.
- **Thẻ KPI**: mỗi chỉ số một thẻ nền tối bo góc, viền mảnh cùng màu với số chính
  (xanh dương, teal hoặc tím theo vai trò); số chính lớn, dưới là dòng thay đổi so
  với kỳ trước và chú thích nhỏ.
- **Nguồn**: khi lời đọc hoặc dữ liệu có nguồn, ghi một dòng nguồn nhỏ màu xám ở
  cuối khung (vd "Nguồn: Cục Thống kê"). Không bịa nguồn.
- **Thanh ngang hai chiều**: giá trị âm/dương dùng thanh ngang quanh trục 0 ở giữa,
  nhãn hạng mục bên trái, giá trị có dấu ở đầu thanh.
- **Lấp đầy khung**: vùng nội dung là toàn bộ khung trừ safe margin 96 px. Biểu đồ
  chính chiếm ít nhất khoảng 60% chiều rộng vùng nội dung; phần còn lại đặt thẻ KPI,
  thẻ mốc hoặc thẻ kết luận như `02-bars-with-kpi.jpg` và `06-diverging-bars.jpg`.
  Một hàng thẻ KPI dàn đều cả chiều ngang vùng nội dung, mỗi thẻ cao ít nhất
  khoảng 260 px. Không để biểu đồ dồn một góc và bỏ trống nửa khung.
- **Cỡ chữ tối thiểu ở 1080p**: dòng phụ dưới tiêu đề và chú thích trong thẻ KPI
  từ 28 px, dòng nguồn từ 26 px; không chữ nào nhỏ hơn 26 px.
- **Nhãn giá trị**: nhãn số của cột, thanh hay cung chỉ hiện khi mark đó bắt đầu
  mọc và đếm lên cùng hình. Trước đó ẩn hẳn; không hiện "0" hay "0%" cho mark chưa
  dựng, vì người xem sẽ đọc thành số liệu thật.
- **Cảnh kết (bắt buộc)**: cảnh cuối là một con số kết luận lớn 180–240 px hoặc một
  câu kết luận ngắn, kèm dòng nguồn; không kết thúc video ngay ở một biểu đồ.

## Chuyển cảnh (bắt buộc)

Khi sang ý hoặc cảnh mới: làm mờ toàn bộ nội dung cũ (giảm opacity hoặc fade out),
rồi dựng nội dung mới từ trống theo cue lời đọc. Không thay cả khung bằng một hard
cut và không để nội dung cũ chồng lên nội dung mới.

## Video ngắn

Tổng lời đọc 45–60 giây, luôn dưới 90 giây. Dữ liệu nhiều thì chọn 3–5 chỉ số hoặc
ý quan trọng nhất; không nhồi mọi số liệu nguồn vào video.

## Kể chuyện bằng dữ liệu

Đọc [planning.md](references/planning.md) khi lập kịch bản; đọc
[charts.md](references/charts.md) để dựng hình học và chuyển động biểu đồ.

1. Trích dữ liệu, đơn vị, kỳ thời gian và quan hệ được lời đọc xác nhận. Phân biệt
   giá trị thực tế, giá trị tính toán và dự báo. Thiếu số liệu thì dùng so sánh
   định tính hoặc ghi rõ chưa có dữ liệu; không tự bịa chuỗi số cho đẹp hình.
2. Chọn cột để so sánh, đường để diễn tả xu hướng, donut cho cơ cấu một tổng,
   và số lớn cho một kết luận. Chọn trục và tỷ lệ trước khi tạo animation.
3. Cho tiêu đề/trục xuất hiện trước, sau đó mở dữ liệu đúng cue lời đọc: cột mọc
   từ baseline, đường được vẽ dần, cung donut lần lượt hiện, số đếm tới giá trị.
   Không cho toàn bộ dữ liệu tương lai xuất hiện ngay ở đầu cảnh.
4. Giữ lại dữ liệu đã giới thiệu để người xem so sánh. Dừng ở trạng thái hoàn
   chỉnh đủ lâu để đọc. Chỉ highlight hoặc zoom nhẹ khi lời đọc đưa ra kết luận;
   không rung camera, nảy cột hoặc thêm trang trí không mang thông tin.
5. Kiểm tra frame đầu, giữa, cuối và các cue dữ liệu: chữ không chồng/cắt,
   cột/điểm/cung tỷ lệ đúng, nhãn khớp hình học, màu không đổi nghĩa. Thử tua
   ngược và replay; kiểm tra kỹ thuật không thay thế việc xem frame thực tế.

## Motion Canvas

Đây là style; dùng [engine Motion Canvas](../../render-engine/motion-canvas/SKILL.md)
và [scene contract](../../render-engine/motion-canvas/references/contract.md) để
viết module TSX. Toàn bộ chart, nhãn, legend và infographic được dựng bằng node,
path và text của thư viện Motion Canvas chính thức. Với từng vật thể minh họa,
AI tự chọn render_mode png hoặc code theo độ chi tiết và chuyển động, giữ thống
nhất bảng màu và nét vẽ. Ảnh đính kèm theo vai trò trong kịch bản.
Không dùng SVG hoặc video ngoài.

Khi renderer yêu cầu, trả JSON `{"code":"...module TSX hoàn chỉnh..."}`. Không
viết HTML/player/project config. Dùng signal chung để điều khiển đồng thời giá
trị đếm và hình học; mọi thread hữu hạn, được join, có thể seek xác định theo
thời gian. Animation phải nằm trong thời lượng phase đã đồng bộ lời đọc thực tế.

Ví dụ chạy được: [revenue-bars.tsx](examples/revenue-bars.tsx). Đây là cảnh minh
họa 8 giây với dữ liệu mẫu, không phải dữ liệu mặc định cho video
khác. Thay dữ liệu và cue theo kịch bản; không kéo cảnh ngắn thành 8 giây.
