import base64
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROLE = pathlib.Path(__file__).resolve().parents[1]
TOOL = ROLE / 'files/slurm_conf_tool.py'

# SchedulerParameters that must be refused, and part of the reason given
BAD_PARAMS = [
    ('  iNcLuDe /etc/slurm/local.conf\n', 'Include'),
    ('SchedulerParameters=bf_window=2880\nInclude=/etc/slurm/other.conf\n', 'Include'),
    ('SchedulerParameters=bf_window=2880\nSchedulerParameters=bf_continue\n', 'more than once'),
    ('SchedulerParameters=bf_window=2880 SchedulerParameters=bf_window=60\n', 'more than once'),
    ('SchedulerParameters=bf_window=2880,bf_window=1440\n', 'more than once'),
    ('SchedulerParameters=bf_window=2880,BF_WINDOW=2880\n', 'more than once'),
    ('SchedulerParameters=bf_window=2880m\n', 'malformed'),
    ('SchedulerParameters=bf_window=-1\n', 'malformed'),
    ('SchedulerParameters=bf_window=\n', 'malformed'),
    ('SchedulerParameters=bf_window\n', 'malformed'),
    ('SchedulerParameters="bf_window = 2880"\n', 'malformed'),
    ('SchedulerParameters=bf_window = 2880\n', 'alone on one line'),
    ('SchedulerParameters=bf_continue, bf_window=2880\n', 'alone on one line'),
    ('SchedulerParameters=bf_continue,\\\nbf_window=2880\n', 'alone on one line'),
    ('SchedulerParameters="bf_window=2880\n', 'alone on one line'),
    ('SchedulerParameters=bf_window=43201\n', 'maximum'),
]


def run_tool(*args, **kwargs):
    return subprocess.run([sys.executable, str(TOOL)] + [str(a) for a in args], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True, **kwargs)


class BackfillTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.conf = pathlib.Path(tmp.name) / 'slurm.conf'
        self.edits = pathlib.Path(tmp.name) / 'edits.json'
        self.edits.write_text(json.dumps({'min_bf_window': 2880}))

    def facts(self):
        result = run_tool('facts', self.conf, '^$')
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_upgrade_and_rerun(self):
        for old, expected in [
            ('', 'SchedulerParameters=bf_window=2880\n'),
            ('#SchedulerParameters=bf_window=1\n',
             '#SchedulerParameters=bf_window=1\nSchedulerParameters=bf_window=2880\n'),
            ('SchedulerParameters=\n', 'SchedulerParameters=bf_window=2880\n'),
            ('SchedulerParameters=bf_continue\n', 'SchedulerParameters=bf_continue,bf_window=2880\n'),
            ('SchedulerParameters=bf_window=1440,bf_continue # local\n',
             'SchedulerParameters=bf_window=2880,bf_continue # local\n'),
            ('SchedulerParameters=bf_window=5760\n', 'SchedulerParameters=bf_window=5760\n'),
            ('SchedulerParameters=bf_window_linear=60\n',
             'SchedulerParameters=bf_window_linear=60,bf_window=2880\n'),
            ('SchedulerParameters="bf_continue, bf_window=1440"\n',
             'SchedulerParameters="bf_continue, bf_window=2880"\n'),
            ('SchedulerParameters="bf_continue"\n', 'SchedulerParameters="bf_continue,bf_window=2880"\n'),
        ]:
            with self.subTest(old=old):
                prefix = 'SchedulerType=sched/backfill\nJobSubmitPlugins=lua\n'
                self.conf.write_text(prefix + old)
                for _ in range(2):
                    result = run_tool('edit', self.conf, self.conf, self.edits)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(self.conf.read_text(), prefix + expected)
                    facts = self.facts()
                    self.assertGreaterEqual(facts['bf_window'], 2880)
                    self.assertEqual(facts['bf_error'], '')

    def test_legacy_batch_default(self):
        old = 'PartitionName=batch Nodes=ALL Default=YES MaxTime=INFINITE State=UP # local\n'
        new = old.replace('MaxTime=', 'DefaultTime=2880 MaxTime=')
        for conf, expected in [(old, new), (new, new), (new.replace('2880', '500'), new.replace('2880', '500')),
                               (old + 'PartitionName=other\n', old + 'PartitionName=other\n')]:
            prefix = '# Include ignored\nSchedulerParameters=bf_window=5760\n'
            self.conf.write_text(prefix + conf)
            self.assertEqual(self.facts()['needs_batch_default'], conf == old)
            for _ in range(2):
                result = run_tool('edit', self.conf, self.conf, self.edits)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.conf.read_text(), prefix + expected)
                self.assertFalse(self.facts()['needs_batch_default'])

    def test_bad_parameters(self):
        for text, reason in BAD_PARAMS:
            with self.subTest(text=text):
                self.conf.write_text(text)
                # facts must still succeed: a rollback needs it with Slurm stopped
                self.assertIn(reason, self.facts()['bf_error'])
                result = run_tool('edit', self.conf, self.conf, self.edits)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertEqual(self.conf.read_text(), text)

    def test_scheduler_types(self):
        for text, expected in [
            ('', ['sched/backfill']),
            ('#SchedulerType=sched/builtin\n', ['sched/backfill']),
            ('schedulertype = sched/builtin # local\n', ['sched/builtin']),
            ('SchedulerType=sched/backfill\nSchedulerType=sched/builtin\n', ['sched/backfill', 'sched/builtin']),
        ]:
            with self.subTest(text=text):
                self.conf.write_text(text)
                self.assertEqual(self.facts()['scheduler_types'], expected)

    def test_verify_checks_the_running_controller(self):
        # The role tests below cannot restart Slurm, so only check the include
        self.assertIn('include_tasks: backfill-live.yml', (ROLE / 'tasks/verify.yml').read_text())


