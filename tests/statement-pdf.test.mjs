import {test} from 'node:test';
import assert from 'node:assert/strict';
import {extractStatement} from '../statement-pdf.mjs';

const report = `
  2. Các khoản giảm trừ doanh thu 02 VII.2 50,000 10,000
  3. Doanh thu thuần về bán hàng và cung cấp dịch vụ (10 = 01 - 02) 10 950,000 890,000
  1 2 3 4 5
  1. Doanh thu bán hàng và cung cấp dịch vụ 01 VII.1 1,000,000 900,000
  CÔNG TY TNHH DƯỢC PHẨM LIFE GIFT VIỆT NAM Mẫu số: B02-DN
  BÁO CÁO KẾT QUẢ HOẠT ĐỘNG KINH DOANH
  Kỳ kế toán Từ ngày 01/01/2026 đến ngày 30/9/2026
  Đơn vị tính: VND
  Chỉ tiêu Mã số Thuyết minh Kỳ này Kỳ trước`;

test('extract both columns even if rows are emitted in reverse order', () => {
    const expected = {type:'LG-B02-10',period:'2026-09',net:950000,prior:890000};
    assert.deepEqual(extractStatement(report), expected);
    assert.deepEqual(extractStatement(report.replaceAll(',', '.')), expected);
    assert.equal(extractStatement('B01-DN'), null);
});

test('reject changes in scope, wrong company, ambiguous or unreconciled totals', () => {
    for (const [from, to] of [['VND','nghìn đồng'], ['01/01','01/07'], ['30/9','29/9'],
        ['LIFE GIFT','EXAMPLE'], ['950,000','960,000'], ['890,000','980,000'],
        ['900,000','900,00'], ['Kỳ này Kỳ trước','Kỳ trước Kỳ này']]) {
        assert.throws(() => extractStatement(report.replace(from, to)), from);
    }
    assert.throws(() => extractStatement(report + report));
});
