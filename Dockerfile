# leebook 映像：Python、JavaScript、Rust、Lee 都能執行；Lean 要另外裝。
FROM rust:1-bookworm AS build
RUN cargo install lee --version 2.18.0 --locked
WORKDIR /src
COPY lee.toml ./
COPY native native
COPY src src
RUN lee build

FROM rust:1-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends python3 nodejs \
    && rm -rf /var/lib/apt/lists/* && useradd --create-home book
COPY --from=build /usr/local/cargo/bin/lee /usr/local/bin/lee
COPY --from=build /src/build/leebook /usr/local/bin/leebook
COPY --chown=book examples /srv/notebooks
USER book
WORKDIR /srv/notebooks
EXPOSE 8766
CMD ["leebook", "--host", "0.0.0.0", "--port", "8766", "/srv/notebooks"]
# 筆記本裡的程式都會真的執行：只給自己用，不要開放到網際網路。