@unittest.skipUnless(shutil.which('ansible-playbook'), 'ansible-playbook is not installed')
class RoleTest(unittest.TestCase):
    """Run the role on this machine with fake Slurm commands.

    Always with --check, so that it can never reach the service restarts.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        (self.tmp / 'bin').mkdir()

    def command(self, name, output):
        path = self.tmp / 'bin' / name
        path.write_text("#!/bin/sh\ncat <<'END_OF_OUTPUT'\n%s\nEND_OF_OUTPUT\n" % output)
        path.chmod(0o755)

    def play(self, tasks, variables, gather=False):
        playbook = self.tmp / 'play.json.yml'
        playbook.write_text(json.dumps([{
            'hosts': 'localhost', 'gather_facts': gather, 'gather_subset': ['!all', 'min'], 'tasks': tasks}]))
        variables = dict(variables, ansible_connection='local', ansible_python_interpreter=sys.executable)
        env = dict(os.environ, PATH='%s%s%s' % (self.tmp / 'bin', os.pathsep, os.environ['PATH']),
                   ANSIBLE_ROLES_PATH=str(ROLE.parent), ANSIBLE_HOME=str(self.tmp / 'ansible'),
                   ANSIBLE_LOCAL_TEMP=str(self.tmp / 'local'), ANSIBLE_REMOTE_TEMP=str(self.tmp / 'remote'),
                   ANSIBLE_NOCOLOR='1', ANSIBLE_FORCE_COLOR='0')
        env.pop('ANSIBLE_CONFIG', None)
        result = subprocess.run(
            ['ansible-playbook', '--check', '-i', 'localhost,', '-e', json.dumps(variables), str(playbook)],
            cwd=str(self.tmp), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        return result.returncode, result.stdout

    def upgrade(self, conf, live, window=2880):
        """The whole role, on a cluster already on slurm_ver."""
        (self.tmp / 'slurm.conf').write_text('NodeName=node0 Procs=2\n' + conf)
        # The role reads /etc/slurm/slurm.conf: give the real tool the fixture instead
        wrapper = self.tmp / 'tool.py'
        wrapper.write_text(
            'import subprocess, sys\n'
            'args = [%r if a == "/etc/slurm/slurm.conf" else a for a in sys.argv[1:]]\n'
            'sys.exit(subprocess.call([sys.executable, %r] + args))\n' % (str(self.tmp / 'slurm.conf'), str(TOOL)))
        self.command('rpm', 'slurm 26.05.5 1 x86_64')
        self.command('scontrol', live)
        squeue = self.tmp / 'bin/squeue'
        squeue.write_text('#!/bin/sh\nexit 0\n')
        squeue.chmod(0o755)
        return self.play([{'ansible.builtin.include_role': {'name': 'upgrade-lims-slurm'}}], {
            'slurm_ver': '26.05.5', 'slurm_node_name': 'node0', 'slurm_bf_window': window,
            'slurm_backup_root': str(self.tmp / 'backups'), 'slurm_tool': [sys.executable, str(wrapper)],
        }, gather=True)

    @staticmethod
    def live(params, scheduler='sched/backfill'):
        return ('Configuration data as of 2026-01-01T00:00:00\n'
                'SchedulerParameters     = %s\nSchedulerType           = %s\n'
                'SelectType              = select/cons_tres' % (params, scheduler))

    def test_running_controller(self):
        good = 'SchedulerType=sched/backfill\nSchedulerParameters=bf_window=%d\n'
        for name, window, live, reason in [
            ('current', 2880, self.live('bf_continue,bf_window=2880'), None),
            ('site window', 5760, self.live('bf_window=5760'), None),
            ('wrong scheduler', 2880, self.live('bf_window=2880', 'sched/builtin'), 'SchedulerType sched/builtin'),
            ('not restarted', 2880, self.live('bf_window=1440'), 'bf_window 1440'),
            ('shorter than the site window', 5760, self.live('bf_window=2880'), 'at least 5760'),
            ('not set', 2880, self.live('(null)'), 'bf_window not set'),
            ('duplicate', 2880, self.live('bf_window=2880,bf_window=60'), 'more than once'),
            ('malformed', 2880, self.live('bf_window=2880x'), 'malformed'),
            ('no settings', 2880, 'Configuration data', 'SchedulerType unknown'),
        ]:
            with self.subTest(name):
                code, out = self.upgrade(good % window, live, window)
                if reason is None:
                    self.assertEqual(code, 0, out)
                    self.assertIn('requested configuration are current', out)
                else:
                    self.assertNotEqual(code, 0, out)
                    self.assertIn('the running slurmctld has', out)
                    self.assertIn(reason, out)
                    self.assertNotIn('requested configuration are current', out)

    def test_refused_slurm_conf(self):
        good = 'SchedulerParameters=bf_window=2880\n'
        for name, conf, window, reason in [
            ('wrong scheduler', 'SchedulerType=sched/builtin\n' + good, 2880, 'slurm.conf sets SchedulerType sched/builtin'),
            ('duplicate', 'SchedulerParameters=bf_window=2880,bf_window=60\n', 2880, 'cannot read the backfill window'),
            ('malformed', 'SchedulerParameters=bf_window=2d\n', 2880, 'cannot read the backfill window'),
            ('mistyped inventory', good, '4d', 'must be whole minutes'),
            ('inventory over the maximum', good, 43201, 'must be whole minutes'),
        ]:
            with self.subTest(name):
                code, out = self.upgrade(conf, self.live('bf_window=2880'), window)
                self.assertNotEqual(code, 0, out)
                self.assertIn(reason, out)

    def test_install_protects_existing_policy(self):
        for conf, safe in [('JobSubmitPlugins=lua', False), ('Include site.conf', False),
                           ('SchedulerParameters=bf_window=5760,bf_continue', False),
                           ('SchedulerType=sched/builtin', False),
                           ('PartitionName=research DefaultTime=60', False),
                           ('SchedulerParameters=bf_window=2880\nPartitionName=batch Nodes=ALL Default=YES DefaultTime=2880 MaxTime=INFINITE State=UP', True)]:
            code, out = self.play([{'ansible.builtin.include_role': {
                'name': 'config-lims-slurm', 'tasks_from': 'preserve-policy.yml'}}],
                {'slurm_existing_settings': {'content': base64.b64encode(conf.encode()).decode()}})
            self.assertEqual(code == 0, safe, out)
            if not safe:
                self.assertIn('Existing Slurm scheduling policy would be replaced', out)

    def test_fresh_install_window(self):
        for window, good in [(2880, True), ('5760', True), ('4d', False), (43201, False)]:
            with self.subTest(window=window):
                code, out = self.play([{'ansible.builtin.include_role': {
                    'name': 'config-lims-slurm', 'tasks_from': 'bf-window-check.yml'}}], {'slurm_bf_window': window})
                if good:
                    self.assertEqual(code, 0, out)
                else:
                    self.assertNotEqual(code, 0, out)
                    self.assertIn('must be whole minutes', out)


if __name__ == '__main__':
    unittest.main()
