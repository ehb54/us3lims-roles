#!/bin/bash
#
# docker_cpucap.sh: docker wrapper for running the census container test on a
# shared host (for example a LIMS host with Slurm jobs running). Every
# container started with "run" is limited to one CPU; other subcommands pass
# through unchanged.
#
#   DOCKER=<path>/docker_cpucap.sh bash run_container_test.sh <us3.sql> <outdir>

if [ "$1" = run ]; then
    shift
    exec docker run --cpus 1 "$@"
fi
exec docker "$@"
