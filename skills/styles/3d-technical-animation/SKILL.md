---
name: 3d-technical-animation
description: "Phong cách minh họa kỹ thuật cơ khí 3D hoạt hình chân thực, kết hợp cutaway, xuyên thấu và exploded view để giải thích cấu tạo máy móc trực quan, khoa học và hiện đại."
---

# 3D Technical Animation

Phong cách minh họa kỹ thuật cơ khí 3D hoạt hình chân thực, kết hợp cutaway, xuyên thấu và exploded view để giải thích cấu tạo máy móc trực quan, khoa học và hiện đại.

## Visual rules
{
  "phong_cach": "Mô hình 3D cơ khí bán hiện thực với đường nét bo nhẹ kiểu hoạt hình kỹ thuật, bề mặt mịn, chi tiết sắc nét và bóng đổ mềm.",
  "goc_nhin": [
    "Góc ngang để đọc cấu trúc tổng thể",
    "Góc phối cảnh 3/4 để thấy chiều sâu",
    "Cận cảnh cụm chi tiết, trục, bánh răng và cơ cấu truyền động"
  ],
  "ky_thuat_hien_thi": [
    "Cutaway View để mở một phần vỏ ngoài",
    "X-Ray View với lớp vỏ bán trong suốt",
    "Exploded View với các cụm chi tiết tách theo trục lắp ráp"
  ],
  "anh_sang": "Ánh sáng tự nhiên ấm, key light lớn từ phía trên, fill nhẹ, ambient occlusion vừa phải và bóng đổ mềm dưới mô hình.",
  "chi_tiet": "Ưu tiên các chi tiết có giá trị giải thích như trục, ổ bi, bánh răng, piston, khung chịu lực, dây dẫn và lớp vỏ bảo vệ.",
  "chu_thich": "Đường chỉ dẫn mảnh màu vàng hoặc trắng, đầu chấm tròn, nhãn tiếng Việt ngắn gọn; số và biểu đồ dùng kiểu chữ kỹ thuật dễ đọc.",
  "trong_suot": "Lớp vỏ khi chuyển sang trạng thái quan sát bên trong dùng độ trong suốt vừa phải, vẫn giữ viền và bóng để không mất nhận diện."
}

## Three.js animation
{
  "nguyen_tac": "Chuyển động cơ khí mượt, có quán tính nhẹ và đúng quan hệ truyền động; camera di chuyển chậm, ổn định.",
  "chuyen_canh": "Liền mạch từ toàn cảnh sang cận cảnh, từ vỏ kín sang cutaway hoặc X-Ray, rồi trở lại cấu hình tổng thể.",
  "exploded_view": "Các cụm chi tiết tách ra theo trục lắp ráp với tốc độ đều, dừng rõ ở vị trí giải thích và không xuyên chồng sai hình học.",
  "nhan_manh": "Bộ phận được thuyết minh phát sáng vàng rõ ràng theo nhịp xuất hiện của chú thích; phần còn lại giảm tương phản nhẹ.",
  "camera": "Dùng pan, dolly và orbit 3D chậm; hạn chế rung, zoom gấp, méo góc rộng và chuyển động gây mất khả năng đọc chi tiết.",
  "dong_bo": "Chuyển động của bánh xe, trục, piston hoặc bánh răng phải giữ đúng tỷ lệ quay và quan hệ truyền động đã được xác nhận.",
  "chu_thich_dong": "Nhãn tiếng Việt xuất hiện gọn, đường chỉ dẫn bám ổn định vào bộ phận, không che khuất mô hình.",
  "ket_thuc": "Kết thúc ở một trạng thái tổng thể sạch, cho phép người xem đối chiếu bộ phận vừa được giải thích với toàn hệ thống."
}

Apply these visual rules to the screenplay subjects. Do not repeat the Studio sample scene.


Renderer: `three-motion`, schema `three-motion-v2` for new videos. AI designs one shared procedural assembly from the user's subject and research. Use the geometry tools in the schema, including repeated meshes, profiles, tubes and rotational/linear motion. Do not restrict subjects to locomotives or copy the Studio sample model. Save the assembly for reuse across phases and exports.

## White studio

Tất cả chủ thể dùng nền studio trắng dựng sẵn: ánh sáng mềm, vật liệu kim loại/sơn phân biệt rõ và bóng đổ dưới mô hình. Không tạo cây, cỏ, ray, mây, nhà hoặc các vật thể làm cảnh. Không sinh ảnh nền hoặc mã môi trường cho mỗi video.

## Narrated highlights

Khi lời đọc nhắc đến một bộ phận để giải thích, khai báo highlight trên đúng ID và cue nguyên văn xuất hiện duy nhất trong voiceover. Runtime làm bộ phận phát sáng vàng mạnh, có quầng sáng nhẹ, rồi trả về vật liệu gốc. Không chỉ đổi màu nhẹ. Mở hoặc cắt lớp vỏ trước nếu nó che bộ phận cần quan sát.

## Evidence and limits

Nghiên cứu cấu tạo và nguyên lý bằng công cụ web nếu dịch vụ AI có hỗ trợ; ghi nguồn hoặc đánh dấu chưa kiểm chứng. Phân biệt cấu tạo có nguồn với tỷ lệ hình học minh họa. Không tự nhận là CAD, mô phỏng điện từ, lưu chất hoặc kiểm chứng lực. Không sinh/chạy mã tùy ý. Các snapshot v1 cũ tiếp tục dùng mô hình và runtime đã lưu.
