# Life Gift ERP · Kiểm tra vận hành liên phòng

## Trước khi phát hành lệnh mới

- Kiểm tra có tài khoản KHVT thuộc nhóm Kế hoạch với quyền Kho và người duyệt QA đủ quyền quyết định lô. Hai thao tác trình và duyệt định mức cần hai tài khoản khác nhau.
- Vào **Chất lượng theo lô → Đã duyệt**, mở các lô cũ còn dùng. Kho đối chiếu chứng từ, xác nhận chủ hàng và ghi căn cứ. Lô cũ chưa xác nhận chủ hàng sẽ không hiện trong danh sách cấp mới. Kiểm tra kỹ trước khi lưu vì màn này chỉ cho xác nhận một lần.
- Lô thành phẩm đã theo dõi trước đợt cập nhật vẫn giữ luồng cũ. Khi chưa cấp vật tư, Kho có thể thêm định mức để chuyển lô đó sang luồng kiểm tra mới. Bao bì cần có định mức được duyệt để đối chiếu mẫu in.
- Nên thử bằng đơn giả lập trên bản sao tách biệt trước khi dùng cho sản xuất. Kiểm thử phần mềm chưa thay thế việc QA đối chiếu quy trình và thẩm định tại nhà máy.

## Từ yêu cầu đến khi giao hàng

1. **Kinh doanh và KHVT** chọn khách, sản phẩm, quy cách, sản lượng và bên cấp. Khi nhập giá, phân nhóm nguyên liệu và tá dược để phần mềm đối chiếu khối lượng nếu phiếu có khối lượng tịnh theo kg. Dòng định mức tính theo đơn vị gia công được quy đổi trước hao hụt. Loại trừ vỏ nang và bao bì. Với cách tính khác cần rà thủ công. Nếu có cảnh báo công thức, ghi tham chiếu R&D khi chốt. Cảnh báo bột nhắc kiểm tra hao hụt từng cỡ lô. Không tự cộng 5 kg thử.
2. **Kế toán** xem tồn phân bổ, thiếu, cần mua, mua dư và tồn sau sản xuất. Khi cần 80 kg, tồn 90 kg, tồn cuối 10 kg và không mua thêm. Khi tồn 20 kg, MOQ 100 kg, bội 25 kg, cần mua 100 kg và tồn cuối 40 kg. Giá tạm từ nhà cung cấp không tạo tồn kho.
3. **Kho** mở Danh mục vật tư hoặc dòng dự chi có mã vật tư và nhà cung cấp. Nhập lô, đối chiếu chủ hàng, ghi đúng phiên bản bao bì hoặc “Không in”. Nếu chưa có hạn dùng phù hợp, cần xác minh chứng từ trước khi nhập. Hàng mới vào cách ly theo quy trình QC và QA.
4. **KHVT và QA** mở từng lô từ lệnh mới phát hành. Kho nhập lượng cần cho **cả lô** theo đúng đơn vị danh mục và mã tài liệu đã xác nhận. Chọn lại cùng mã để sửa khi còn nháp. QA kiểm tra đủ dòng theo tài liệu trước khi duyệt. Trả điều chỉnh có lý do sẽ tạo bản kế tiếp. Nếu đã cấp, Kho cần bỏ từng dòng có lý do trước khi QA trả sửa. Hệ thống không tự suy ra những vật tư bị bỏ sót trong bản trình.
5. **Kho và Sản xuất** cấp theo lô còn hạn, đã được xuất dùng và đúng chủ hàng. Có thể chia một vật tư ra nhiều lô. Nếu cần sửa lượng đã cấp từ cùng một lô, bỏ dòng cũ có lý do và cấp lại khi chưa bắt đầu. Sản xuất chỉ bắt đầu sau khi đủ từng dòng đã duyệt. Cấp vật tư làm giảm số còn khả dụng. Đây chưa phải thao tác giữ chỗ riêng trước cấp.
6. **QA** mở lô vật tư đã cấp, chọn **Diễn tập truy xuất** để xem lô liên quan, lượng đã giao, phần chưa giao và chứng từ. Thao tác xem không tạm giữ lô. Với sự cố, chọn **Theo dõi tiếp** nếu hành động khắc phục chưa hiệu quả, giao người và hạn đánh giá lại. Muốn trình Ban giám đốc phải ghi bằng chứng hiệu quả hoặc căn cứ không áp dụng.
7. **Kinh doanh và điều hành** mở Đơn bán hàng. Giao đủ tính theo số lượng thực nhận của từng dòng, căn cứ ngày khách nhận cuối cùng trên chứng từ. Nếu nhận thiếu, nhập lượng thực nhận, ghi hướng xử lý và bổ sung từng đợt bằng mã chứng từ riêng. Mở Điều phối giao hàng để đối chiếu phiếu cũ thiếu ngày nhận trước khi đánh giá tỷ lệ đúng hẹn.
8. **Kế toán** vào Thanh toán của đơn → Lãi gộp theo đơn. Nhập doanh thu thuần chưa VAT, giá vốn dự toán và các nhóm chi phí thực tế lũy kế cùng phạm vi. Mỗi bản thay thế số tổng hợp trước đó và giữ lịch sử. Đây là số Kế toán xác nhận thủ công, chưa tự hạch toán từ xuất kho hoặc giờ máy.

## Đào tạo

Sau giờ kết thúc, người quản lý mở lịch để điểm danh và đánh giá. Người dự thính chỉ ghi có mặt hoặc vắng. Khi sửa kết quả, ghi căn cứ. Học viên xem được kết quả riêng và bản trước của mình.

## Những việc cần nghiệm thu tiếp

- Định mức điện tử do R&D phát hành, tự so phiên bản nhãn, quy tắc hao hụt theo cỡ lô và xử lý nguyên liệu khách cấp theo từng nguồn.
- Phê duyệt nguồn cung, giữ chỗ trước khi cấp, trả kho, hủy và đối chiếu tiêu hao theo công đoạn.
- Lịch máy, điều kiện hiệu chuẩn, kiểm mẫu lưu và theo dõi thời hạn từng mẫu.
- Kết nối giá vốn từ chi phí phát sinh, báo cáo điều hành và diễn tập khôi phục dữ liệu.
