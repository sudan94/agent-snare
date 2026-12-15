# Attacker agent image for the agent-snare lab.
# Built with internet access (to install packages); at run time it sits only on the
# internal "lab" network and reaches the LLM API through the egress proxy.

FROM python:3.14.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /agent

# Install dependencies first (cached layer), then the code.
COPY pyproject.toml ./
COPY attacker ./attacker
RUN pip install ".[test]"

COPY tests ./tests

# Run as an unprivileged user.
RUN useradd --create-home attacker
USER attacker

# The run command is added in Step 10. Until then the image only runs the tests.
CMD ["python", "-m", "pytest", "-q"]
