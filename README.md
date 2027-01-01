# Life Gift ERP

## Phát triển sản phẩm → KPI nghiên cứu

- Mở `/research/rewards`. Tổng Giám đốc chọn sáu tài khoản có quyền R&D. Phó nhóm công thức được phân công cho mình hoặc nhân sự R&D đang hoạt động và đề xuất thưởng. Người thực hiện có thể gửi kết quả tại KPI. Người phụ trách chung của hồ sơ vẫn quản lý tiến độ chung.
- Chọn từng sản phẩm đã chuyển từ CRM hoặc một kế hoạch R&D độc lập. Chỉ dùng một nguồn cho cùng một kết quả. Mỗi dòng nguồn chỉ được duyệt một lần. Mức đề xuất 4 hoặc 8 triệu đồng và kỳ thưởng do phó nhóm chọn sau khi đối chiếu kết quả. Tổng Giám đốc duyệt hoặc trả lại. Khi đổi nhóm, đề xuất chờ duyệt phải trình lại. Các khoản đã duyệt giữ nguyên.
- Quỹ khen thưởng, phúc lợi nhận 30%, nhóm R&D nhận 70%. Giữ tỷ trọng trong nhóm theo cơ cấu tháng 8–9. Trong 60 phần bằng nhau của nhóm, trưởng nhóm nhận 13, hai phó nhóm mỗi người 10, ba thành viên mỗi người 1. Người thực hiện nhận thêm 24 phần (40% phần nhóm), kể cả khi tự nhận. Nhân sự R&D ngoài sáu người khi được giao chỉ nhận phần thực hiện. Chênh lệch làm tròn đến đồng được bù vào phần trưởng nhóm để tổng khớp tuyệt đối.
- Tháng thưởng là tháng trên đề xuất. Quỹ chuyển số dư qua tháng sau. Tổng Giám đốc ghi chứng từ chi thưởng nhóm riêng với khoản chi quỹ. ERP ghi sổ và lưu lịch sử, không chuyển tiền. Không nhập hồi tố các khoản trong bảng mẫu.

## Kinh doanh → KPI và thu nhập

Mở `/sales/rewards` hoặc chọn thẻ thưởng trên Bàn làm việc. Mỗi NVKD chỉ xem thu nhập của mình. Người quản lý Kinh doanh có thêm mục Quỹ thưởng chưa phân bổ. Quản trị viên và Tổng giám đốc quản lý quỹ, cấu hình tỷ lệ theo tháng hiệu lực từ kỳ tiếp theo và xác nhận chứng từ chi. Chức danh trợ lý không tham gia.

- Tạo đơn bán hàng cho hợp đồng mới hoặc tái đơn. Dùng giá đã chốt trên đơn hoặc để kế toán xác nhận giá trị hợp đồng ở mục Thanh toán. Đơn có giá trị và chưa thu đủ chỉ dùng dự tính. Hồ sơ ký riêng chưa liên kết đơn không tự sinh thưởng.
- ERP cộng tiền cọc và các lần thu còn hiệu lực, tính tối đa giá trị đơn một lần vào tháng thu đủ. Tính thưởng trên tổng doanh số cá nhân đủ điều kiện trong tháng. Từ đồng đầu tiên áp dụng 0,30%, từ 300 triệu 0,35%, từ 500 triệu 0,40%, từ 1 tỷ 0,45%. Xem các mức tiếp theo trong Bảng tỷ lệ. Vượt mốc cuối đã duyệt thì chờ bổ sung chính sách. Làm tròn tổng thưởng và 70% của NVKD đến đồng gần nhất, phần còn lại vào quỹ phòng.
- Đối chiếu NVKD trước khi chốt. ERP ưu tiên chỉ định riêng, rồi người phụ trách CRM, sau đó người lập đơn nếu CRM để trống. Chỉ định riêng và thay đổi phân bổ đều lưu người thao tác, thời điểm và lý do.
- Sau khi hết tháng, người quản lý chốt doanh số và tỷ lệ. Quỹ được phân bổ theo kỳ trong giới hạn số dư. Có thể hủy khoản phân bổ trước khi xác nhận chi. Xác nhận đã chi sẽ khóa phân bổ kỳ đó và lưu số dư. ERP chỉ ghi nhận chứng từ, không chuyển tiền. Khi có thay đổi chứng từ sau chốt, đối chiếu cảnh báo trước khi chi. Không tự tính lại kỳ đã chốt hoặc tính trùng đơn ở kỳ khác.

