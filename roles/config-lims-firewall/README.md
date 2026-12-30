# Ansible LIMS role: configure the firewall

A role to configure the firewall for a LIMS server. 
The following services are enabled: 
- https
- http 
- ssh 
- mysql 

It also opens UDP `udpport` (12233), where us3-listen receives job status messages (not under `NO_LIMS`).

## Requirements 
None
## Role Variables 
`udpport` (config-lims-lims, default 12233)

`lims_firewall_zones` (default empty) replaces the rules above. Each listed interface moves to its zone, and the zone allows exactly the listed services and ports; others are removed from it. Interfaces and zones that are not listed are left alone. The role stops before changing anything if Ansible itself connects through a listed interface whose zone would not allow SSH. List `12233/udp` where jobs on other hosts report their status.
```yaml
lims_firewall_zones:
  - { zone: public, interface: eth0, services: [ssh, http, https], ports: [] }
  - { zone: instrument, interface: eth1, services: [], ports: [] }
```
## Example Playbook 
```yaml
- hosts: servers  
  roles:
    - config-lims-firewall
