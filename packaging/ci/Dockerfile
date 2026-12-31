# Copyright (c) 2026 Alex313031 and gz83.
# Ubuntu 22.04, linux/amd64. Update this digest deliberately with the packaging baseline.
FROM ubuntu:22.04@sha256:9040fa528ca1bf83869d9572c53fa2047335e980ac5606774b369d3363d97591

ARG TARGET_ARCH=amd64
ARG BUILDER_UID=1001
ARG BUILDER_GID=1001

# Sources belong to this container only. ARM64 binaries are executed by the
# runner's registered static QEMU interpreter (binfmt_misc, fix-binary flag).
RUN set -eu; \
    case "$TARGET_ARCH" in amd64|arm64) ;; *) exit 1 ;; esac; \
    rm -f /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; \
    printf '%s\n' \
      'deb [arch=amd64] http://archive.ubuntu.com/ubuntu jammy main universe' \
      'deb [arch=amd64] http://archive.ubuntu.com/ubuntu jammy-updates main universe' \
      'deb [arch=amd64] http://security.ubuntu.com/ubuntu jammy-security main universe' \
      > /etc/apt/sources.list; \
    if [ "$TARGET_ARCH" = arm64 ]; then \
      dpkg --add-architecture arm64; \
      printf '%s\n' \
        'deb [arch=arm64] http://ports.ubuntu.com/ubuntu-ports jammy main universe' \
        'deb [arch=arm64] http://ports.ubuntu.com/ubuntu-ports jammy-updates main universe' \
        'deb [arch=arm64] http://ports.ubuntu.com/ubuntu-ports jammy-security main universe' \
        >> /etc/apt/sources.list; \
    fi; \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates build-essential debhelper dpkg-dev fakeroot rpm \
      desktop-file-utils file unzip zip xz-utils zstd bzip2 \
      binutils-aarch64-linux-gnu \
      "libgtk-3-0:$TARGET_ARCH" "libasound2:$TARGET_ARCH" \
      "libdbus-glib-1-2:$TARGET_ARCH" "libx11-xcb1:$TARGET_ARCH" \
      "libstdc++6:$TARGET_ARCH" "libgcc-s1:$TARGET_ARCH" \
      "libc6:$TARGET_ARCH" "libatomic1:$TARGET_ARCH" "libxt6:$TARGET_ARCH"; \
    dpkg --audit > /tmp/dpkg-audit; \
    test ! -s /tmp/dpkg-audit; \
    rm -f /tmp/dpkg-audit; \
    rm -rf /var/lib/apt/lists/*

# Use the runner's identity so bind-mounted staging files remain writable.
RUN set -eu; \
    if ! getent group "$BUILDER_GID" > /dev/null; then \
      groupadd --gid "$BUILDER_GID" mercury; \
    fi; \
    useradd --uid "$BUILDER_UID" --gid "$BUILDER_GID" --create-home mercury

ENV HOME=/home/mercury
ENV LC_ALL=C.UTF-8
ENV TZ=UTC
USER mercury