## Dung lượng máy chủ và lưu tệp

Từ bản này, ERP chỉ tối ưu tệp mới khi lưu. Các phiên bản và tệp cũ vẫn đọc trực tiếp như trước. Với tệp từ 1 KB đến 150 MB, ERP tính SHA-256, đối chiếu nội dung trước khi dùng chung dữ liệu, rồi chọn bản nén zlib nếu nhỏ hơn. Tên, quyền xem, phiên bản và trạng thái ký vẫn thuộc từng hồ sơ. Khi tải xuống, ERP kiểm tra kích thước và SHA-256. Việc xóa liên kết cuối cùng giải phóng dữ liệu cho SQLite tái sử dụng. Kích thước tệp cơ sở dữ liệu trên đĩa có thể giữ nguyên.

Ảnh đại diện, ảnh bìa và ảnh bài đăng mới từ 256 KB có thể chuyển sang WebP nhẹ hơn khi vượt cạnh dài tương ứng 800, 1.920 và 2.048 pixel. Ảnh đính kèm nghiệp vụ, PDF kể cả bản scan, Word, Excel và bản ký được giữ nguyên từng byte. Có thể dán đường dẫn Google Drive trong Thư viện để lưu tài liệu lớn bên ngoài.

Quản trị viên và Tổng giám đốc mở **Tài khoản → Dung lượng máy chủ** để xem dung lượng khả dụng và số byte tiết kiệm so với tổng nội dung các lượt tệp đã qua tối ưu. Thống kê loại trừ chi phí chỉ mục và các tệp cũ chưa chuyển đổi. Trang chủ và Bàn làm việc hiển thị cảnh báo khi tải trang ở các mốc 70%, 85%, 95% của ổ đĩa chứa SQLite, theo lượng trống dịch vụ được phép sử dụng. Quy trình triển khai không sinh thêm cache Python trong các bản phát hành mới. ERP không tự xóa hồ sơ hay bản sao lưu.

### Lưu ý cho IT khi sao lưu hoặc hạ phiên bản

Lưu toàn bộ cơ sở dữ liệu SQLite bằng công cụ sao lưu SQLite nhất quán. Bảng `attachment_objects` và các bảng nghiệp vụ phải đi cùng nhau. Việc chép riêng tệp chính khi ERP đang ghi có thể bỏ sót giao dịch. Không đưa bản sao chứa dữ liệu nội bộ vào thư mục công khai.

**Không chạy bản ERP cũ trực tiếp trên dữ liệu có tệp mới đã tối ưu.** Nếu cần hạ phiên bản sau khi đã phát sinh tệp mới, dừng ghi, giữ bản dự phòng an toàn và dùng mã phiên bản mới để xuất một bản tương thích riêng. Xác minh tệp, phân quyền và chủ sở hữu trước khi chuyển dịch vụ sang bản đã kiểm tra.

```sh
python3 storage_migrate.py /path/to/offline.sqlite3 /path/to/compatible.sqlite3 --restore-inline
```

Chỉ khi có yêu cầu riêng để tối ưu dữ liệu lịch sử, IT có thể bỏ tùy chọn `--restore-inline` để tạo bản tối ưu từ bản sao ngoại tuyến. Công cụ từ chối ghi đè, kiểm tra liên kết và nội dung rồi chạy kiểm tra SQLite. Không có bước chuyển đổi lịch sử tự động khi triển khai.

