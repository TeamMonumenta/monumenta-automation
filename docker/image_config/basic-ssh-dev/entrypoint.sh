#!/bin/sh
# Runs as root without CAP_DAC_OVERRIDE or CAP_FOWNER: take ownership back
# before each chmod, and hand home to the user last.
set -eu
H="$USERHOME"

chown -R root:root /run
chmod 0755 /run
rm -rf /run/sshd /run/sshd.pid
mkdir -m 0755 /run/sshd
chmod 1777 /tmp

mkdir -p "$H/.ssh"
chown root:root "$H" "$H/.ssh"
chmod 0755 "$H"
chmod 0700 "$H/.ssh"
for f in .bashrc .profile .bash_logout .localrc; do
	if [ ! -e "$H/$f" ]; then
		cp /etc/skel/$f "$H/$f"
		chown "$USERNAME:$USERNAME" "$H/$f"
	fi
done
chown "$USERNAME:$USERNAME" "$H/.ssh" "$H"

exec /usr/sbin/sshd -D -e
