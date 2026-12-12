# Kiểm tra tốc độ tải ERP

## Mốc đối chiếu ngày 12/12/2026

So với phiên bản bb8e120, trên máy cục bộ với SQLite tạm có 3.000 lô vật tư còn hạn và 150 lô chờ cấp vật tư đã có định mức được duyệt, chưa cấp lô nào. Thời gian tính bằng trung vị của 5 lượt GET sau một lần làm nóng, có phiên đăng nhập. Số truy vấn đo riêng từng hàm bằng `set_trace_callback`.

| Phần đo | Trước | Sau |
| --- | ---: | ---: |
| Trang chủ | 62 ms | 24 ms |
| Bàn làm việc | 52 ms | 33 ms |
| Đếm thông báo | 99 ms | 12 ms |
| Chi tiết lô chờ cấp vật tư | 136 ms | 44 ms |
| Truy vấn việc cần xử lý của lô | 451 | 1 |
| Truy vấn thông báo lô | 452 | 1 |
| Truy vấn danh sách lô có thể cấp | 3.005 | 6 |
| Dung lượng truyền style.css với trình duyệt hỗ trợ gzip | 188.911 byte | 33.033 byte |

Khi đã cấp một phần vật tư, còn hai truy vấn tổng hợp để so sánh số thực cấp với định mức và kiểm tra hạn dùng. Các thao tác ghi vẫn kiểm tra lại dữ liệu. Chạy `python -m unittest discover -s tests -p test_load_performance.py` để kiểm tra giới hạn truy vấn và quy tắc lưu tệp.

Thử tải cục bộ với 6 luồng, mỗi trang trong bảng được gọi 9 lần. Cả 36 yêu cầu đều thành công, trung vị 214 ms. Tốc độ qua mạng và thời gian hiển thị trên thiết bị nhân viên cần đo riêng.

## Sau triển khai

1. Mở mục Network trên trình duyệt, bật bộ nhớ đệm. Tải trang đăng nhập rồi chuyển giữa trang chủ và Bàn làm việc.
2. Kiểm tra đường dẫn CSS và JS có dấu phiên bản `?v=`, nhận gzip nếu hỗ trợ và được dùng lại khi chuyển trang. Đường dẫn cũ không kèm phiên bản có thể trả 304 khi trình duyệt gửi đúng ETag.
3. Kiểm tra HTML, thông báo và tệp đính kèm vẫn trả `Cache-Control: no-store`. Chỉ liệt kê tệp giao diện công khai trong `public_assets.py`. Sau khi thay tệp cần khởi động lại tiến trình ERP để tạo dấu phiên bản mới.
4. Nếu còn chậm, ghi lại đường dẫn, giờ, thời gian chờ phản hồi đầu tiên và thời gian tải để đối chiếu với nhật ký máy chủ. Tránh chia sẻ cookie và nội dung hồ sơ.