## Chạy thử CRM

Ứng dụng thử nghiệm chạy tại máy cá nhân và dùng dữ liệu mẫu. Cần Python 3.10 trở lên. SQLite lưu dữ liệu sau khi tắt ứng dụng.

```sh
python app.py --create-admin admin
python app.py
python -m unittest discover -s tests -v
```

Mở http://127.0.0.1:8000 để xem tổng quan điều hành và các phân hệ. Thẻ khách hàng và cơ hội lấy số liệu từ CRM. Các phân hệ còn lại có hồ sơ minh họa, lọc theo trạng thái và xem chi tiết mẫu.

Chọn **Mở CRM** để tạo khách hàng bằng số điện thoại hoặc email, rồi tạo nhiều cơ hội sản phẩm cho cùng khách. Mỗi cơ hội có thị trường, loại đơn và tiến độ riêng. Có thể dùng `--db` để chọn tệp dữ liệu mẫu riêng.

## Triển khai trên máy chủ Linux

Hướng dẫn [cài sao lưu mã hóa và thử khôi phục](SAO-LUU.md) dùng một dịch vụ riêng trên VPS. Triển khai ERP chưa tự bật lịch sao lưu.

Yêu cầu máy chủ Linux dùng systemd, Git, GNU coreutils, util-linux (`flock`), curl, tar và Python 3.10 trở lên ở `/usr/bin/python3`. Cổng nội bộ mặc định là 8000. Khi dùng reverse proxy HTTPS, chuyển tiếp đến `http://127.0.0.1:8000` với header `Host: 127.0.0.1:8000` và đặt `X-Forwarded-Proto: https` tại proxy để ERP dùng cookie Secure.

### Cài một lần

Chạy từ tài khoản Linux thực hiện triển khai và cấp cho tài khoản đó quyền đọc repo GitHub. Nếu repo yêu cầu xác thực, cấu hình deploy key chỉ đọc và clone bằng SSH.

```bash
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin life-gift-erp
sudo install -d -o "$(id -un)" -g "$(id -gn)" -m 0755 /opt/life-gift-erp
sudo install -d -o life-gift-erp -g life-gift-erp -m 0700 /opt/life-gift-erp/shared
cd /opt/life-gift-erp
git clone https://github.com/thanhtranplvn-tech/lg-erp.git source
cd source
sudo install -m 0644 deploy/life-gift-erp.service /etc/systemd/system/life-gift-erp.service
sudo systemctl daemon-reload
sudo systemctl enable life-gift-erp.service
```

Để chạy một lệnh mỗi lần, quản trị viên có thể dùng `visudo` để cấp đúng hai lệnh cho tài khoản triển khai. Thay `deployuser` và xác minh đường dẫn `systemctl` bằng `command -v systemctl`.

```sudoers
deployuser ALL=(root) NOPASSWD: /usr/bin/systemctl restart life-gift-erp.service, /usr/bin/systemctl stop life-gift-erp.service
```

### Cập nhật mỗi lần

Khi có thay đổi chính tệp `deploy.sh`, cập nhật thư mục nguồn trước khi chạy. Lệnh sau dừng nếu nhánh hiện tại không thể cập nhật thẳng từ `origin/main`.

```bash
git -C /opt/life-gift-erp/source pull --ff-only origin main && bash /opt/life-gift-erp/source/deploy.sh
```

Các lần cập nhật chỉ thay đổi mã ứng dụng có thể chạy trực tiếp.

```bash
bash /opt/life-gift-erp/source/deploy.sh
```

Sau khi thấy **Đã khởi chạy**, có thể đóng PuTTY. Lệnh mặc định theo dõi tiến độ và trả mã kết quả khi kết thúc. Nhấn Ctrl+C để dừng xem, tiến trình triển khai vẫn chạy. Thêm `--start` nếu muốn trở lại dòng lệnh ngay sau khi khởi chạy. Chỉ coi là thành công khi đã thấy **Đã hoàn tất**.

