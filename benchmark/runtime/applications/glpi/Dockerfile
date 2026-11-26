ARG PHP_BASE=docker.io/library/php@sha256:b8e2428830bdad239d1ad01c746902589a51a13f8d0556775faa49ed227072be
FROM ${PHP_BASE}
ENV TZ=Asia/Hong_Kong
COPY debs/ /tmp/debs/
RUN cd /tmp/debs && sha256sum -c SHA256SUMS && DEBIAN_FRONTEND=noninteractive dpkg -i ./*.deb && rm -r /tmp/debs \
    && docker-php-ext-configure gd --with-freetype --with-jpeg \
    && docker-php-ext-install -j4 gd intl mysqli zip mbstring exif opcache && a2enmod rewrite
COPY glpi.tgz /tmp/glpi.tgz
RUN echo '3e5bede7854414b14acd302f7102ab74968f0c74a89928d8329098b17fafd8e9  /tmp/glpi.tgz' | sha256sum -c - \
    && tar -xzf /tmp/glpi.tgz -C /var/www && rm /tmp/glpi.tgz /var/www/glpi/install/install.php \
    && chown -R www-data:www-data /var/www/glpi/config /var/www/glpi/files /var/www/glpi/marketplace
COPY apache.conf /etc/apache2/sites-available/000-default.conf
COPY php.ini /usr/local/etc/php/conf.d/osworld-jev.ini
COPY common.php install.php bootstrap.php verify.php /opt/custom-glpi/
WORKDIR /var/www/glpi
