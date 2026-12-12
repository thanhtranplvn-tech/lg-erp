import gzip
import re
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path

import public_assets
import quality
from app import create_server


class LoadPerformanceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.server = create_server(Path(temp.name) / 'temp.sqlite3', 0)
        self.addCleanup(self.server.server_close)

    def test_only_versioned_ui_assets_have_long_cache_lifetimes(self):
        thread = threading.Thread(target=self.server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

        def get(url, **headers):
            with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)) as conn:
                conn.request('GET', url, headers=headers)
                response = conn.getresponse()
                return response.status, response.headers, response.read()

        status, headers, page = get('/login')
        self.assertEqual(status, 200)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        url = re.search(r'href="(/style\.css\?v=[0-9a-f]+)"', page.decode())[1]
        status, headers, packed = get(url, **{'Accept-Encoding': 'br, gzip'})
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Encoding'], 'gzip')
        self.assertIn('immutable', headers['Cache-Control'])
        self.assertEqual(headers['Vary'], 'Accept-Encoding')
        self.assertLess(len(packed), 50 * 1024)
        css = gzip.decompress(packed)
        self.assertIn(b'/desk-studio.jpg?v=', css)
        status, uncompressed, body = get(url, **{'Accept-Encoding': 'gzip;q=0'})
        self.assertEqual(status, 200)
        self.assertEqual(body, css)
        self.assertNotEqual(uncompressed['ETag'], headers['ETag'])
        for path in ['/style.css', '/style.css?v=old']:
            status, raw, _ = get(path)
            self.assertNotIn('immutable', raw['Cache-Control'])
            status, _, body = get(path, **{'If-None-Match': raw['ETag']})
            self.assertEqual((status, body), (304, b''))
        self.assertNotIn('/app.py', public_assets.ASSETS)
        self.assertNotEqual(get('/app.py?v=1')[0], 200)
        private = '<img src="/community/images/1"><a href="/quotations/1/files/1">Tệp</a>'
        self.assertEqual(public_assets.versioned(private), private)

    def test_lot_queries_do_not_scale_per_record(self):
        db = sqlite3.connect(self.server.database)
        self.addCleanup(db.close)
        db.execute("INSERT INTO purchase_materials(name,kind,unit,pack) VALUES ('Test','material','kg','Box')")
        db.executemany("""INSERT INTO material_lots(material_id,lot,manufactured,expiry,quantity,received_by)
                          VALUES (1,?,'2025-01-01','2099-01-01','10','warehouse')""",
                       [(str(i),) for i in range(50)])
        db.execute("INSERT INTO quality_lots(material_lot_id,status) SELECT id,'released' FROM material_lots")
        db.execute("INSERT INTO quality_stock_tags SELECT id,NULL,'' FROM material_lots")
        db.execute("""INSERT INTO manufacturing_orders(code,line_id,customer_id,product,dosage,packaging,unit,note,creator,state)
                      VALUES ('MO',1,1,'Test','','','box','','warehouse','published')""")
        db.executemany("INSERT INTO manufacturing_lots(order_id,code,quantity) VALUES(1,?,20)",
                       [(str(i),) for i in range(20)])
        db.execute("INSERT INTO quality_lots(order_id,lot_code,status) SELECT order_id,code,'pending' FROM manufacturing_lots")
        db.execute("INSERT INTO quality_specs(lot_id,version,state) SELECT id,1,'approved' FROM quality_lots WHERE status='pending'")
        db.execute("INSERT INTO quality_spec_items SELECT lot_id,1,1,'0.3','' FROM quality_specs")
        db.execute("INSERT INTO quality_lot_events(lot_id,action,actor,note) SELECT lot_id,'spec_sign','qa','' FROM quality_specs")
        db.execute("INSERT INTO quality_material_use SELECT lot_id,1,'0.1','warehouse' FROM quality_specs")
        db.execute("INSERT INTO quality_material_use SELECT lot_id,2,'0.2','warehouse' FROM quality_specs WHERE lot_id%2=0")
        db.commit()
        scope = dict(actor='warehouse', warehouse=True, qa=False, qc=False,
                     qa_disposition=False, qc_release=False, production=False, management=False)
        calls = []
        db.set_trace_callback(calls.append)
        for source in (quality.queue, quality.notices):
            calls.clear()
            self.assertEqual(len(list(source(db, scope))), 10)
            self.assertLessEqual(len(calls), 3)
        calls.clear()
        self.assertEqual(len(list(quality.available_inputs(db, 51))), 49)
        self.assertLessEqual(len(calls), 6)
        db.execute("UPDATE quality_lots SET status='held' WHERE id=2")
        self.assertEqual(len(list(quality.queue(db, scope))), 20)
        with self.assertRaises(ValueError):
            quality.check_inputs(db, 52, check_expiry=True)
        db.execute("UPDATE quality_lots SET status='released' WHERE id=2")
        db.execute("UPDATE material_lots SET expiry='2020-01-01' WHERE id=2")
        self.assertEqual(len(list(quality.queue(db, scope))), 20)
        db.execute("UPDATE material_lots SET expiry='2099-01-01' WHERE id=2")
        db.execute("INSERT INTO quality_lot_events(lot_id,action,actor,note) VALUES(51,'allocate','warehouse','')")
        self.assertEqual(len(list(quality.notices(db, scope))), 9)
        quality.mark_notices(db, scope)
        self.assertEqual(list(quality.notices(db, scope)), [])