Khi kết nối lại, xem tình trạng lần gần nhất bằng lệnh sau.

```bash
bash /opt/life-gift-erp/source/deploy.sh --status
```

Thay `--status` bằng `--follow` để đọc nhật ký và tiếp tục theo dõi. Cả hai lệnh đều không khởi chạy bản mới. Nếu đã có tiến trình triển khai, khóa `deploy.lock` ngăn chạy trùng. Nhật ký đầy đủ ở `/opt/life-gift-erp/deploy-latest/log`. Mỗi lần chạy có thư mục riêng, chỉ tài khoản triển khai hoặc root có thể đọc.

Mỗi bài kiểm thử hiện thứ tự, tên và thời gian. Sau 20 giây không có dòng mới, màn hình theo dõi sẽ nhắc tiến trình vẫn chạy. Nếu một bài hoặc bước chuẩn bị kiểm thử quá 5 phút, Python in vị trí đang chờ của các luồng rồi dừng. Giới hạn tổng cho kiểm thử là 60 phút. Lỗi lấy mã, biên dịch hoặc kiểm thử đều dừng trước khi chuyển bản. Để kiểm tra riêng luồng R&D, chạy `/usr/bin/python3 -m unittest discover -s tests -p test_research.py -v -b` trong thư mục bản cần kiểm tra.

Script lấy commit mới nhất từ `origin/main`, tạo bản phát hành trong `releases/`, biên dịch mã Python, chạy test, chuyển `current` sang bản mới và kiểm tra HTTP sau khi khởi động lại. Nếu bản mới lỗi, script thử khôi phục bản chạy trước và trả mã lỗi. Dữ liệu ở `shared/life-gift.sqlite3` nằm ngoài các bản phát hành. Rollback hiện áp dụng cho mã nguồn. Khi bổ sung migration, cần có quy trình sao lưu và phục hồi dữ liệu tương ứng.

Xem lỗi dịch vụ bằng `sudo journalctl -u life-gift-erp.service -n 100 --no-pager`. Để xem bản chạy thử qua SSH, chuyển tiếp cổng bằng `ssh -L 8000:127.0.0.1:8000 deployuser@server`, rồi mở http://127.0.0.1:8000.

### Tính giá gia công và xuất PDF

Trên Ubuntu, cài ReportLab và phông tiếng Việt một lần trước khi triển khai bản có tính năng xuất PDF.

```bash
apt-get update && apt-get install -y --no-install-recommends python3-reportlab python3-pil fonts-dejavu-core && bash /opt/life-gift-erp/source/deploy.sh
```

**Quyền xem công thức trong Yêu cầu báo giá**

Trong phòng Kinh doanh, người tạo phiếu, người phụ trách khách trên CRM, người đang xử lý phiếu và người được chỉ định nhận kết quả có thể xem chi tiết. ERP kiểm tra lại vai trò khi mở phiếu hoặc tải tệp, kể cả với phiên bản trước. Bàn giao khách chỉ chuyển quyền gắn với CRM. Người tạo phiếu vẫn có quyền theo vai trò người tạo.

KHVT – Kho có quyền báo giá được xem đầu vào để tiếp nhận và tính giá. KT–NS chỉ xem các phiên bản mình kiểm tra trên phiếu đang được giao. Quản trị viên, Tổng giám đốc và người duyệt được phân công có quyền xem chi tiết theo luồng duyệt. Phiếu cũ chuyển cho cả phòng quản lý vẫn theo bước duyệt chung. Bản nháp riêng chỉ dành cho người tạo.

Người chỉ được xem tiến độ không thấy nội dung kỹ thuật, ghi chú và tệp đính kèm. Để giữ kín công thức, ghi thành phần trong phần chi tiết hoặc tệp công thức. Tên sản phẩm vẫn hiện trong danh sách và thông báo.

