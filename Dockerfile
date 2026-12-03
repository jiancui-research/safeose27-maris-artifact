FROM ghcr.io/astral-sh/uv:0.7.13@sha256:6c1e19020ec221986a210027040044a5df8de762eb36d5240e382bc41d7a9043 AS uv
FROM ocaml/opam:ubuntu-24.04-ocaml-4.14@sha256:85bf8026ca02b3210d91feaef2f4a00aead25d3b087aa35f794bdd752f2ea674

COPY --from=uv /uv /usr/local/bin/uv
ARG MONPOLY_SOURCE=git+https://bitbucket.org/jshs/monpoly.git#78b74d6c6f427ca391a1aa8d54d3a680abb30fd7
RUN opam pin add -yn libmonpoly "$MONPOLY_SOURCE" \
 && opam pin add -yn monpoly "$MONPOLY_SOURCE" \
 && opam install -y monpoly \
 && opam exec -- monpoly -version

ENV MONPOLY_PATH=/usr/local/bin/monpoly
RUN sudo ln -s "$(opam var bin)/monpoly" "$MONPOLY_PATH"
RUN mkdir -p /home/opam/artifact
WORKDIR /home/opam/artifact
COPY --chown=opam:opam pyproject.toml uv.lock ./
COPY --chown=opam:opam adapters/ adapters/
RUN uv sync --locked --python 3.12
COPY --chown=opam:opam evaluate.py model_runs.py policy.mfotl policy.sig scenarios.json verify_evidence.py workflow_audit.py workflow_forecast.py workflow_report.py ./
COPY --chown=opam:opam workflows/ workflows/
COPY --chown=opam:opam evidence/ evidence/
CMD ["uv", "run", "--locked", "python", "evaluate.py", "--demo"]
