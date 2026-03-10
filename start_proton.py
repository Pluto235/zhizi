from __future__ import annotations

import logging

from backend.app import ProtonConfig, create_app


def main() -> None:
    config = ProtonConfig()
    app = create_app(config)
    logger = app.config["PROTON_LOGGER"]

    try:
        from waitress import serve

        logger.info("Starting Proton with waitress on %s:%s", config.host, config.port)
        serve(app, host=config.host, port=config.port, threads=8)
    except ImportError:
        logger.warning("waitress is not installed; falling back to Flask development server")
        app.run(host=config.host, port=config.port, debug=False, threaded=True)
    except Exception:
        logger.exception("Proton failed to start")
        raise


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.getLogger("proton").exception("Fatal process error")
        raise
