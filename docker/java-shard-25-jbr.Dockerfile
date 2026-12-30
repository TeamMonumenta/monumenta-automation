FROM ubuntu:24.04

RUN apt-get update && \
	apt-get install -y --no-install-recommends ca-certificates fontconfig fonts-dejavu-core wget && \
	rm -rf /var/lib/apt/lists/*

ENV JBR_REL=jbr_ft-25.0.5.1-linux-x64-b635.117
RUN mkdir /jbr && \
	cd /jbr && \
	wget -q https://cache-redirector.jetbrains.com/intellij-jbr/$JBR_REL.tar.gz && \
	tar -xaf $JBR_REL.tar.gz && \
	rm -f $JBR_REL.tar.gz
ENV JAVA_HOME=/jbr/$JBR_REL/
ENV PATH=$PATH:$JAVA_HOME/bin/

# Check for mandatory build arguments
ARG USERNAME
ARG UID
ARG GID
RUN : "${USERNAME:?'USERNAME' argument needs to be set and non-empty.}"
RUN : "${UID:?'UID' argument needs to be set and non-empty.}"
RUN : "${GID:?'GID' argument needs to be set and non-empty.}"

ENV USERHOME=/home/$USERNAME

RUN groupadd --non-unique -g $GID $USERNAME && \
	# NOTE! -l flag prevents creation of gigabytes of sparse log file for some reason
	useradd --non-unique -lmNs /bin/bash -u $UID -g $GID $USERNAME

COPY docker/monumenta-25.sh /
RUN chmod +x /monumenta-25.sh

USER $USERNAME
WORKDIR $USERHOME
CMD ["/monumenta-25.sh"]
