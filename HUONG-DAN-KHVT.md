# Hướng dẫn báo giá, giao việc và giao hàng

## Kinh doanh và KHVT – Kho

### Khi thông tin ban đầu chưa đúng

1. KHVT mở **Bảng tính báo giá**. ERP tự lưu sau khi ngừng nhập. Bấm **Lưu nháp** nếu cần rời trang ngay và kiểm tra dòng **Đã lưu nháp** trước khi đóng. Bản nháp riêng có thể thiếu giá hoặc định mức.
2. Chọn **Trả Kinh doanh sửa**, ghi thông tin cần xác nhận rồi bấm **Lưu nháp và trả Kinh doanh**. Chỉ ghi nội dung được phép chia sẻ vào ô này.
3. Kinh doanh mở đúng mã báo giá, chọn **Gửi thông tin bổ sung** nếu chỉ cần giải thích hoặc **Sửa phiếu và gửi lại KHVT – Kho** nếu cần thay đổi dữ liệu.
4. ERP chuyển lại cho người lập nháp nếu tài khoản vẫn có quyền nhận việc tại KHVT. Nếu Kinh doanh đổi quy cách, đối chiếu công thức rồi vào **Giá vật tư → Lấy lại định mức** để chọn dòng cũ phù hợp. Kiểm tra tồn kho, giá theo lô, số lượng, phí gia công và tính thử lại trước khi gửi Kế toán.

### Lập phương án giá và giao việc

- Trong **Bảng tính báo giá → Giá vật tư**, chọn **+ Thêm vật tư** cạnh **Bỏ vật tư** để chọn nhiều mã cho sản phẩm đang tính. Nút **+ Thêm** ở đầu nhóm lọc sẵn nhóm đó. Kiểm tra dòng đã dùng để tránh tính tiền hai lần.

- Mở **Bàn làm việc → Giao việc mới**, chọn phòng và người chịu trách nhiệm chính. Mở **Thêm người phối hợp và theo dõi** để mời đồng nghiệp. Người yêu cầu xem ở **Việc tôi giao**. Trưởng phòng đã chuyển việc xem ở **Việc được giao → Tôi đã phân công**.
- Khi tạo yêu cầu đích danh, tài khoản Kinh doanh cần thuộc phòng Kinh doanh và có quyền Bàn làm việc cùng quyền phân hệ Kinh doanh. Quyền phân công lại công việc của phòng vẫn cấp riêng.
- Trong **Bảng tính báo giá → Số lượng và điều kiện**, giữ mức Kinh doanh yêu cầu. Chọn **Thêm phương án sản lượng** để thử thêm mức. Mỗi sản phẩm có tối đa 6 mức gồm cả mức Kinh doanh yêu cầu.
- Để trống đơn giá riêng nếu dùng biểu phí chung. Khi áp dụng giá khác, nhập đơn giá theo đơn vị ghi cạnh ô và lý do. Chọn **Dùng giá chung** để bỏ chỉnh sửa.
- Với biểu phí bán, ERP ước tính vốn bằng 72% phí của từng lô. Ví dụ, 150.000 gói × 600 đ cho phí gia công 90 triệu đồng, vốn ước tính 64,8 triệu và lãi gia công 25,2 triệu. Nếu có vốn thực tế, nhập **Giá vốn gia công cả lô trước VAT** để thay số ước tính. Khi Giám đốc điều chỉnh giá bán, ERP giữ nguyên vốn KHVT đã trình và tính lại tiền lãi.
- Biểu phí chuẩn viên nang cứng áp dụng từ 300 đến 800 mg/viên. Các khung quản trị viên đã tự chỉnh vẫn được ưu tiên. Nếu ngoài khung, chọn nhập riêng và ghi căn cứ.
- **Tính thử**, kiểm tra lượng mua, tồn khách đã trả, công nợ vật tư và biên lãi từng mức trước khi gửi Kế toán. Kiểm tra lại điều kiện gửi khách khi sửa phiên bản.
- Tại bước Giám đốc, mở **Điều chỉnh lợi nhuận cho báo giá này**. Đánh dấu **Bỏ mức này khỏi thư** trên phương án KHVT muốn giữ nội bộ. Bấm **Tính lại và tạo PDF** rồi xem bản mới trước khi duyệt. Đơn bán hàng chỉ nhận các mức đã phát hành.

