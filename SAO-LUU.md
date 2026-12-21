# Sao lưu mã hóa Life Gift ERP

Dành cho quản trị viên Ubuntu. Tiến trình sao lưu đọc cơ sở dữ liệu SQLite ở `/opt/life-gift-erp/shared/life-gift.sqlite3`, gồm hồ sơ và tệp đã lưu trong cơ sở dữ liệu. Mã nguồn, cấu hình Nginx, tệp ngoài SQLite và lượt tải lên đang dở nằm ngoài phạm vi này.

## Cài lần đầu

Trên VPS đang chạy ERP theo README, dùng tài khoản root. Kiểm tra dung lượng trước khi chạy. Mỗi bản mã hóa xấp xỉ kích thước cơ sở dữ liệu. Nếu các thư mục cùng phân vùng, nên dự trù ít nhất 10 lần kích thước dữ liệu đang dùng cho các bản lưu và chỗ làm việc, cộng thêm dung lượng cho dữ liệu tăng trưởng.

```bash
df -h /var/backups /var/tmp /opt/life-gift-erp/shared
du -h /opt/life-gift-erp/shared/life-gift.sqlite3
bash /opt/life-gift-erp/source/deploy.sh &&
bash /opt/life-gift-erp/current/deploy/install-backup.sh
```

Trình cài đặt dùng Python hệ thống, cài thêm `python3-cryptography` nếu thiếu, tạo khóa riêng và chạy một lượt sao lưu có kiểm tra. Lịch 02:00 hằng ngày theo giờ Việt Nam được bật khi lượt đầu thành công. Khi có bản cập nhật riêng cho công cụ sao lưu, chạy lại lệnh cài sau khi triển khai. Việc cài lại giữ nguyên khóa và tạo thêm một bản.

- **Khóa** ở `/etc/life-gift-erp/backup.key` thuộc root, quyền 0600. Dùng kênh truyền tệp bảo mật để lưu thêm một bản khóa trong kho bí mật riêng hoặc USB mã hóa của công ty. Không dán nội dung khóa vào chat, Git hoặc nhật ký. Nếu mất khóa, các bản đã mã hóa sẽ không thể dùng để khôi phục.
- **Bản sao** ở `/var/backups/life-gift-erp/`, tên dùng giờ UTC và đuôi `.lgenc`. Sau khi kiểm tra thành công, chương trình chỉ dọn tệp theo đúng mẫu tên đã quá 7 ngày và luôn giữ ít nhất 7 bản nếu đã tạo đủ. Chạy thủ công nhiều lần sẽ cần thêm dung lượng.
- **Giới hạn** là dữ liệu đang chạy vẫn ở dạng SQLite gốc. Máy chủ giữ khóa để chạy tự động. Người kiểm soát root có thể đọc khóa và dữ liệu. Mất VPS có thể mất toàn bộ bản lưu tại chỗ. Khi có kho riêng, chuyển thêm các tệp `.lgenc` sang đó và giữ khóa tách biệt.

## Kiểm tra hoạt động

Trong ERP, đăng nhập quản trị viên và mở **Tài khoản → Sao lưu mã hóa**. Mục này chỉ đọc thời điểm bắt đầu và thành công từ dịch vụ. Nếu trên 26 giờ chưa có bản mới, hoặc lượt chạy gần nhất chưa xác nhận, xem nhật ký trên VPS.

```bash
systemctl list-timers --all life-gift-erp-backup.timer --no-pager
journalctl -u life-gift-erp-backup.service -n 20 --no-pager
```

Để tạo thêm một bản ngay, chạy `systemctl start life-gift-erp-backup.service`. Mỗi lượt dùng SQLite Online Backup để lấy ảnh chụp nhất quán. Trong thư mục tạm riêng có bản SQLite chưa mã hóa trong lúc xử lý. Chương trình xóa phiên đăng nhập trong bản sao, mã hóa AES-256-GCM theo từng khối đọc, giải mã thử, đối chiếu SHA-256 và chạy kiểm tra toàn vẹn SQLite trước khi công bố tệp. Nếu thiếu dung lượng, dữ liệu hỏng hoặc khóa không khớp, hãy xử lý nguyên nhân và chạy lại. Không tạo khóa thay thế để bỏ qua lỗi.

## Khôi phục thử trên máy riêng

Dùng máy Linux tin cậy có Python 3.10 trở lên và `python3-cryptography`. Chép hai công cụ `secure_backup.py` và `attachment_store.py` từ bản phát hành đã kiểm tra, tệp sao lưu và bản dự phòng khóa từ nơi giữ riêng. Chỉ cho người khôi phục đọc khóa. Thay các đường dẫn mẫu dưới đây bằng tệp thực tế.

```bash
umask 077
chmod 600 /root/recovery/backup.key
cd /root/recovery
python3 -I secure_backup.py --key backup.key verify ban-sao.lgenc
python3 -I secure_backup.py --key backup.key restore ban-sao.lgenc kiem-tra.sqlite3
python3 -I attachment_store.py kiem-tra.sqlite3
```

Lệnh `verify` không giữ lại bản giải mã. Lệnh `restore` yêu cầu tên đích mới và tạo tệp SQLite **chưa mã hóa**. Mở trong môi trường cách ly, đối chiếu số hồ sơ, ngày giao dịch và tệp đính kèm rồi xử lý bản thử theo quy định bảo mật. Khi cần khôi phục thật, quản trị viên phải xác định dữ liệu phát sinh từ thời điểm sao lưu, dừng ghi, giữ bản hiện tại để có thể quay lại và kiểm tra chủ sở hữu tệp trước khi chuyển sang dữ liệu đã phục hồi. Nhân viên sẽ đăng nhập lại.

Chạy bước kiểm tra tệp trên máy IT với bản phục hồi cô lập. Công cụ đọc SQLite, kiểm tra khóa ngoại, số liên kết và giải nén đối chiếu nội dung trong kho tệp tối ưu. Tệp cũ lưu trực tiếp chưa có dấu kiểm tra nội dung riêng. Mở thử cả hồ sơ cũ và tệp mới, ghi ngày, mã bản sao, số tệp và kết quả vào biên bản của IT. Việc kiểm tra này không bật lịch sao lưu trên VPS.
