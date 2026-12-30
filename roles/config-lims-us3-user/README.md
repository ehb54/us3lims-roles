# Ansible LIMS role: configure us3 user

A role to configure the us3 user and it's home directory including cloning the [gridctl repository](https://github.com/ehb54/us3lims_gridctl). 

## Requirements 

None

## Role Variables 

```
branch: master
```
By default we'll pull from the master branch for gridctl repository. 

```
lims_us3_install_sources: true
```
Set it to false when `us3/lims/database/sql`, `us3/lims/database/utils` and `us3/lims/bin` are already in place; the role then downloads none of them.

## Example Playbook 
```yaml
- hosts: servers  
  roles:
    - config-lims-us3-user
