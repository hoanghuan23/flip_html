---
name: animated-map-infographics-2d
description: "Bản đồ thông tin chuyển động toàn khung 16:9 trên nền bản đồ vector tối từ OpenStreetMap, tuyến đường thật bám mặt đường, tiêu đề hai dòng và chú thích theo lời đọc."
---

# Animated Map Infographics - 2D

Video giải thích địa lý, giao thông, quy hoạch bằng bản đồ thật. Bản đồ phủ toàn
khung 1920×1080; chữ nằm trên bản đồ, không có panel che. Nền tối mặc định; nền
sáng hoặc ảnh vệ tinh chỉ khi yêu cầu nhắc tới.

## Golden references

Mở và xem kỹ các khung trong `references/golden/` trước khi lập kịch bản và trước
mỗi lần tự kiểm tra. Các khung mẫu là video dọc 9:16 trên ảnh vệ tinh: **chỉ học
cách trình bày** (dòng địa danh, tiêu đề hai dòng, tuyến dày có mũi tên và nút,
nhãn đường, chú thích, nguồn, thanh tiến độ). Không dùng khung dọc; nền chọn theo
mục Dữ liệu bản đồ; không sao chép chữ, địa danh hay đề tài của mẫu.

- `01-overview-routes.jpg`: toàn cảnh nhiều tuyến mỗi tuyến một màu, nhãn đường dọc theo đường.
- `02-detour-arrows-nodes.jpg`: tuyến vòng dày có mũi tên chỉ hướng, nút tròn ở điểm rẽ.
- `03-distance-callout.jpg`: tuyến nổi bật với chú thích khoảng cách "≈ 1 km".

## Video ngắn

Tổng lời đọc 45–60 giây, luôn dưới 90 giây. Nội dung dài thì chọn 3–5 ý địa lý
quan trọng nhất.

## Dữ liệu bản đồ (bắt buộc)

Workspace không có mạng; dùng ba công cụ của ứng dụng, chúng lưu đệm kết quả:

1. `geocode_places(names, near)`: toạ độ các địa danh, nút giao, cây cầu. Thêm
   `near` (quận, thành phố) để tránh nhầm nơi trùng tên. Không tìm thấy thì không
   tự bịa toạ độ: bỏ mốc đó hoặc ghi rõ là minh họa.
2. `bake_basemap(bbox, theme)`: chọn một bbox `[west, south, east, north]` bao
   trọn mọi cảnh (lấy từ các toạ độ vừa tra, nới thêm khoảng 15%), gọi một lần cho
   cả video. Chọn `theme` theo nội dung và brief:
   - `dark` (mặc định): bản đồ vector tối;
   - `light`: chỉ khi yêu cầu nhắc "nền sáng";
   - `satellite`: chỉ khi yêu cầu nhắc "vệ tinh" hoặc "ảnh vệ tinh" (ảnh Esri World
     Imagery đã làm tối nhẹ).
   Kết quả là ảnh 3840×2160 không chữ trong `maps/` kèm phép chiếu Web Mercator và
   dòng `attribution` phải ghi lên khung.
   `publish_asset` ảnh đó với `kind=background`.
3. `fetch_roads(names, bbox, basemap)`: hình học thật của các con đường theo tên.
   Truyền `basemap` để mỗi đoạn có sẵn `pixels` trên ảnh nền. Kết quả xếp đoạn dài
   nhất trước; đường đôi có hai làn, chỉ vẽ một làn. Cắt đúng khúc kịch bản nói
   tới, dựa vào `start`/`end` và toạ độ các mốc. `status: construction` là đường
   chưa thông xe.

Vẽ tuyến bằng `Line`/`Path` từ các điểm `pixels`, không nối thẳng giữa các mốc khi
đã có dữ liệu đường thật. Mọi dữ liệu có trước khi dựng; code cảnh không tải gì.

## Bố cục và trình bày

Ảnh nền 3840×2160 gấp đôi khung: scale 0.5 thấy toàn vùng; mỗi cảnh chọn vùng nhìn
bằng cách dịch và phóng ảnh nền cùng toàn bộ lớp tuyến trong một node chung, để
tuyến luôn khớp đường.

