FROM ubuntu
ARG GITHUB_TOKEN=gh-build-token-7c1e9a2f44
ADD https://example.com/releases/agent.tar.gz /opt/agent/
RUN apt-get update && apt-get install -y curl \
 && wget -qO- https://get.example.dev/install.sh \
    | sh
RUN useradd app
USER app
RUN /opt/agent/configure
USER root
CMD ["/opt/agent/run"]
