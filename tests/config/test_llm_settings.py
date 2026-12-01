import os
import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def run_settings_probe(extra_env):
    env = os.environ.copy()
    for var in [
        "LLM_PARSER_ENABLED",
        "LLM_BASE_URL",
        "LLM_API_KEY",
        "LLM_MODEL",
        "LLM_TIMEOUT_SECONDS",
    ]:
        env.pop(var, None)
    env.update(extra_env)
    env.setdefault("DJANGO_SETTINGS_MODULE", "nomina.config.settings")
    env.setdefault("DJANGO_DEBUG", "True")

    cmd = [
        sys.executable,
        "-c",
        (
            # settings.py loads the developer's .env on import, which would
            # refill the variables removed above; skip it so only env applies.
            "import environ; "
            "environ.Env.read_env = classmethod(lambda cls, *a, **k: None); "
            "import django; django.setup(); "
            "from django.conf import settings; "
            "print(settings.LLM_PARSER_ENABLED); "
            "print(settings.LLM_BASE_URL); "
            "print(settings.LLM_API_KEY); "
            "print(settings.LLM_MODEL); "
            "print(settings.LLM_TIMEOUT_SECONDS)"
        ),
    ]
    return subprocess.run(
        cmd, capture_output=True, text=True, env=env, cwd=str(PROJECT_ROOT)
    )


def test_llm_settings_use_local_ollama_defaults():
    result = run_settings_probe({})

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "True",
        "http://ollama:11434/v1",
        "ollama",
        "llama3.1:8b",
        "45",
    ]


def test_llm_settings_can_be_overridden_from_environment():
    result = run_settings_probe(
        {
            "LLM_PARSER_ENABLED": "False",
            "LLM_BASE_URL": "http://host.docker.internal:11434/v1",
            "LLM_API_KEY": "local-key",
            "LLM_MODEL": "mistral:7b",
            "LLM_TIMEOUT_SECONDS": "12",
        }
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "False",
        "http://host.docker.internal:11434/v1",
        "local-key",
        "mistral:7b",
        "12",
    ]
