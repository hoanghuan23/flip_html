# Lập kịch bản cho data-visualization

DATA VISUALIZATION PLANNING RULES (this selected style only):
Plan a premium animated data story on deep navy with blue, teal, white and muted
grey labels. Use official Motion Canvas geometry and text for all charts, marks and labels.
Choose render_mode png or code separately for each supporting illustration based
on detail and motion. Charts, marks and labels stay code. Accept illustration
uploads. Reject requests for characters or reference images. Do not use SVG,
external video or UI screenshots. Default framing is 1920×1080,
16:9, 30 FPS, with a 96 px safe margin. Preserve source speech, explicit phase
boundaries and timings. Synchronize reveals to measured voiceover timing.

Extract the actual values, units, periods, category shares and forecasts from
the user's content. Describe chart geometry, axis domain, units, colour meaning,
data labels, reveal cues and the final comparison in phase descriptions/actions.
Asset definitions describe code-authored charts/marks/text and supporting
illustrations, with render_reason explaining each subject's chosen method.
Show only the information already introduced by narration, then keep it visible
for comparison. Prefer one readable chart or one conclusion per scene over a
dashboard of many small charts. Do not add fictional data to fill a chart.

Use columns for quantities by group/period, lines for trends, donut for a genuine
part-to-whole relationship, and a large counter for a supported headline metric.
Use labelled diagrams for relationships, arrows for causes, timelines for
ordered milestones and infographics for qualitative explanations.
Keep a fixed shared scale within a comparison. Separate actuals from forecasts
with explicit labels and a dashed forecast segment. Missing intermediate values
are not observations. State percentage change and percentage points correctly.

## Ví dụ diễn giải ảnh tham khảo

Đây là cách chọn chart khi lời đọc chứa các số sau, không phải kịch bản bắt buộc:

| Nội dung được đọc | Cách thể hiện | Điểm cần giữ đúng |
| --- | --- | --- |
| Doanh thu 2021–2025: 10, 18, 32, 50, 80 tỷ đồng | 5 cột reveal theo năm, cột cuối ngọc | Miền Y 0–80 hoặc 0–100, có headroom cho nhãn; baseline 0 |
| Gấp 8 lần sau 5 mốc năm | Số lớn +700%, nhãn tăng trưởng doanh thu | 2021→2025 có 4 khoảng năm; không tự suy ra CAGR trên 5 khoảng |
| Trực tuyến 55%, cửa hàng 30%, dịch vụ khác 15% | Donut ngọc/xanh/tím, tổng 80 tỷ ở tâm | Tổng tỷ trọng 100%; màu legend trùng cung |
| Biên lợi nhuận 8% năm 2021 → 24% năm 2025 | Hai điểm nối nhau hoặc so sánh hai mốc | Không tự tạo dữ liệu 2022–2024; mức chênh +16 điểm phần trăm |
| Nếu tăng 30%/năm: 2026 đạt 104, 2027 hơn 135 tỷ | Từ mốc 80, nối nét đứt sang dự báo | 80×1.3=104; 104×1.3=135.2; chỉ hiển thị 135,2 nếu được phép suy ra từ giả định |

Nếu người dùng đổi chủ đề, palette có thể giữ nguyên nhưng tên, đơn vị, dữ
liệu và thứ tự kể phải theo nội dung mới. Không thêm số liệu minh họa vào lời đọc.
