"""Development server entry point."""

import os

from recipe_manager import create_app

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("RM_HOST", "127.0.0.1")
    port = int(os.environ.get("RM_PORT", "5000"))
    debug = os.environ.get("RM_DEBUG", "1") == "1"
    app.run(host=host, port=port, debug=debug)