## Khi KHVT trình báo giá có sẵn

Sau khi KT–NS kiểm tra, người được chỉ định mở đúng phiên bản và xem tệp trước khi quyết định.

- **Duyệt và chuyển Kinh doanh** gửi thông báo và ghi chú bàn giao, không yêu cầu tải tệp. Bảng tính Excel, ghi chú của KT–NS và tệp phản hồi của KT–NS được giữ nội bộ. Hồ sơ ghi nhận người duyệt, thời gian và phiên bản.
- Nếu tệp trình là PDF dùng để chào khách, kiểm tra nội dung rồi đánh dấu cho phép gửi PDF trước khi duyệt. Có thể cho phép sau từ cùng phiên bản. ERP ghi nhận PDF được duyệt nhưng chưa ký. Kinh doanh tự gửi và xác nhận sau khi đã gửi.
- Nếu cần chữ ký, chọn **Duyệt kèm bản đã ký** hoặc **Bổ sung bản đã ký**. Dùng PDF hoặc ảnh JPG, PNG tối đa 10 MB. Chỉ chọn bản dành cho khách.
- Nếu nội dung cần sửa, chọn **Trả KHVT – Kho chỉnh sửa** và ghi lý do. Khi đã duyệt nội bộ mà chưa có bản gửi khách, Kinh doanh có thể **Đề nghị KHVT – Kho lập bản gửi khách**. Bản mới đi qua KT–NS và người duyệt, bản trước vẫn lưu để đối chiếu.

Với báo giá tính trên ERP, tiếp tục dùng **Duyệt PDF và chuyển Kinh doanh**. Với mục **Trình hồ sơ**, chọn **Duyệt nội dung · Không cần tải tệp** để thông báo cho người trình. Chỉ xác nhận đã ký khi có bản ký.

## RA và kế hoạch liên phòng

Mở **Phát triển sản phẩm → Hồ sơ pháp lý và nhãn → Tạo hồ sơ** để theo dõi công bố hoặc công văn thay đổi. Chọn giai đoạn, trạng thái và tài khoản RA phụ trách. Khi đổi người, người mới nhận thông báo trên ERP. Có thể đính kèm tối đa 5 tệp, mỗi tệp tối đa 10 MB trong mỗi lần tạo hoặc cập nhật. Mở **Lịch sử diễn biến** để đối chiếu các tệp đã nộp.

Chọn trạng thái **Hoàn thành** để ghi nhận tiến độ 100%. Hồ sơ hoàn thành hoặc đã hủy vẫn tra cứu được và không còn hiện quá hạn.

Khi phát hành kế hoạch có liên kết khách hàng, ERP giao **Phản hồi kế hoạch** và **Kinh doanh chốt thông tin** cho nhân viên phụ trách trên CRM. Mở **Thông báo → Phối hợp kế hoạch sản xuất** để vào đúng bước. Nếu chưa có đầu mối hợp lệ, yêu cầu phản hồi vẫn về phòng Kinh doanh.

Ban Tổng giám đốc hoặc quản trị viên chọn **Đổi người phối hợp** để đổi riêng một bước trong phiên bản đang phát hành. Muốn đổi người phụ trách khách hàng, dùng **Bàn giao** trên CRM. ERP chỉ chuyển các bước tự giao chưa bắt đầu và giữ nguyên các bước đã chỉ định riêng.

