// Only accept an unambiguous Life Gift B02-DN with both VND columns reconciled.
function amounts(text, anchor) {
    const pairs = [...text.matchAll(new RegExp(anchor.source + String.raw`\s+([\d.,]+)\s+([\d.,]+)(?=\s|$)`, 'gi'))];
    if (pairs.length !== 1) throw Error();
    return pairs[0].slice(1).map(raw => {
        if (!/^(?:\d{1,15}|\d{1,3}(?:,\d{3}){1,4}|\d{1,3}(?:\.\d{3}){1,4})$/.test(raw)) throw Error();
        return Number(raw.replace(/[.,]/g, ''));
    });
}

export function extractStatement(raw) {
    const text = raw.normalize('NFC').replace(/\s+/g, ' ');
    if (!/\bB02\s*[-–]\s*DN\b/i.test(text)) return null;
    if (!/CÔNG TY TNHH DƯỢC PHẨM LIFE GIFT VIỆT NAM/i.test(text) ||
        !/BÁO CÁO KẾT QUẢ HOẠT ĐỘNG KINH DOANH/i.test(text) ||
        !/Đơn vị tính\s*:?\s*(VND|VNĐ|đồng)(?=\s|$)/i.test(text) || !/Kỳ này Kỳ trước/i.test(text)) throw Error();
    const periods = [...text.matchAll(/Từ ngày 0?1\/0?1\/2026 đến ngày (\d\d)\/(\d{1,2})\/2026\b/gi)];
    if (periods.length !== 1) throw Error();
    const [, day, month] = periods[0];
    if (+month < 1 || +month > 12 || +day !== new Date(2026, +month, 0).getDate()) throw Error();
    const [net, prior] = amounts(text, /\(10\s*=\s*01\s*[-–]\s*02\)\s*10/);
    const gross = amounts(text, /doanh thu bán hàng và cung cấp dịch vụ 01(?: VII\.1)?/);
    const reductions = amounts(text, /các khoản giảm trừ doanh thu 02(?: VII\.2)?/);
    if (gross[0] - reductions[0] !== net || gross[1] - reductions[1] !== prior) throw Error();
    return {type:'LG-B02-10', period:'2026-' + month.padStart(2, '0'), net, prior};
}

export async function readStatement(file) {
    const pdf = await import('/pdf.min.mjs');
    pdf.GlobalWorkerOptions.workerSrc = '/pdf.worker.min.mjs';
    const task = pdf.getDocument({data:await file.arrayBuffer(), useWorkerFetch:false,
        useWasm:false, disableFontFace:true, isEvalSupported:false, stopAtErrors:true});
    try {
        const doc = await task.promise;
        if (doc.numPages > 40) throw Error();
        let result;
        for (let pageNumber = 1; pageNumber <= doc.numPages; pageNumber++) {
            const page = await doc.getPage(pageNumber);
            const {items} = await page.getTextContent();
            const row = extractStatement(items.map(i => i.str).join(' '));
            page.cleanup();
            if (!row) continue;
            if (result) throw Error();
            result = {...row, pageNumber};
        }
        if (!result) throw Error();
        return result;
    } finally {
        await task.destroy();
    }
}