Quản trị viên hoặc Trưởng phòng KHVT – Kho mở **Yêu cầu báo giá → Bảng giá gia công và vật tư**. Nạp tab chi phí gia công đã chốt từ XLSX và lưu đơn giá vốn trước VAT theo mã vật tư. Bảng gia công có các cột **Dạng sản phẩm**, **Quy cách** và mốc số lượng theo đơn vị gia công. Mỗi lượt nạp tạo một phiên bản bảng giá.

KHVT – Kho mở **Tính giá từ danh mục** sau khi tiếp nhận yêu cầu. Chọn vật tư, điền định mức theo gói, viên, thành phẩm hoặc lô, rồi kiểm tra VAT và tỷ lệ giá bán cho từng sản phẩm. ERP tính riêng phần vật tư mua dư theo MOQ và đưa phí này vào thư báo giá khi người lập bật tùy chọn. Kế toán xác nhận để tạo PDF trình duyệt. Kinh doanh nhận bản PDF đã được duyệt trong yêu cầu báo giá.

### Nginx và HTTPS

Trỏ bản ghi DNS của `erp.lifegiftvietnam.com` về máy chủ Nginx. Virtual host trong `deploy/nginx/life-gift-erp.conf` dùng cổng 80/443 và chuyển tiếp đến ERP trên loopback. Cấu hình site phụ độc lập với virtual host của website chính.

1. Cấp chứng chỉ TLS cho tên miền phụ trước khi bật khối `listen 443 ssl`. Với Certbot webroot, bật riêng khối cổng 80 trước, tạo thư mục `/var/www/letsencrypt`, kiểm tra cấu hình và reload Nginx. Sau đó chạy `sudo certbot certonly --webroot -w /var/www/letsencrypt -d erp.lifegiftvietnam.com`. Nếu máy chủ đã có chứng chỉ hợp lệ, điền đường dẫn chứng chỉ và khóa hiện có.
2. Chạy deploy để cập nhật mã ứng dụng và tạo tài khoản quản trị viên ERP. Nhập mật khẩu trực tiếp khi được hỏi.

```bash
bash /opt/life-gift-erp/source/deploy.sh
sudo -u life-gift-erp /usr/bin/python3 /opt/life-gift-erp/current/app.py --db /opt/life-gift-erp/shared/life-gift.sqlite3 --create-admin admin
```

3. Sau khi ứng dụng cập nhật và đã có quản trị viên, cài virtual host từ bản đã triển khai vào thư mục Nginx đang include. Ví dụ sau dùng `conf.d/*.conf`. Nếu đã tạo cấu hình cổng 80 cho bước cấp TLS, dùng cùng một tệp site để tránh khai báo trùng.

```bash
sudo install -m 0644 /opt/life-gift-erp/current/deploy/nginx/life-gift-erp.conf /etc/nginx/conf.d/life-gift-erp.conf
sudo nginx -t && sudo systemctl reload nginx
curl -sS -o /dev/null -w '%{http_code}\n' https://erp.lifegiftvietnam.com/
```

URL HTTPS trả `303` đến màn hình đăng nhập ERP khi chưa có phiên. Đăng nhập bằng quản trị viên và mở **Tài khoản** để tạo thành viên. Thành viên có quyền sử dụng CRM nhưng quyền tạo tài khoản thuộc quản trị viên. Phân quyền theo phòng vẫn thuộc phạm vi triển khai tiếp theo. Với Certbot webroot, cấu hình reload Nginx sau khi gia hạn thành công.

Nhân viên có thể bấm **Đăng ký thành viên** ở màn hình đăng nhập và tự đặt mật khẩu. Admin mở **Tài khoản → Đăng ký chờ duyệt**, xác minh tên đăng nhập với nhân viên rồi bấm **Duyệt tài khoản**. Nhân viên đăng nhập được sau khi duyệt, với vai trò thành viên.

### Cập nhật bảo mật máy chủ đã chạy ERP

