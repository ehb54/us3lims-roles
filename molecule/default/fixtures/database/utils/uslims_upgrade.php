<?php
if (!in_array('--apply', $argv, true)) {
    exit(2);
}
file_put_contents('/tmp/fixture-password-hash', hash('sha256', (string) getenv('DBPW')));
copy('/etc/crontab', '/tmp/cron-during-apply');
echo "[FAIL ] fixture failure\nSUMMARY failures=1 instance_failures=0\n";
exit(1);
