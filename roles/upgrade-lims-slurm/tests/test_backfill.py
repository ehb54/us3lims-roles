import json
import pathlib
import subprocess
import sys
import tempfile
import unittest


class BackfillTest(unittest.TestCase):
    def test_upgrade_and_rerun(self):
        tool = pathlib.Path(__file__).resolve().parents[1] / 'files/slurm_conf_tool.py'
        for old, expected in [
            ('', 'SchedulerParameters=bf_window=2880\n'),
            ('SchedulerParameters=bf_continue\n', 'SchedulerParameters=bf_continue,bf_window=2880\n'),
            ('SchedulerParameters=bf_window=1440,bf_continue # local\n',
             'SchedulerParameters=bf_window=2880,bf_continue # local\n'),
            ('SchedulerParameters=bf_window=5760\n', 'SchedulerParameters=bf_window=5760\n'),
        ]:
            with self.subTest(old=old), tempfile.TemporaryDirectory() as tmp:
                conf = pathlib.Path(tmp) / 'slurm.conf'
                edits = pathlib.Path(tmp) / 'edits.json'
                prefix = 'SchedulerType=sched/backfill\nJobSubmitPlugins=lua\n'
                conf.write_text(prefix + old)
                edits.write_text(json.dumps({'min_bf_window': 2880}))
                cmd = [sys.executable, str(tool)]
                for _ in range(2):
                    subprocess.check_output(cmd + ['edit', str(conf), str(conf), str(edits)])
                    self.assertEqual(conf.read_text(), prefix + expected)
                    facts = json.loads(subprocess.check_output(cmd + ['facts', str(conf), '^$']))
                    self.assertGreaterEqual(facts['bf_window'], 2880)
