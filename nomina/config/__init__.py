def __getattr__(name: str):
    if name in {"app", "celery_app"}:
        from nomina.config.celery import app

        return app
    raise AttributeError(name)


__all__ = ["celery_app"]
