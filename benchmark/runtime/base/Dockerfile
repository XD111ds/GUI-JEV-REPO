FROM ubuntu:22.04@sha256:f64b2ffc2f10ab8f8505aa56b2664bd846cbb9df87c7e2532e30f7667021c0e6 AS build
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
COPY packages.txt /usr/share/osworld-jev/packages.txt
ARG UBUNTU_MIRROR=http://archive.ubuntu.com/ubuntu
RUN sed -E "s@http://(archive|security)\.ubuntu\.com/ubuntu/?@${UBUNTU_MIRROR%/}/@g" /etc/apt/sources.list > /tmp/osworld-jev.list \
    && apt_source=(-o Dir::Etc::sourcelist=/tmp/osworld-jev.list -o Dir::Etc::sourceparts=-) \
    && apt-get "${apt_source[@]}" update -qq && DEBIAN_FRONTEND=noninteractive xargs -a /usr/share/osworld-jev/packages.txt apt-get "${apt_source[@]}" install -y --no-install-recommends \
    && rm /tmp/osworld-jev.list \
    && apt-get clean && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 --user-group --shell /bin/bash user \
    && passwd -l root && passwd -l user \
    && install -d -m 0700 -o user -g user /run/user/1000 \
    && install -d -m 0755 -o user -g user /opt/shop /opt/shop/share /home/user/Desktop /home/user/Documents /home/user/Downloads /home/user/Videos \
    && install -d -m 1777 /tmp/.X11-unix \
    && dpkg-query -W > /usr/share/osworld-jev/packages.lock \
    && truncate -s 0 /etc/machine-id
COPY requirements.txt /usr/share/osworld-jev/requirements.txt
RUN python3 -m pip install --index-url https://pypi.org/simple --no-cache-dir --disable-pip-version-check --no-deps --no-build-isolation \
    --require-hashes -r /usr/share/osworld-jev/requirements.txt
COPY session.py /usr/local/lib/osworld-jev/session.py
COPY prepare.py /tmp/osworld-jev-prepare.py
RUN python3 -B /tmp/osworld-jev-prepare.py && rm /tmp/osworld-jev-prepare.py
FROM scratch
COPY --from=build / /
ENV PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/home/user USER=user LOGNAME=user LANG=C.UTF-8 DISPLAY=:1 \
    XAUTHORITY=/home/user/.Xauthority XDG_RUNTIME_DIR=/run/user/1000 \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus DBUS_SYSTEM_BUS_ADDRESS=unix:path=/run/user/1000/system-bus \
    XDG_SESSION_ID=1 XDG_SESSION_TYPE=x11 XDG_CURRENT_DESKTOP=ubuntu:GNOME GNOME_SHELL_SESSION_MODE=ubuntu \
    LIBGL_ALWAYS_SOFTWARE=1 SAL_USE_VCLPLUGIN=gtk3
USER 1000:1000
WORKDIR /home/user
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/bin/python3", "-B", "/usr/local/lib/osworld-jev/session.py"]
HEALTHCHECK --interval=5s --timeout=3s --start-period=45s CMD test -s /run/user/1000/desktop-ready && xdpyinfo >/dev/null && wmctrl -m | grep -q 'Name: GNOME Shell'
