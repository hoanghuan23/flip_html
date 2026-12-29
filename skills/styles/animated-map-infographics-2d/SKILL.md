---
name: animated-map-infographics-2d
description: "Đồ họa bản đồ thông tin phẳng, hiện đại, lấy dữ liệu địa lý làm trung tâm và kết hợp ảnh minh họa người dùng tải lên để tạo nhịp kể trực quan."
---

# Animated Map Infographics - 2D

Đồ họa bản đồ thông tin phẳng, hiện đại, lấy dữ liệu địa lý làm trung tâm và kết hợp ảnh minh họa người dùng tải lên để tạo nhịp kể trực quan.

## Visual rules
{
  "style": "infographic bản đồ đô thị phẳng, tối giản, biên tập và giàu thông tin",
  "map_base": "Nền trắng ngà hoặc xanh xám rất nhạt; đường phố là các nét mảnh; sông, hồ và vùng cây xanh dùng mảng xanh xám dịu",
  "zones": "Vùng địa lý dùng mảng màu bán trong suốt, đường viền 2–4 px, hình dạng bám theo bản đồ và không che mất cấu trúc nền",
  "routes": "Tuyến đường là nét liền nổi bật, có thể dùng mũi tên nhỏ hoặc điểm nút; tránh hiệu ứng phát sáng",
  "labels": "Nhãn đặt theo hướng đường hoặc theo tâm khu vực, có khoảng thở và thứ bậc kích thước rõ",
  "icons": "Biểu tượng giao thông, phương tiện và địa điểm dùng hình khối đơn sắc hoặc nét viền gọn",
  "uploaded_images": "Ảnh người dùng tải lên được xử lý như sticker hoặc cutout phẳng, viền mảnh, không phá vỡ hệ màu",
  "texture": "Có thể thêm nhiễu giấy cực nhẹ hoặc lớp hạt mờ, nhưng không dùng texture nặng"
}

## Motion Canvas animation adaptation
{
  "principles": "Chuyển động có mục đích, mô phỏng cách dữ liệu được đọc trên bản đồ",
  "map_reveal": "cho nền bản đồ xuất hiện bằng wipe hoặc fade nhẹ",
  "zones": "vùng phủ hiện bằng opacity và scale nhỏ; đường biên vẽ theo path",
  "routes": "tuyến đường được reveal bằng trim path hoặc stroke animation; điểm nút xuất hiện sau tuyến",
  "labels": "nhãn fade hoặc slide rất ngắn theo hướng của khu vực, không rung và không bay tự do",
  "icons": "biểu tượng pop-in nhẹ với overshoot tiết chế",
  "uploaded_images": "ảnh minh họa xuất hiện sau lớp dữ liệu liên quan, dùng scale/fade hoặc parallax rất nhỏ",
  "transitions": "chuyển cảnh bằng pan, zoom bản đồ hoặc match-cut theo tuyến; giữ cảm giác biên tập",
  "timing": "ưu tiên nhịp đều, các lớp thông tin chính cách nhau đủ để đọc; tránh chuyển động đồng thời quá nhiều",
  "renderer": "thiết kế tương thích với Motion Canvas, ưu tiên vector, path, opacity, clipping và transform"
}

## Editorial map stories

Use the Hanoi reference composition as the default: a navy `#092843` information
panel on the left (36%) and a light geographic map on the right (64%). Replace all
copy, values and geography with the current topic. Set `map.layout="editorial"`,
`map.header` and each phase's `map_card`. The trusted `MapStory` component in
`@flip/map` owns the layout and projection; animate its progress and shared camera.

For routes changing over time, plan source-backed route segments and phase
`map_stage` years. Python geocodes the named areas, prepares a cached GeoJSON
schematic, and selects all segments visible by that stage. Keep existing segments
visible while revealing new ones; preserve each route's ID and color. Operating
routes use solid strokes and planned routes use dashed strokes. A route-only brief
does not require station locations, station counts or TOD illustrations. Preserve
the distinction between a planning milestone and a confirmed construction date.

Use source quotations for the ordered places and the stage year. A schematic
joining geocoded places must be labelled as illustrative; it does not claim exact
rail alignment. Missing details are researched or explicitly omitted, never filled
with invented coordinates or arbitrary years. All resources are prepared before
rendering; generated animation code never fetches data.

Apply these visual rules to the screenplay subjects. Do not repeat the Studio sample scene.