- **Dòng địa danh**: trên trái, chữ hoa nhỏ trắng (vd "TP HCM / THỦ THIÊM"), trước
  có vạch ngắn màu tuyến của cảnh.
- **Tiêu đề hai dòng**: ngay dưới, 64–76 px đậm; dòng 1 trắng, dòng 2 cùng màu tuyến
  đang kể.
- **Tuyến**: nét 12–16 px ở khung 1080p, đầu tròn, mỗi tuyến một màu cố định suốt
  video (xanh ngọc `#7EF0E0`, cam đỏ `#FF6B4A`, vàng `#FFE14A`, xanh lá `#7CE35A`).
  Mũi tên nhỏ dọc tuyến chỉ hướng đi; nút tròn trắng viền tối ở điểm đầu, điểm rẽ,
  điểm cuối. Tuyến phụ hoặc đã kể giảm opacity còn khoảng 35%.
- **Nhãn đường**: chữ trắng đậm 26–32 px có viền tối mảnh, đặt dọc theo hướng đường,
  không chồng nhau và không đè lên nút.
- **Chú thích khoảng cách/mốc**: đường gióng mảnh cùng màu tuyến kèm số đậm (vd "≈ 1 km"),
  chỉ dùng số có nguồn hoặc tính từ `length_km`.
- **Câu chú thích**: dưới giữa, 1–2 dòng trắng đậm 36–44 px, tóm ý lời đọc của cảnh.
- **Nguồn và tiến độ**: dòng nguồn nhỏ 22–26 px màu `#94A3B8` ở cuối khung ghi
  `attribution` của bản đồ nền (nền vệ tinh: "Ảnh vệ tinh © Esri, Maxar, Earthstar
  Geographics"), "Đường © OpenStreetMap contributors" khi có tuyến từ `fetch_roads`,
  cùng nguồn tin nếu có; dưới cùng là thanh tiến độ mảnh màu tuyến chạy theo thời
  lượng video.
- Lớp tối mờ ở mép trên và mép dưới khung (gradient từ nền) để chữ đọc rõ trên bản đồ.

## Chuyển động

Tuyến vẽ dần theo hướng đi (`end` 0→1) đúng cue lời đọc; mũi tên và nút xuất hiện
khi nét tới; nhãn fade sau khi tuyến vẽ xong. Đổi cảnh: tiêu đề và chú thích fade,
vùng nhìn pan/zoom mượt sang khu vực mới, tuyến cũ mờ dần chứ không biến mất đột
ngột. Không rung, không lắc, không bay tự do.

Không để khung đứng yên quá 3 giây (chỉ thanh tiến độ chạy là vẫn tính là đứng yên).
Khi tuyến hoặc điểm của cảnh nhỏ (một cây cầu, một toà nhà), zoom vùng nhìn sát vào
để nó chiếm phần lớn khung thay vì chỉ là một chấm nhỏ. Rải các cue theo lời đọc trong
suốt cảnh: nút, nhãn đường, chú thích khoảng cách và mốc xuất hiện lần lượt. Giữa các
cue, camera đẩy chậm (zoom 3–8%) để khung luôn có chuyển động nhẹ.

## Độ chính xác

Tuyến lấy từ OpenStreetMap là hình học đường thật; tuyến dự kiến hoặc tự phác phải
ghi "sơ đồ minh họa". Mốc thời gian, khoảng cách, tình trạng thông xe phải có trong
nội dung hoặc nguồn; không tự bịa.

Tự kiểm tra theo [review.md](references/review.md) trước mỗi lần publish.

## Motion Canvas

Dùng [engine Motion Canvas](../../render-engine/motion-canvas/SKILL.md) và
[scene contract](../../render-engine/motion-canvas/references/contract.md). Ảnh nền
dùng `Img` từ asset đã publish; tuyến, mũi tên, nút, nhãn, chữ và thanh tiến độ là
node Motion Canvas. Không dùng `MapStory`, `@flip/map`, SVG hay tile trực tuyến.
