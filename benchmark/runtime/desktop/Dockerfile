ARG BASE=ghcr.io/xd111ds/osworld-jev-desktop@sha256:d3e479a66287c010d5156738504e91eb845ea3ee113fbb8da8a71b611eedad29
FROM ${BASE} AS unpack
USER 0
WORKDIR /tmp/inputs
COPY chromium.zip playwright.whl ./
RUN echo '4cd65eb42af4eb7942b0af2a328af13b3808db672ad62b2d4af84e27aa17ba3b  chromium.zip' | sha256sum -c - \
    && echo '404be089b49d94bc4c1fe0dfb07664bda5ffe87789034a03bffb884489bdfb5c  playwright.whl' | sha256sum -c - \
    && python3 -m zipfile -e chromium.zip /tmp/browser && python3 -m zipfile -e playwright.whl /tmp/pw \
    && chmod 755 /tmp/browser/chrome-linux/chrome /tmp/browser/chrome-linux/chrome_crashpad_handler /tmp/pw/playwright/driver/node
FROM ${BASE}
USER 0
COPY --from=unpack /tmp/browser/chrome-linux /opt/chromium
COPY --from=unpack /tmp/pw/playwright/driver /opt/jev-playwright
COPY LICENSE.chromium /usr/share/doc/chromium/LICENSE
COPY --from=unpack /tmp/pw/playwright-1.56.0.dist-info /usr/share/doc/jev-playwright
RUN ln -s /opt/chromium/chrome /usr/local/bin/chromium && install -d -m 0700 -o 1000 -g 1000 /run/jev-apps \
    && chromium --version && /opt/jev-playwright/node --version
USER 1000:1000
