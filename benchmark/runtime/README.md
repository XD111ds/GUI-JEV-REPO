# OSWorld-JEV runtime

Run from the repository root on a Linux x86_64 host with a local Docker Engine:

```bash
python -m pip install -r benchmark/runtime/requirements.txt
python -B benchmark/runtime/prepare.py
python -B infer-eval/validate_env.py
```

See the [main README](../../README.md) for GHCR authentication, model serving and model evaluation. Start with one worker. Each business episode creates its own application databases, desktop and browser logins; run concurrently only if the host has enough capacity. For model evaluation, start the policy server separately.

[images.json](images.json) pins the default desktop and GLPI manifests and the upstream Planka, Odoo, PostgreSQL and MariaDB manifests and Linux/amd64 image identities. The desktop uses Ubuntu 22.04, GNOME, a private X11 display and Chromium 153.0.8010.0. Browser tasks use a real Chromium profile and native preferences, history and cookies. The controller's FFmpeg is included in the pinned Linux wheel for imageio-ffmpeg; `FFMPEG` can point to a compatible 7.0.2 executable.

Desktop screenshots and actions go through local Docker exec. A business desktop still uses `--network=none`; three loopback listeners forward only to its three applications over a private socket volume. The applications and databases share a per-episode internal Docker network, with no published ports. Browser login uses loopback inside the desktop. No Docker socket is mounted in a guest. The user running the controller and Docker administrators are trusted. Synthetic credentials exist only for the current episode, not in the images.

To build the desktop and GLPI derivatives locally instead of pulling them, first authenticate to GHCR if the base desktop is private:

```bash
python -B benchmark/runtime/prepare.py --build
export OSWORLD_JEV_IMAGE=osworld-jev-desktop:built
export OSWORLD_JEV_GLPI_IMAGE=osworld-jev-glpi:built
```

The build downloads pinned inputs and verifies their SHA-256 hashes. It needs access to GHCR, Docker Hub, Chromium snapshots, PyPI, GitHub Releases and Debian Snapshot. The two Docker builds themselves run offline. Do not build from a running desktop or a signed-in browser profile.

The underlying [GNOME/Xvfb base recipe](base/) is also provided for inspection and development. To build that base alone, run `docker build -t osworld-jev-base:dev benchmark/runtime/base`. Its Ubuntu packages are resolved at build time; use the pinned release image for evaluation.

## Sources and notices

The desktop base is pinned in the [Dockerfile](desktop/Dockerfile); its Ubuntu package and source versions are recorded in `/usr/share/osworld-jev/packages.lock` and `/usr/share/osworld-jev/sources.tsv`. The browser is the unbranded [Chromium snapshot](https://storage.googleapis.com/chromium-browser-snapshots/Linux_x64/1681086/REVISIONS) at [source revision eb2b81c](https://github.com/chromium/chromium/tree/eb2b81c0bf0027ba603acacf91d7024ad4349734). Its [license](desktop/LICENSE.chromium) is also included in the image; see `chrome://credits` for third-party notices. The Playwright driver comes from the [1.56.0 wheel](https://pypi.org/project/playwright/1.56.0/); its license and third-party notices are included in the driver distribution.

The GLPI image builds [GLPI 10.0.28](https://github.com/glpi-project/glpi/releases/tag/10.0.28) on the official PHP image. The upstream GLPI source and license are in `/var/www/glpi`; pinned Debian package sources are available from [Debian Snapshot](https://snapshot.debian.org/). [Planka](https://github.com/plankanban/planka), [Odoo](https://github.com/odoo/odoo), [PostgreSQL](https://www.postgresql.org/) and [MariaDB](https://mariadb.org/) are pulled directly from their respective upstream images and retain their own licenses.
