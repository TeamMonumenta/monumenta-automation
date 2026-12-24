# Internal developer SSH box (build/basic-ssh): shell, dev tools and TCP forwarding
# into dev shards. Compare with basic-ssh.Dockerfile, the SFTP-only image.
FROM debian:stable

RUN apt-get update && \
	apt-get install -y git tree ncdu curl wget vim openssh-server rsync && \
	rm -rf /var/lib/apt/lists/*

# Check for mandatory build arguments
ARG USERNAME
ARG UID
ARG GID
RUN : "${USERNAME:?'USERNAME' argument needs to be set and non-empty.}"
RUN : "${UID:?'UID' argument needs to be set and non-empty.}"
RUN : "${GID:?'GID' argument needs to be set and non-empty.}"

ENV USERNAME=$USERNAME
ENV USERHOME=/home/$USERNAME

RUN groupadd --non-unique -g $GID $USERNAME && \
	# NOTE! -l flag prevents creation of gigabytes of sparse log file for some reason.
	# -p '*': no password, but not locked, which sshd rejects under UsePAM no.
	useradd -lmNs /bin/bash -p '*' -u $UID -g $GID $USERNAME && \
	mkdir -p /var/run/sshd && \
	echo "\
Port 22                                                \n\
PermitRootLogin no                                     \n\
PasswordAuthentication no                              \n\
KbdInteractiveAuthentication no                        \n\
UsePAM no                                              \n\
UseDNS no                                              \n\
AllowAgentForwarding no                                \n\
AllowTcpForwarding yes                                 \n\
GatewayPorts no                                        \n\
X11Forwarding no                                       \n\
PrintMotd no                                           \n\
TCPKeepAlive yes                                       \n\
PermitTunnel no                                        \n\
PidFile /run/sshd.pid                                  \n\
AcceptEnv LANG LC_*                                    \n\
Subsystem       sftp    internal-sftp                  \n\
AllowUsers $USERNAME" > /etc/ssh/sshd_config && \
echo 'if [[ -e "$HOME/.localrc" ]]; then source "$HOME/.localrc"; fi' >> /etc/skel/.bashrc

# Home is an emptyDir at runtime: the entrypoint copies these into it.
COPY image_config/basic-ssh-dev/USERHOME/.localrc /etc/skel/.localrc
COPY image_config/basic-ssh-dev/entrypoint.sh /entrypoint.sh

EXPOSE 22

USER root
CMD ["/entrypoint.sh"]