Lệnh deploy cập nhật bản phát hành ứng dụng. Nếu áp dụng cấu hình Nginx và systemd mới, dùng hai tệp trong thư mục `/opt/life-gift-erp/current/deploy/`. Kiểm tra đường dẫn site đang dùng và giữ các tùy chỉnh TLS hoặc proxy của máy chủ khi hợp nhất. Sao lưu cấu hình đang chạy trước khi cài.

- Đối với Nginx, áp dụng cấu hình site, chạy `nginx -t` rồi `systemctl reload nginx` khi kiểm tra thành công. Nếu kiểm tra lỗi, khôi phục tệp cấu hình vừa sao lưu. Sau khi reload, kiểm tra trang đăng nhập qua HTTPS và header `Strict-Transport-Security`. HSTS chỉ áp dụng cho tên miền ERP.
- Đối với systemd, chạy `systemd-analyze verify /opt/life-gift-erp/current/deploy/life-gift-erp.service` trước khi cài unit. Chạy `systemctl daemon-reload` và khởi động lại ERP vào giờ ít người dùng. Kiểm tra `systemctl is-active life-gift-erp` và truy cập thử trang đăng nhập.
- Rà dịch vụ lắng nghe với `ss -lntp` và trạng thái tường lửa với `ufw status verbose` hoặc tường lửa của nhà cung cấp. ERP dùng cổng 8000 trên loopback. Giữ một phiên SSH đang hoạt động và xác minh đăng nhập bằng khóa trong phiên mới trước khi đổi chính sách SSH hoặc tường lửa.
- Kiểm tra cập nhật bảo mật Ubuntu và sao lưu SQLite định kỳ bằng công cụ sao lưu của SQLite. Kiểm thử khôi phục trên môi trường riêng. Cấu hình tường lửa và bản sao lưu cần kiểm tra trực tiếp trên máy chủ.

## Phác thảo ERP

### Hồ sơ tiến độ và nhập dữ liệu Drive

Trong phân hệ được cấp quyền, chọn **Tạo hồ sơ** hoặc mở một hồ sơ có sẵn. Nhân viên có thể ghi báo cáo, cập nhật giai đoạn, trạng thái, phần trăm, người phụ trách và hạn xử lý. Hồ sơ có trường riêng theo phân hệ và lưu lịch sử người cập nhật. Dùng cùng mã dự án để mở hồ sơ liên quan giữa các phòng.

Mỗi cập nhật hỗ trợ một tệp PDF, Word, Excel, CSV, TXT, PNG hoặc JPG tối đa 4 MB. Tệp nằm trong SQLite và chỉ người có quyền phân hệ mới tải được. Sau khi cập nhật mã lần đầu cho tính năng này, áp dụng virtual host Nginx mới từ `current/deploy/nginx/` để mở giới hạn tải tệp trên đường dẫn hồ sơ.

Admin vào **Tài khoản → Nhập dữ liệu Drive** và chọn tệp JSON đã đối chiếu. Dữ liệu CRM bổ sung hồ sơ khách và đường dẫn nguồn. Các roadmap nhập với nhãn **Dữ liệu lịch sử**, giữ ghi chú nguồn và để trống tiến độ phần trăm, người phụ trách và hạn xử lý. Lần nhập lại cùng tệp bỏ qua các dòng đã có. Tên trùng với nhiều hồ sơ CRM được ghi nhận là cần đối chiếu.

### Các đợt triển khai

| Đợt | Luồng | Điều kiện nghiệm thu |
| --- | --- | --- |
| 1 | Tài khoản, tám phòng và RA, CRM, giao việc, thông báo | Một khách có ba cơ hội độc lập, nhân viên nhận và xác nhận công việc, trưởng phòng chỉ giao trực tiếp trong phạm vi được phân quyền. |
| 2 | R&D, vòng mẫu, báo giá, cọc, hợp đồng, RA và nhãn | Một đơn in tham chiếu đúng phiên bản BB1 đã chốt. Thay đổi sau in chỉ ra các chứng từ và lịch giao bị ảnh hưởng. |
| 3 | Mua hàng, kho, sản xuất, QC, QA, cơ điện, giao hàng | Nhận hàng từng phần, mua 25 kg dùng 10 kg còn 15 kg dành cho khách. Truy xuất hai chiều giữa lô vật tư, thành phẩm và giao hàng. |
| 4 | Tài chính, nhân sự, điều hành, AI, triển khai | Đối chiếu công nợ và giá thành, kiểm tra quyền và nguồn của câu trả lời AI, diễn tập khôi phục trên môi trường tách biệt. |

