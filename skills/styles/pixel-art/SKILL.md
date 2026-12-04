---
name: pixel-art
description: "Phong cách pixel art cổ điển với khối màu vuông rõ nét, bảng màu rừng núi lạnh pha điểm nhấn rực rỡ, tạo cảm giác phiêu lưu ấm áp và giàu chiều sâu."
---

# pixel art

Phong cách pixel art cổ điển với khối màu vuông rõ nét, bảng màu rừng núi lạnh pha điểm nhấn rực rỡ, tạo cảm giác phiêu lưu ấm áp và giàu chiều sâu.

## Visual rules
{
  "rendering": "Pixel cứng, nearest-neighbor, không anti-alias, không blur, không noise ảnh.",
  "shapes": "Máy bay và cảnh vật được giản lược thành silhouette rõ ràng với các mảng highlight hình bậc thang.",
  "background_layers": [
    "Bầu trời xanh xám nhạt",
    "Mây kem dạng cụm pixel lớn",
    "Dãy núi xanh xám xếp lớp",
    "Rừng xa màu xanh teal",
    "Rừng tiền cảnh xanh đậm pha lá xanh sáng"
  ],
  "subject_treatment": "Vật thể chính dùng màu đỏ cam, vàng kem, tím và xanh lam; có viền tối, phản sáng ngắn và bóng đổ hình học.",
  "texture": "Mây, núi và tán cây dùng cụm pixel không đều; tránh họa tiết lặp quá rõ hoặc chi tiết siêu nhỏ dày đặc.",
  "edges": "Silhouette răng cưa có kiểm soát, các đường chéo được bậc hóa tự nhiên.",
  "lighting": "Tương phản vừa phải trong cảnh nền, tương phản cao hơn ở máy bay để giữ điểm nhìn."
}

## Motion Canvas animation adaptation
{
  "duration": "6 giây, vòng lặp liền mạch",
  "frame_rate": "12 hoặc 24 fps với chuyển động bậc thang theo phong cách sprite animation",
  "camera": "Pan ngang rất chậm theo hướng bay, kèm rung nhẹ 1–2 pixel ở máy bay.",
  "subject_motion": "Máy bay tiến đều sang phải, thân nhấp nhẹ theo chu kỳ 2–3 nhịp; cánh quạt hoặc luồng khí thể hiện bằng vài sprite pixel thay đổi.",
  "parallax": "Mây trôi chậm nhất, núi trôi chậm, rừng xa trôi vừa, cây tiền cảnh trôi nhanh hơn.",
  "environment": "Các cụm lá tiền cảnh dao động tối thiểu theo nhịp gió; mây thay đổi rất nhẹ giữa các khung.",
  "transitions": "Mở đầu và kết thúc cùng bố cục tương đương để loop không bị giật.",
  "effects": "Chỉ dùng hạt pixel nhỏ, vệt khí ngắn và thay đổi highlight; không dùng glow mềm, motion blur hoặc hiệu ứng hạt mịn.",
  "audio": "Im lặng, không nhạc, không hiệu ứng âm thanh, không phụ đề và không điều khiển trình phát."
}

Apply these visual rules to the screenplay subjects. Do not repeat the Studio sample scene.
