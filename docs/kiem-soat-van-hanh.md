# Life Gift ERP · Kiểm soát vận hành

Từ Tổng quan, mở **Kiểm soát vận hành** hoặc vào `/factory-controls`. Các mục hiển thị theo quyền hiện có. Mục **Cần quyết định** dành cho Tổng giám đốc và quản trị. Mở từng nhóm để đi tới hồ sơ cần đối chiếu. Dấu gạch ngang ở chỉ số giao nhận nghĩa là chưa có đơn đến hạn trong kỳ tính.

## Báo giá và kiểm tra lãi

1. KHVT chọn phí chuẩn hoặc nhập phí riêng từng cỡ lô. Khi chưa nhập vốn thực tế, báo giá mới dùng vốn ước tính theo 72% phí bán ban đầu đã chọn. Số liệu phiên bản cũ giữ nguyên theo căn cứ đã lưu.
2. Ở bước duyệt PDF cho bảng phí bán, nếu sản phẩm có lô đã nhập vốn thực tế thì để trống biên gia công để giữ phí KHVT. Chọn biên mục tiêu để tính lại theo vốn thực tế của từng lô có vốn. Ví dụ, 80 triệu đồng cho 150.000 gói với biên 25% cho phí tối thiểu 712 đ/gói trước VAT và biên đạt khoảng 25,09%. Bước làm tròn giá thành phẩm là cài đặt riêng.
3. Muốn chốt một đơn giá gia công cụ thể, nhập **Chốt phí riêng** ở dòng cỡ lô. Giá này ưu tiên hơn tỷ lệ gia công chung. Xóa giá để trở lại cách tính theo biên. Khi đã nhập phí riêng, để trống biên tổng mục tiêu của chính lô đó.
4. Bấm **Tính lại và tạo PDF**, so sánh vốn, lãi gia công và lãi tổng, xem đúng PDF rồi xác nhận. Nếu phần gia công hoặc tổng lô bị lỗ, ghi lý do duyệt ngoại lệ vào ô nội bộ. Tránh ghi dữ liệu nội bộ vào nội dung gửi khách.
5. Tại **Đơn bán hàng → Thanh toán của đơn**, ERP gợi ý dự toán khi mọi dòng khớp phiên bản, sản phẩm, cỡ lô và số tiền. Kế toán xác minh doanh thu thuần và chi phí thực tế cùng phạm vi. Phần mua dư khách trả để lưu kho không tính vào lãi sản xuất. Nếu thiếu dữ liệu, đối chiếu thủ công trước khi ghi.

## Đơn hàng, vật tư khách và giao nhận

- Thử trên dữ liệu mẫu với nhu cầu 20 kg và số dư khách 5 kg. Khi khớp lô và đủ điều kiện, tiền vật tư mới tính trên 15 kg. Khi thiếu lô có thể tính nháp có cảnh báo. Kho xác minh lô trước khi ghi xuất. [Hướng dẫn vật tư khách](../HUONG-DAN-VAT-TU-KHACH.md)
- Vào **Điều phối giao hàng** để ghi ngày nhận, lượng thực nhận và số chứng từ. Ví dụ xuất 6 hộp, khách nhận 4 thì ghi 4 kèm lý do. Sau đó ghi 2 với mã chứng từ khác. Hệ thống tính đúng hẹn theo ngày nhận đủ từng dòng so với cam kết của đơn.
- Phiếu cũ đã hoàn tất nhưng chưa có ngày nhận hiện ở danh sách chờ đối chiếu của Kinh doanh. Bổ sung từ chứng từ thực tế. Số liệu giao nhận trước khi đối chiếu có thể thấp hơn báo cáo cũ.

## Các sổ nhà máy

| Mục | Người ghi | Thao tác và điểm kiểm tra |
| --- | --- | --- |
| Định mức và nhãn | KHVT hoặc QA | Chọn lô có định mức QA đã duyệt, dùng cùng mã sản phẩm trong cùng khách hàng qua các lần sửa. Liên kết mẫu in và hồ sơ sản phẩm nếu có quyền. So từng lượng cả lô, kiểm tra cỡ lô trước khi nhận định công thức thay đổi. |
| Nguồn cung | KHVT hoặc QA | Chọn nhà cung cấp, vật tư, ghi cơ sở, hạn đánh giá và căn cứ. Thay đổi cơ sở cần bản trình mới. Lịch sử giao trễ dùng ngày ghi nhập so với ngày hẹn dự chi. |
| Lịch máy | Cơ điện | Nhập mã máy, tên dây chuyền khớp kế hoạch, hạn hiệu chuẩn và khoảng bảo trì. Xem các ngày trùng trên kế hoạch đã phát hành. Kiểm tra ca máy và công suất trước khi chốt. |
| Mẫu lưu | QC hoặc QA | Nhập lô, mã mẫu, lượng kèm đơn vị, vị trí và hạn kiểm tra. QA có quyền quyết định ghi biên bản sau xử lý. |
| Truy xuất | QA và QC tra cứu, QA liên kết | Chọn lô vật tư để tìm lô sử dụng và lượng đã xuất, khách nhận, còn chờ xác nhận. Có thể tra ngược từ thành phẩm. QA gắn lô với hồ sơ sự cố đang xử lý. |

Ba sổ đầu trình người có quyền quyết định chất lượng QA độc lập với người lập. Người duyệt có thể trả bổ sung hoặc tạm dừng bản đã duyệt, cần ghi căn cứ. Bản mới thay thế bản trước sau khi duyệt. Sổ hỗ trợ đối chiếu, không tự cập nhật định mức lệnh đã phát hành, quyết định xuất xưởng hay thu hồi. QA cần nghiệm thu quy trình trên dữ liệu thử trước khi sử dụng chính thức.
