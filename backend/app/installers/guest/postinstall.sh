#!/bin/sh
# Runs chrooted in the freshly installed system. Every value comes from files; nothing is interpolated here.
set -eu
SRC=/root/vmc-setup
. "$SRC/expected"

install -d -m 755 /etc/vmc
install -m 600 "$SRC/expected" /etc/vmc/expected
install -m 755 "$SRC/vmc-verify.sh" /usr/local/sbin/vmc-verify
install -m 644 "$SRC/vmc-verify.service" /etc/systemd/system/vmc-verify.service
systemctl enable vmc-verify.service open-vm-tools.service
usermod -aG sudo "$ADMIN_USER"

if [ -n "$DOMAIN" ]; then
    name=$(cat /etc/hostname)
    sed -i '/^127\.0\.1\.1/d' /etc/hosts
    printf '127.0.1.1\t%s.%s %s\n' "$name" "$DOMAIN" "$name" >> /etc/hosts
fi

for service in $SERVICES; do
    case "$service" in
        ssh)
            install -d -m 755 /etc/ssh/sshd_config.d
            install -m 644 "$SRC/sshd.conf" /etc/ssh/sshd_config.d/10-vmc.conf
            home=$(getent passwd "$ADMIN_USER" | cut -d: -f6)
            install -d -m 700 -o "$ADMIN_USER" -g "$ADMIN_USER" "$home/.ssh"
            install -m 600 -o "$ADMIN_USER" -g "$ADMIN_USER" "$SRC/authorized_keys" "$home/.ssh/authorized_keys"
            systemctl enable ssh.service || systemctl enable ssh.socket ;;
        nginx) systemctl enable nginx.service ;;
        apache) systemctl enable apache2.service ;;
        postgresql) systemctl enable postgresql.service ;;
    esac
done
rm -rf "$SRC"