Mở **Kế hoạch sản xuất liên phòng → Hồ sơ và thiết kế**. Cập nhật riêng từng bước nộp công bố, theo dõi kết quả và cập nhật hồ sơ được chấp thuận. Ghi ngày thực tế, số hồ sơ và đính kèm minh chứng nếu có. Nộp xong chưa có nghĩa đã có kết quả. Với công đoạn không áp dụng, chọn bỏ qua và ghi lý do.

## Yêu cầu nhận vật tư, chuyển mẫu hoặc phối hợp lịch giao

1. Mở **Sản xuất và cung ứng → Duyệt giao hàng → + Tạo yêu cầu giao nhận**. Nếu đã tạo hồ sơ trong **Giao hàng**, mở hồ sơ đó và chọn **Phân công và thông báo** để dùng lại thông tin.
2. Chọn loại yêu cầu, nhập tên hàng, hạn xử lý, số lượng và thông tin liên hệ. Kiểm tra phòng tiếp nhận, mặc định là **KHVT – Kho**.
3. Nếu được giao đích danh, chọn người phụ trách chính rồi thêm người phối hợp hoặc theo dõi. Nếu để phòng tự phân công, các thành viên có quyền nhận việc sẽ thấy thông báo trên ERP.
4. Bấm **Gửi yêu cầu và thông báo**. Người nhận mở **Thông báo** để tiếp nhận. Người gửi theo dõi tại **Việc tôi giao**. Để gửi và nhận cần quyền Bàn làm việc.

Yêu cầu phối hợp không ghi tăng, giảm tồn kho. Khi giao thành phẩm, Kinh doanh vẫn phải lập phiếu theo lô đủ điều kiện và đi qua các bước duyệt bên dưới.

## Giao hàng gia công

Mở **Sản xuất và cung ứng → Duyệt giao hàng**. Việc chờ từng người cũng xuất hiện trên Bàn làm việc.

1. **Kinh doanh** chọn lô đã được duyệt xuất xưởng, nhập số lượng, ngày hẹn, tên, điện thoại và địa chỉ người nhận. Mỗi lô có một phiếu chờ xuất tại một thời điểm. Sau khi Kho xuất một phần, có thể lập phiếu mới cho phần còn lại.
2. **QA có quyền quyết định lô** kiểm tra đúng số lô và tình trạng chất lượng. Nếu chưa phù hợp, yêu cầu bổ sung.
3. **Kế toán** đối chiếu chứng từ, nhập số hợp đồng, giá trị hợp đồng, lũy kế đã thu, nợ cũ quá hạn ngoài hợp đồng và kết quả kiểm tra điều kiện thanh toán. Số còn phải thu của hợp đồng bằng giá trị hợp đồng trừ lũy kế đã thu. Không cộng lũy kế của nhiều phiếu giao cùng hợp đồng.
4. **Giám đốc** có thể duyệt, tạm giữ hoặc yêu cầu bổ sung. Khi có nợ cũ quá hạn hoặc điều kiện thanh toán chưa đạt, duyệt ngoại lệ yêu cầu lý do. Phiếu gửi lại phải qua QA và Kế toán.
5. **Kho** kiểm tra lô và nhập số phiếu xuất. ERP ghi sổ theo số lượng đã duyệt. Nếu lô bị giữ, hết hạn hoặc hồ sơ thay đổi, dừng xuất và chuyển kiểm tra lại.
6. **Giao nhận hoặc Kho** ghi mã biên bản hoặc tải lên biên bản bàn giao.
7. **Kế toán** cập nhật số thu lũy kế thực tế và đối chiếu lại cùng hợp đồng.
8. **Kinh doanh** xác nhận khách đã nhận hàng.

Quy trình này dành cho lô sản xuất theo khách hàng. Đơn giữ hàng thương hiệu Life Gift tiếp tục đi theo phân hệ Sản phẩm Life Gift. Các số tài chính trên phiếu do Kế toán xác nhận, không tự tạo bút toán thu tiền.
