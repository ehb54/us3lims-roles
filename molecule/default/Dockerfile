ARG EL=8
FROM oraclelinux:${EL}
ARG EL
RUN if [ "$EL" = 8 ]; then dnf -y module enable php:7.4; fi && \
    dnf -y install mariadb-server mariadb python3-PyMySQL php-cli php-mysqlnd shadow-utils && \
    dnf clean all && useradd us3
COPY --chown=root:root set_cluster_authorizations.php /home/us3/lims/bin/
COPY start-database.sh /usr/local/bin/
CMD ["/bin/bash", "/usr/local/bin/start-database.sh"]
