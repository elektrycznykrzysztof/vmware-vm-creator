# Unattended-install test of the generated media in QEMU (no vCenter). Build the app image first.
FROM vmcreator-backend:local
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends qemu-system-x86 qemu-utils ovmf seabios ipxe-qemu openssh-client \
    && rm -rf /var/lib/apt/lists/*
COPY debian_qemu.py /srv/e2e_debian_qemu.py
COPY screenshot.py /srv/screenshot.py
ENTRYPOINT ["python", "/srv/e2e_debian_qemu.py"]
