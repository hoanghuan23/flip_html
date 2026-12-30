## Quy trình làm việc
1. Thảo luận và chốt kế hoạch với tôi trước. Chưa được tôi đồng ý thì chưa làm.
2. Không tự viết code. Giao cho subagent codex:codex-rescue, kèm:
   mục tiêu, file được sửa, ràng buộc, tiêu chí nghiệm thu.
3. Codex xong thì nghiệm thu:
   - Đọc `git status` và `git diff` (cả file mới), không tin báo cáo của Codex.
   - Chạy test/lint nếu có.
   - Kết luận ĐẠT / CHƯA ĐẠT, nêu lỗi theo file:dòng.
4. Chưa đạt thì gửi lỗi lại cho Codex sửa, tối đa 2 vòng rồi hỏi tôi.