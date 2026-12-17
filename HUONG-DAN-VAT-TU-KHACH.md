# Life Gift · Vật tư khách đã thanh toán và gửi kho

## Kho đối chiếu số dư

Vào **Kho và vật tư → Vật tư khách lưu kho**, chọn khách hàng rồi bấm **Tra cứu**.

- Với tồn trước khi dùng ERP, chọn **Nhập tồn đầu kỳ**. Đối chiếu mã vật tư, số lô, phiên bản bao bì, số lượng còn lại, đơn giá khách đã trả trước VAT, chứng từ và hạn dùng.
- Với đơn bán hàng lập từ báo giá ERP, kiểm tra **Chờ đối chiếu thanh toán và nhập kho**. Chỉ ghi sổ sau khi đã xác nhận thanh toán và hàng thực tế. Nếu có sai lệch, đối chiếu với Kế toán trước khi ghi. Không nhập cùng khoản dưới dạng tồn đầu kỳ.
- Lô trùng mã vật tư và số lô với Kho phải đúng chủ hàng, được QA duyệt và còn hạn. Nếu chưa liên kết được với lô thực tế, Kho chịu trách nhiệm đối chiếu thủ công. Dùng **Tạm khóa** khi cần xác minh.
- Sổ này theo dõi quyền sử dụng vật tư đã thanh toán. Kho và QA vẫn thực hiện quy trình nhập, xuất và kiểm soát chất lượng thực tế.

## KHVT lập báo giá

1. Trong **Giá vật tư**, chọn đúng mã. Nếu có tồn khách, đánh dấu lô phù hợp. Khi chọn nhiều lô, ERP ưu tiên hạn gần nhất. Nếu không dùng, ghi lý do.
2. Ô **Tồn Life Gift phân bổ** chỉ dành cho hàng của Life Gift. Lượng khách cấp dùng cho hàng khách giao thêm. Không nhập lại phần đã chọn từ sổ.
3. Nhập MOQ và bội số mua của nhà cung cấp. Ở **Đơn giá riêng theo cỡ lô**, chỉ điền khi có giá riêng hoặc muốn đặt nhiều hơn để được giá tốt. Lượng mua là tổng lượng đặt mới.
4. Trong **Số lượng và điều kiện**, kiểm tra phần mua dư cho từng mức. Chọn **Khách trả theo giá vốn · lưu kho tái đơn** khi đã thống nhất với khách. Chọn bán đứt nếu không tiếp tục quản lý phần này cho khách.
5. Bấm **Tính thử**, mở chi tiết giá vốn và kiểm tra trước khi gửi Kế toán. Khoản lưu kho thu riêng đã có trong tổng thanh toán, không tính vào biên lãi sản xuất.

## Ví dụ tái đơn

Nhu cầu 20 kg đã gồm hao hụt. Khách còn 5 kg đủ điều kiện. Giả sử Life Gift không phân bổ thêm hàng tồn.

| Điều kiện | Dùng tồn khách | Tính vào sản phẩm | Mua mới | Khách trả riêng để lưu kho |
|---|---:|---:|---:|---:|
| Đặt được 15 kg | 5 kg | 15 kg | 15 kg | 0 kg |
| MOQ 25 kg | 5 kg | 15 kg | 25 kg | 10 kg |

Giá mới chỉ áp dụng cho phần phát sinh. Không trừ thêm tiền 5 kg lần nữa.

## Khi chốt đơn

Số dư có trên sổ khách nhưng chưa tìm thấy lô thực tế chỉ dùng để dự tính có cảnh báo. Trước khi ghi xuất, Kho đối chiếu đúng vật tư, mã lô, chủ hàng, đơn vị, hạn dùng và trạng thái QA. Lô đã giữ cho đơn khác phải còn đủ phần đã giữ sau khi cấp. Khi Kho cấp trước, ERP đối chiếu theo đúng dòng đơn bán để tránh trừ hai lần.

Báo giá không giữ hàng. Khi Kinh doanh lập Sales Order từ phương án khách đã chọn, ERP kiểm tra lại và giữ lượng sẽ dùng. Nếu không đủ, KHVT phải tính lại. Kho bấm **Xuất cho SO** theo chứng từ khi thực xuất, hoặc **Hủy giữ** kèm lý do nếu đơn dừng. Xem lại từng thao tác trong lịch sử của lô.
