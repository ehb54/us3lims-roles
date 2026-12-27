# Ansible LIMS role: configure php


A role to configure the php service for a LIMS server. 
This also installs the imagick_module (PECL imagick `lims_php_imagick_version`), rebuilding it when the installed one does not load, e.g. after a php upgrade. Its dependency `config-lims-php-stream` picks the php module stream on EL8.

## Requirements 

None

## Role Variables 

```yaml
lims_php_imagick_sha256: ""
lims_php_extra_packages: []
lims_php_pool_user: us3
lims_php_pool_error_log: /var/log/php-fpm/www-error.log
```
With `lims_php_imagick_sha256` the role downloads that version's archive, checks it and builds it, and rebuilds when another version is installed. The folder of another `lims_php_pool_error_log` must already exist.

## Example Playbook 
```yaml
- hosts: servers  
  roles:
    - config-lims-php
