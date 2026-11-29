# Life Gift ERP

## Chạy thử CRM

Ứng dụng thử nghiệm chạy tại máy cá nhân và dùng dữ liệu mẫu. Cần Python 3.10 trở lên. SQLite lưu dữ liệu sau khi tắt ứng dụng.

```sh
python app.py
python -m unittest discover -s tests -v
```

Mở http://127.0.0.1:8000 để xem tổng quan điều hành và các phân hệ. Thẻ khách hàng và cơ hội lấy số liệu từ CRM. Các phân hệ còn lại có hồ sơ minh họa, lọc theo trạng thái và xem chi tiết mẫu.

Chọn **Mở CRM** để tạo khách hàng bằng số điện thoại hoặc email, rồi tạo nhiều cơ hội sản phẩm cho cùng khách. Mỗi cơ hội có thị trường, loại đơn và tiến độ riêng. Có thể dùng `--db` để chọn tệp dữ liệu mẫu riêng.

## Phác thảo ERP

| Đợt | Luồng | Điều kiện nghiệm thu |
| --- | --- | --- |
| 1 | Tài khoản, tám phòng và RA, CRM, giao việc, thông báo | Một khách có ba cơ hội độc lập, nhân viên nhận và xác nhận công việc, trưởng phòng chỉ giao trực tiếp trong phạm vi được phân quyền. |
| 2 | R&D, vòng mẫu, báo giá, cọc, hợp đồng, RA và nhãn | Một đơn in tham chiếu đúng phiên bản BB1 đã chốt. Thay đổi sau in chỉ ra các chứng từ và lịch giao bị ảnh hưởng. |
| 3 | Mua hàng, kho, sản xuất, QC, QA, cơ điện, giao hàng | Nhận hàng từng phần, mua 25 kg dùng 10 kg còn 15 kg dành cho khách. Truy xuất hai chiều giữa lô vật tư, thành phẩm và giao hàng. |
| 4 | Tài chính, nhân sự, điều hành, AI, triển khai | Đối chiếu công nợ và giá thành, kiểm tra quyền và nguồn của câu trả lời AI, diễn tập khôi phục trên môi trường tách biệt. |

Chi tiết đơn hàng liên kết khách hàng, cơ hội, dự án, báo giá, hợp đồng, lệnh và lô sản xuất, giao hàng và công nợ. Mỗi mốc có bản ghi nguồn, người phụ trách và thời điểm cập nhật.

Phần hiện tại là lát cắt CRM của đợt 1. Trước khi mở cho nhiều người dùng, bổ sung tài khoản, phiên đăng nhập, ma trận vai trò và phạm vi dữ liệu ở máy chủ. Đợt 1 còn cần nhiều đầu mối liên hệ, lịch trao đổi, người phụ trách, giao việc và push. Chốt cơ sở dữ liệu sản xuất sau khảo sát máy chủ, tải ghi đồng thời và nhu cầu phục hồi.
