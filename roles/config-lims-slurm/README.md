# Ansible LIMS role: configure Slurm  

A role to configure the Munge & Slurm on the server. 

## Job limits and remote polling

Local LIMS submissions default to 48 hours. The role sets Slurm's backfill
window to at least 2880 minutes. For longer runs raise both the cluster's
`maxtime` in LIMS and `slurm_bf_window` in inventory (whole minutes, at most
Slurm's maximum of 43200). On separately
managed clusters check `scontrol show config` for `SchedulerType=sched/backfill`
and a `SchedulerParameters` value of `bf_window` covering the longest request.
Check a new job with `scontrol show job JOB_ID`. Existing jobs keep their limits.
Keep any temporary job submission policy until every submitter sends finite
limits. The batch partition defaults to 2880 minutes for jobs that omit
a time limit. Explicit unlimited requests still bypass this default.
Use the upgrade play for existing hosts. This install role replaces slurm.conf
and refuses includes, submit plugins, custom partitions or unexpected scheduler
parameters that could be lost.

For remote clusters each monitored job can open an SSH connection per poll.
If sshd logs show MaxStartups drops, have the cluster administrator size
`MaxStartups` for peak simultaneous unauthenticated connections. One busy
site used `MaxStartups 50:30:200` with key-only logins. Validate with
`sshd -t` and check `sshd -T | grep -i maxstartups` before reloading sshd.
Monitor drops during a busy queue. Current monitors retry unreachable jobs
on later polls. Sites on release-2026-Q2 can lose track of queued jobs after
resets and should upgrade the monitor with LIMS.

## Requirements 
- geerlingguy.repo-epel 
## Role Variables
 
#### Default slurm bariables 
```yaml 
cluster_name: localhost 
control_machine: localhost 
cores: 2
```

#### Required variables

```yaml
slurm_ver: 20.02.2 
```
The version of slurm we're installing is required. 

#### Job memory limits (optional)

```yaml
slurm_mem_enforce: true
slurm_real_memory_mb: <MB>
slurm_def_mem_per_cpu_mb: <MB>
```

Off by default, and then `slurm.conf` is as before: Slurm puts no memory limit
on a job, and refuses any job that requests memory (`--mem`, `--mem-per-cpu`),
because the node has no `RealMemory`.

With `slurm_mem_enforce: true` each job runs in a cgroup that holds it to the
memory Slurm gave it, swap included; a job that goes over is killed alone and
ends as `OUT_OF_MEMORY`.  Slurm places jobs by memory as well as cores.

- `slurm_real_memory_mb`: the memory Slurm may give to all its jobs together.
  Leave out what the database, the web server, the LIMS services and
  interactive users need.  At most the host's memory.
- `slurm_def_mem_per_cpu_mb`: the memory per CPU of a job that requests none
  (a LIMS job requests memory only where its cluster entry sets `mempercore`).
  A job of N CPUs then gets N times this.  Too small a value kills jobs that
  run today; jobs whose memory adds up past `slurm_real_memory_mb` wait.

The role writes `/etc/slurm/cgroup.conf` and sets `ProctrackType=proctrack/cgroup`,
`TaskPlugin=task/cgroup`, `SelectTypeParameters=CR_Core_Memory`, `DefMemPerCPU`
and the node's `RealMemory`, then restarts slurmctld and slurmd: run it with no
jobs in the queue.  It stops before changing anything unless both values are
set and the host has either cgroup v1 with the memory and freezer controllers
(EL 8, where this was tested) or Slurm's cgroup v2 plugin (`cgroup_v2.so`).
On a cgroup v2 host (EL 10) Slurm 22.05 or later must be built with cgroup v2
support (`rpmbuild --with cgroupv2`, which needs `dbus-devel`); this role's
build does not do that yet, and cgroup v2 is untested.  Setting
`slurm_mem_enforce` back to false restores the old `slurm.conf` and leaves
`cgroup.conf` in place, unused.

## Example Playbook 
```yaml
- hosts: servers  
  vars: 
    - slurm_ver: 20.02.2
  roles:
    - config-lims-slurm
