import datetime as dt, json, sqlite3, struct, tempfile, unittest
from pathlib import Path
from contextlib import closing
from shadow import clean_daily,clean_quotes,financial_rows,now,compare_archival,compare_quotes,compare_local,HERE,atomic,volume_plausible
class Quality(unittest.TestCase):
    def setUp(self):
        self.t="2027-01-02T10:00:00+08:00"
        self.row={"stock_code":"000001","trade_date":"2026-12-31","open":10,"high":11,"low":9,"close":10,"volume":0,"amount":0}
    def clean(self,rows):return clean_daily(rows,"SZ000001","2026-12-30","2026-12-31",self.t)
    def test_daily(self):
        r,_=self.clean([self.row]);self.assertEqual(len(r),1);self.assertFalse(r[0]["usable_for_historical_model"])
    def test_duplicate(self):self.assertEqual(self.clean([self.row,self.row])[0],[])
    def test_bad_ohlc(self):self.assertEqual(self.clean([{**self.row,"high":8}])[0],[])
    def test_future(self):self.assertEqual(self.clean([{**self.row,"trade_date":"2027-01-04"}])[0],[])
    def test_wrong_identity(self):self.assertEqual(self.clean([{**self.row,"stock_code":"000002"}])[0],[])
    def test_zero_price(self):self.assertEqual(self.clean([{**self.row,"close":0}])[0],[])
    def test_quote_missing_timestamp(self):
        r,_=clean_quotes([{"stock_code":"000001","price":10,"volume":0,"amount":0,"change":0,"change_pct":0}],["SZ000001"],self.t,"sina")
        self.assertFalse(r[0]["execution_eligible"]);self.assertIsNone(r[0]["fresh"])
    def test_empty_not_all_zero(self):
        r,e=clean_quotes([],["SZ000001"],self.t,"sina");self.assertEqual(r,[]);self.assertEqual(e["missing"],["SZ000001"])
    def test_finance_notice(self):
        r,e=financial_rows([{"stock_code":"000001","notice_date":"2026-10-24","report_date":"2026-09-30"}],"SZ000001",self.t)
        self.assertEqual(r[0]["not_before_date"],"2026-10-25");self.assertFalse(r[0]["usable_for_historical_model"])
    def test_finance_future_notice(self):
        r,e=financial_rows([{"stock_code":"000001","notice_date":"2027-01-04","report_date":"2026-09-30"}],"SZ000001",self.t);self.assertEqual(r,[]);self.assertEqual(e,1)
    def test_quotes_agreement_without_source_time(self):
        result=compare_quotes([{"symbol":"SZ000001","provider":"sina","price":10,"volume":1,"amount":10},{"symbol":"SZ000001","provider":"tencent","price":10,"volume":1,"amount":10}])
        self.assertEqual(result["compared"],1);self.assertFalse(result["rows"][0]["simultaneous_source_time_verified"])
    def test_readonly_references(self):
        with tempfile.TemporaryDirectory(dir=HERE) as d:
            root=Path(d); db=root/"market"/"daily_increment.sqlite";db.parent.mkdir()
            with closing(sqlite3.connect(db)) as c, c:
                c.execute("CREATE TABLE daily (tradedate TEXT, symbol TEXT,open REAL,high REAL,low REAL,close REAL,volume REAL,amount REAL)")
                c.execute("INSERT INTO daily VALUES (?,?,?,?,?,?,?,?)",("2026-12-31","SZ000001",10,11,9,10,0,0))
            a,_=self.clean([self.row]);before=db.read_bytes()
            info=compare_local(a,db);self.assertEqual(len(info["comparisons"]),1);self.assertTrue(info["comparisons"][0]["price_match"])
            self.assertEqual(db.read_bytes(),before)
            base=root/"market"/"historical_qlib";(base/"calendars").mkdir(parents=True)
            (base/"calendars/day.txt").write_text("2026-12-30\n2026-12-31\n")
            p=base/"features"/"sz000001";p.mkdir(parents=True)
            for k in ("open","close","high","low","factor"):
                (p/(k+".day.bin")).write_bytes(struct.pack("<fff",0,1,0.5 if k=="factor" else self.row[k]*0.5))
            b=root/"history_2008"/"execution_v2"/"verified_source.sqlite";b.parent.mkdir(parents=True)
            with closing(sqlite3.connect(b)) as c, c:
                c.execute("CREATE TABLE cache(symbol TEXT,year INTEGER,bars TEXT)")
                c.execute("INSERT INTO cache VALUES (?,?,?)",("SZ000001",2026,json.dumps([{**self.row,"date":"2026-12-31","tradestatus":"1","isST":"0"}])))
            info=compare_archival(a,root);self.assertEqual(info["qlib"]["compared"],1);self.assertEqual(info["qlib"]["disagreed"],0)
            self.assertEqual(info["baostock_cache"]["compared"],1);self.assertEqual(info["baostock_cache"]["disagreed"],0)
    def test_100x_volume_quarantine(self):
        self.assertFalse(volume_plausible({"price":50,"volume":100000000,"amount":50000000}))
        self.assertTrue(volume_plausible({"price":50,"volume":1000000,"amount":50000000}))
    def test_write_boundary(self):
        with self.assertRaises(ValueError):atomic(HERE.parent/"do_not_write.json",{})
if __name__=="__main__":unittest.main()