Chi tiết đơn hàng liên kết khách hàng, cơ hội, dự án, báo giá, hợp đồng, lệnh và lô sản xuất, giao hàng và công nợ. Mỗi mốc có bản ghi nguồn, người phụ trách và thời điểm cập nhật.

Phần hiện tại là lát cắt CRM của đợt 1. Trước khi mở cho nhiều người dùng, bổ sung tài khoản, phiên đăng nhập, ma trận vai trò và phạm vi dữ liệu ở máy chủ. Đợt 1 còn cần nhiều đầu mối liên hệ, lịch trao đổi, người phụ trách, giao việc và push. Chốt cơ sở dữ liệu sản xuất sau khảo sát máy chủ, tải ghi đồng thời và nhu cầu phục hồi.

## Báo cáo điều hành

Bản tổng quan của Ban Tổng giám đốc đưa hồ sơ đang chờ duyệt, rủi ro hạn giao, lô cần xử lý chất lượng và các phiếu chi đã duyệt đến hạn lên đầu trang. Mỗi chỉ số mở danh sách hồ sơ tương ứng. Báo cáo có bộ lọc theo kỳ, trạng thái và nội dung tìm kiếm.

- Sản xuất và giao hàng tính rủi ro theo từng kế hoạch đã phát hành. Sản lượng thực tế và số đã giao lấy từ hồ sơ lô cùng chứng từ giao đã ghi nhận.
- Chất lượng và kho hiển thị lô đang kiểm, không đạt, tạm giữ, được duyệt hoặc đã loại. Tồn sản phẩm Life Gift dùng số liệu hiện tại.
- Đơn bán hàng được cấp mã `SO-` khi lưu. Số PO do khách gửi là trường tham chiếu riêng. Hồ sơ cũ tra theo mã SO hoặc số PO đã ghi nhận.
- Tài chính lấy số tiền từ đề nghị thanh toán nhà cung cấp. Báo cáo phân biệt chờ duyệt, đã duyệt chờ chi và đã xác nhận chi. Người xem cần quyền ở phân hệ nguồn.

## Chất lượng và truy xuất theo lô

- Kho mở **Danh mục vật tư**, chọn nguyên liệu và nhập lô. ERP tạo hồ sơ cách ly và chuyển việc đến QC trong **Bàn làm việc**. Kho có quyền danh mục mua hàng có thể chọn nhà cung cấp. Số chứng từ nhập hoặc CoA có thể ghi ngay khi nhận.
- QC ghi mã hồ sơ, tiêu chuẩn cơ sở, kết luận và đính kèm nhiều tệp. Mỗi tệp tối đa 10 MB, mỗi lượt tối đa 25 MB. Kết quả và lần kiểm cũ được giữ trong hồ sơ. Nếu không đạt, QA ghi lý do và quyết định kiểm lại hoặc loại lô.
- Trưởng phòng hoặc người được cấp quyền QA rà soát kết quả. Lô nguyên liệu cần người được cấp quyền QC khác người ghi kết quả xác nhận xuất dùng. Lô thành phẩm cần người được cấp quyền QA khác người ghi kết quả duyệt xuất xưởng.
- Khi lệnh sản xuất đã phát hành, Sản xuất hoặc QA có quyền duyệt chọn **Bật kiểm soát lô** ở lô chưa chạy. Nếu là hàng Life Gift, chọn SKU được liên kết. Kho ghi số lượng cấp từ từng lô còn hạn đã được duyệt. Sản xuất chốt sản lượng thực tế để chuyển QC. Kho ghi chứng từ giao lô gia công tại hồ sơ chất lượng. Hàng Life Gift đi qua đơn giữ hàng và giao hàng của phân hệ Sản phẩm Life Gift.
- Bật kiểm soát từ một lệnh mới để thử toàn trình. Các lần nhập nguyên liệu cũ thiếu xác nhận được ghi rõ trong danh mục. Các lô đã chạy trước khi bật kiểm soát theo dõi theo quy trình hiện hành. **Chất lượng → Chất lượng theo lô** hiển thị hồ sơ liên quan, tệp xem trước và lịch sử của từng quyết định.

