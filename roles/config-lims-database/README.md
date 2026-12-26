# Ansible LIMS role: configure database

A role to configure the databases for a US3 LIMS server using mariadb

## Requirements 

- geerlingguy.repo-epel

## Role Variables 

#### General defaults: 
```yaml 
server_name: "{{ ansible_fqdn }}"
```

#### database and user defaults: 
```yaml
us3_db_host: "localhost"
us3_db_name: "newus3"
us3_db_user: "new_us3user"

gbl_db_host: "localhost"
gbl_db_name: "gfac"
gbl_db_user: "gfac"
```
Variables for the default us3 users and gfac

#### Server character set:
```yaml
# lims_db_charset_standard: true   # unset by default
mariadb_charset_cnf: "/etc/my.cnf.d/server-charset.cnf"
```
Sets the server's default character set to utf8mb4 with utf8mb4_unicode_ci, which clients that do not choose one (the LIMS pages) connect with. Unset, it is written only on a first install of a release whose us3_sql scripts create databases at the standard, and MariaDB is restarted to use it. Set it to true for a site once its databases are converted, and to false to remove it; restart MariaDB afterwards either way. Do not turn it on for a site whose databases are not yet converted: UTF-8 text they hold in latin1 columns would show garbled.

#### Database server only:
```yaml
lims_database_bind_address: "0.0.0.0"
lims_database_tls_install: true
lims_database_restart_on_change: false
```
`tasks_from: engine` installs, configures and starts MariaDB and secures its root account. It needs `root_db_pass`, `innodb_buffer_pool_size` and `powertools`, but no us3_sql checkout; `tasks_from: provision` adds the schemas, accounts and grants later. The full role runs both. Set `lims_database_tls_install` to false when the site installs its own certificates, and `lims_database_restart_on_change` to true to apply changed settings at once instead of at the next restart.

#### Required Variables: 
```yaml
us3_db_pass: 
gbl_db_pass: 
us3php_db_pass: 
```
These are required password variables for the variable database users that are used. 

## Example Playbook 
```yaml
- hosts: servers  
  vars: 
    - db_configured: "no" # USE ONLY FOR DEPLOYMENT. 
  roles:
    - config-lims-database
