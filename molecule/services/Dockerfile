FROM oraclelinux:10
RUN dnf -y install oracle-epel-release-el10 && \
    dnf -y install systemd cronie sudo util-linux procps-ng iproute python3 python3-dnf bzip2 gcc \
      environment-modules openmpi openmpi-devel mariadb-server && \
    dnf clean all && useradd -m us3 && \
    systemctl mask systemd-logind getty.target console-getty.service
COPY us_mpi_analysis.c /usr/local/src/
COPY www/ /srv/www/htdocs/
# A stand-in for the analysis program: enough for runtime detection and a real MPI job.
RUN mkdir -p /opt/fixture/bin /usr/share/modulefiles/ultrascan && \
    /usr/lib64/openmpi/bin/mpicc -o /opt/fixture/bin/us_mpi_analysis /usr/local/src/us_mpi_analysis.c && \
    printf '#%%Module\nprepend-path PATH /opt/fixture/bin\n' > /usr/share/modulefiles/ultrascan/mpi
CMD ["/usr/sbin/init"]
