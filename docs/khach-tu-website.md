# Khách từ website

## Quy trình

1. Vào **Kinh doanh → Khách từ website**. Quản lý chọn nhân viên được nhận khách trong nước và quốc tế, ngày làm việc và giờ trực. Hai giờ cùng là 00:00 tương ứng cả ngày. Mặc định chưa có danh sách nhận. ERP ghi lịch tại thời điểm nhận yêu cầu để việc đổi ca sau này không làm thay đổi thời gian đã tính.
2. Khách trùng khớp rõ ràng với CRM theo điện thoại hoặc email được chuyển theo người phụ trách hợp lệ. Yêu cầu có xung đột, mơ hồ, thiếu nhân sự phù hợp hoặc cần đối chiếu nằm trong hàng chờ của quản lý. Ngôn ngữ biểu mẫu chỉ gợi ý nhóm nhận.
3. Với liên hệ mới, nội dung nằm trong hộp thư của người phụ trách và quản lý có quyền. Khi chưa có nhu cầu rõ ràng, nhân viên có thể trao đổi và ghi chú tại đây. Tiếp nhận, liên hệ hoặc đóng yêu cầu chưa đủ để tạo khách.
4. Sau khi liên hệ thực tế, điền đúng sản phẩm và thị trường. Chỉ đánh dấu **Tôi đã xác nhận nhu cầu và sản phẩm với khách** khi khách xác nhận, rồi bấm **Tạo cơ hội trong CRM**. Nếu khách chưa nghe máy, để yêu cầu trong hộp thư. ERP kiểm tra lại khách trùng khi lưu. Người có quyền CRM sẽ thấy hồ sơ cơ bản và cơ hội theo phân quyền hiện tại. Lời nhắn gốc, ghi chú trao đổi và nguồn truy cập vẫn nằm ở hộp thư.
5. Từ cơ hội, tạo yêu cầu báo giá đúng liên kết. Ghi nhận lần gửi khách theo phiên bản và kết quả thực tế. Khi tạo đơn hàng, chọn nguồn tương ứng. Không suy doanh thu từ tên khách.

Thời gian chờ tính từ khi khách gửi theo lịch trực, gồm thời gian chuyển tiếp. Các mốc 15, 30 và 120 phút là nhắc việc nội bộ. Mốc ghi nhận liên hệ đầu tiên là lúc nhân viên bấm lưu. Trường hợp chuyển tiếp trễ cần so ngày gửi với ngày ERP nhận trước khi đánh giá. Chưa có ngoại lệ ngày nghỉ lễ. Không tự gửi thư, tạo lịch hẹn, tính hoa hồng hay thay đổi chính sách bán hàng.

## Cách đọc báo cáo

Quản lý xem theo website, nguồn, thị trường hoặc chiến dịch trong các kỳ 7, 30, 90 ngày hoặc toàn bộ. Ngày lọc là ngày khách gửi, còn kết quả tính đến lúc mở. Các lần gửi khác nhau có thể thuộc cùng một người. Khi gửi lại cùng một sự kiện, chỉ tính một lần. Đối chiếu độ đầy đủ của nguồn và các trường chưa xác định. Không tính lượt bấm Zalo, điện thoại hay lượt xem thành yêu cầu tư vấn.

Chỉ Tổng giám đốc đủ quyền và quản trị mới được xem doanh thu thuần trong báo cáo này. Đơn phải có tất cả dòng liên kết về đúng một yêu cầu qua cơ hội đã ký hoặc báo giá đã gửi đúng phiên bản. Doanh thu cần có xác nhận tháng còn hợp lệ. Đây là doanh thu có thể đối chiếu, tách biệt với số tiền thực thu và dự thu. Đơn trộn nguồn và thông tin chưa đủ căn cứ không được tự quy cho website.

## Cấu hình hai phía

ERP mặc định tắt tiếp nhận. Mỗi website dùng một khóa ngẫu nhiên riêng gồm 64 ký tự thập lục phân chữ thường. Lưu qua cấu hình bí mật của dịch vụ ERP. Với mỗi bản WordPress, đặt riêng khóa tương ứng trong Life Gift CRM Bridge. Không gửi khóa qua chat, log hay Git.

