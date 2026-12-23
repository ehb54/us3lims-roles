<?php
// Require the exact repair call, once the queue is idle and before apply.
if (array_slice($argv, 1) !== ['--time-zone-grants', '--time-zone-grants-fix']
    || !is_file('/tmp/fixture-idle') || is_file('/tmp/cron-during-apply')) {
    exit(2);
}
if (file_put_contents('/tmp/fixture-grants', 'ready') === false) {
    exit(3);
}
