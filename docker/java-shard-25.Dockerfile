FROM eclipse-temurin:25.0.5.1_2-jdk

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