| Website | Biến cấu hình ERP | Phạm vi |
|---|---|---|
| lifegiftvietnam.com | `LG_CRM_WEBHOOK_SECRET` | Các mẫu tư vấn đã chọn trên trang Life Gift |
| giacongthucphamchucnang.vn | `LG_CRM_WEBHOOK_SECRET_GIACONG` | Mẫu 7036, tiếng Việt, tại trang chủ và trang Liên hệ |

- Với mẫu 7036, ghép `your-name` vào họ tên, `your-company` vào công ty, `your-email` vào email, `your-phone` vào điện thoại và `your-content` vào lời nhắn. Giữ dấu chọn [CDMO], [OEM] hoặc [ODM] trong lời nhắn nếu có. Chỉ nhập sản phẩm khi đã xác nhận với khách.
- Người quản lý kiểm tra từng tên miền ở mục phân công. Có khóa chỉ xác nhận cấu hình ERP. Cần kiểm tra kết nối tại từng website rồi đối chiếu lượt gửi hợp lệ đầu tiên trong hộp thư. Hai khóa trùng nhau sẽ làm ERP từ chối cả hai nguồn. Thiếu khóa của một nguồn không ngăn nguồn còn lại dùng khóa hợp lệ riêng.
- Lọc [website gia công](https://erp.lifegiftvietnam.com/crm/web-leads?site=giacongthucphamchucnang.vn) trong hộp thư hoặc chọn [nhóm theo website](https://erp.lifegiftvietnam.com/crm/web-leads/report?group=site). Mỗi website có không gian mã gửi riêng. Giữ từng nhu cầu khi một người gửi trên cả hai trang, kiểm tra trùng khách ở bước nối CRM.
- Cài cầu nối trên website Life Gift và giữ chuyển tiếp tắt. Kiểm tra việc thu thập dữ liệu đã được cho phép, kiểm tra ghép trường của từng biểu mẫu. Dùng chức năng kiểm tra kết nối trước khi nhận khách. Nếu không đáp ứng điều kiện, giữ nguyên email và Sheets, chưa bật cầu nối.
- Địa chỉ kiểm tra dùng POST `/api/website/check` và chỉ nhận đối tượng có trường site. Địa chỉ nhận là POST `/api/website/leads`. Giới hạn 16 KiB cho cả JSON. Xác thực HMAC-SHA256 trên thời gian Unix, dấu chấm và đúng các byte JSON. Hai đầu cần đồng bộ thời gian trong 5 phút. Nội dung quá dài có thể được đánh dấu rút gọn, cần đối chiếu bản đầy đủ ở nguồn.
- Kiểm tra định kỳ lịch WordPress và các yêu cầu gửi lỗi. Đối chiếu mã sự kiện khi thử lại. Hàng chờ xóa nội dung khi có xác nhận hợp lệ hoặc đến kỳ dọn sau 7 ngày. Trạng thái kỹ thuật được dọn sau 30 ngày. Giữ nguyên salt WordPress khi còn yêu cầu chờ.
- Khi quay lui, tạm dừng cầu nối trước. Giữ dữ liệu và khôi phục bản ERP liền trước. Bản cũ bỏ qua bảng mới. Không chép đè dữ liệu đang hoạt động nếu đã phát sinh thay đổi. Sau nâng lại, kiểm tra kết nối rồi tiếp tục hàng đợi.

## Tham khảo

[HubSpot](https://knowledge.hubspot.com/records/deduplication-of-records) đối chiếu liên hệ theo email. [Zoho CRM](https://help.zoho.com/portal/en/kb/crm/connect-with-customers/webforms/articles/web-forms-introduction) hỗ trợ phân công luân phiên. [Odoo](https://www.odoo.com/documentation/master/applications/sales/crm/acquire_leads/opportunities_form.html) hỗ trợ tiếp nhận từ biểu mẫu trước khi mở cơ hội. Nếu có quyền dữ liệu, có thể dùng [Google Analytics Data API](https://developers.google.com/analytics/devguides/reporting/data/v1) cho thống kê lưu lượng tổng hợp ở bước riêng.
