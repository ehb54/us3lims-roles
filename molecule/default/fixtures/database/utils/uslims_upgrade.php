<?php
if (!is_file('/tmp/fixture-grants') || !in_array('--apply', $argv, true)) {
    exit(2);
}
copy('/etc/crontab', '/tmp/cron-during-apply');
echo "[FAIL ] fixture failure\nSUMMARY failures=1 instance_failures=0\n";
exit(1);