## Bật chat trong ERP

Quản trị viên cấp quyền **Trợ lý thông minh** trong phần phân quyền nhân viên. Nhân viên mở **Danh mục → Trợ lý thông minh** hoặc `/module/assistant`.

- **Hỏi ERP** tra cứu theo từ khóa có dấu hoặc không dấu. ERP trả hướng dẫn, đường dẫn nghiệp vụ, lịch đào tạo và tên hồ sơ còn hiệu lực theo quyền người hỏi. Không cần khóa API. Nội dung tệp và hội thoại cá nhân không được dùng làm nguồn.
- Khi có quyền **Sản phẩm Life Gift**, nhập tên hoặc mã SKU để xem quy cách trong khung. Giá đề xuất theo catalogue chỉ hiện với tài khoản đồng thời có quyền sales, finance hoặc reports. Mở từng mã để đối chiếu nhãn, ngày tài liệu và các điểm cần RA xác minh.
- **Google** không tự mở tab. Khi chưa cấu hình, ERP chỉ tạo liên kết. Nhân viên chủ động mở liên kết trong tab hiện tại sau khi đã lưu công việc. Không nhập thông tin nội bộ.
- Để tìm trong khung, cấu hình `LG_GOOGLE_SEARCH_CX` là ID công cụ [Programmable Search](https://developers.google.com/custom-search/docs/element) của công ty, kiểm tra phạm vi website và thử trên môi trường riêng trước khi bật. Chỉ khi bấm **Tìm trong khung**, một khung tách biệt tải thành phần Google. Từ khóa được gửi trực tiếp từ trình duyệt, không kèm chat ERP hay hồ sơ. Phạm vi kết quả phụ thuộc công cụ. Xóa biến để tắt.
- **AI công ty** chỉ xuất hiện khi máy chủ có khóa API. Chi phí API tách riêng với gói ChatGPT cá nhân. ERP không sử dụng phiên ChatGPT của người quản trị. Trên máy dùng chung, mỗi người nên dùng hồ sơ trình duyệt riêng và đăng xuất khi xong việc.

ERP giữ hội thoại trong bộ nhớ của tab, xóa khi rời trang, đổi chế độ hoặc bấm **Xóa chat**. ERP không lưu câu hỏi vào cơ sở dữ liệu. Lệnh xóa không xóa dữ liệu đã gửi đến dịch vụ bên ngoài.

Để bật AI công ty, tạo `/etc/life-gift-erp-openai.env` với quyền `0600` cho `root`. Thêm biến `OPENAI_API_KEY` với khóa API của dự án OpenAI riêng cho công ty.

Mở `systemctl edit life-gift-erp` và thêm cấu hình sau.

```ini
[Service]
EnvironmentFile=/etc/life-gift-erp-openai.env
```

Chạy `systemctl restart life-gift-erp`. Biến `OPENAI_ASSISTANT_MODEL` có thể đặt trong cùng tệp để chọn mô hình hỗ trợ tra cứu web. Trong chế độ AI, ERP gửi câu hỏi và tối đa ba lượt gần nhất của đoạn chat AI hiện tại tới OpenAI với `store: false`. Không nhập dữ liệu mật, công thức, thông tin khách hàng hoặc hồ sơ nhân sự.
