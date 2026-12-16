import json, os, sys, tempfile, unittest
from datetime import datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
_tmp = tempfile.mkdtemp()
cfgf = os.path.join(_tmp, "config.json")
json.dump({"timezone": "Asia/Kolkata", "data_dir": os.path.join(_tmp, "data"), "log_file": os.path.join(_tmp, "t.log"),
           "default_channels": ["a"], "channels": {"a": {"type": "command", "command": "true {title}", "max_per_day": 2}}}, open(cfgf, "w"))
os.environ["REMIND_CONFIG"] = cfgf
import remind as R

class T(unittest.TestCase):
    def test_delta(self):
        self.assertEqual(R.parse_delta("2h"), timedelta(hours=2))
        self.assertEqual(R.parse_delta("1w"), timedelta(weeks=1))
        self.assertEqual(R.parse_delta("30 min"), timedelta(minutes=30))
        with self.assertRaises(ValueError): R.parse_delta("soon")
    def test_when(self):
        d = R.parse_when("2027-01-12 10:00")
        self.assertEqual((d.year, d.hour, d.utcoffset()), (2027, 10, timedelta(hours=5, minutes=30)))
        self.assertEqual(R.parse_when("12 Jan 2027 10:00 am"), d)
        self.assertEqual(R.parse_when("12 Jan 2027 10 pm").hour, 22)
        self.assertAlmostEqual((R.parse_when("in 3h") - R.now()).total_seconds(), 3 * 3600, delta=5)
        with self.assertRaises(ValueError): R.parse_when("next tuesday")
    def test_nag_logic(self):
        past = (R.now() - timedelta(hours=1)).isoformat(); fut = (R.now() + timedelta(hours=1)).isoformat()
        r = {"state": "pending", "when": fut}
        self.assertIsNone(R.due_now(r))
        r["when"] = past; self.assertEqual(R.due_now(r), "fire")
        r["last_fired"] = R.now().isoformat(); self.assertEqual(R.due_now(r), "finish")        # one-shot
        r["nag_secs"] = 7200; self.assertIsNone(R.due_now(r))                                  # nag not yet due
        r["last_fired"] = (R.now() - timedelta(hours=3)).isoformat(); self.assertEqual(R.due_now(r), "fire")
        r["state"] = "done"; self.assertIsNone(R.due_now(r))
    def test_command_quoting(self):
        r = {"id": "r1", "title": "it's $(rm -rf /)", "body": "", "link": ""}
        out = R.render_command("echo {title} {id}", r)
        self.assertEqual(R.run(out, 10, shell=True)[1], "it's $(rm -rf /) r1")
    def test_store_and_ids(self):
        with R.Store() as s: s.items = [{"id": "r1"}]; s.save()
        with R.Store() as s: self.assertEqual(s.get("r1")["id"], "r1")
    def test_fire_caps_per_day(self):
        r = {"id": "r9", "title": "x", "body": "", "link": "", "channels": ["a"]}
        self.assertEqual(R.fire(r), ["a"]); self.assertEqual(R.fire(r), ["a"]); self.assertEqual(R.fire(r), ["a(capped)"])
    def test_unknown_channel(self):
        self.assertEqual(R.fire({"id": "r8", "title": "x", "channels": ["nope"]}), ["nope-NOT-CONFIGURED"])

if __name__ == "__main__": unittest.main()
