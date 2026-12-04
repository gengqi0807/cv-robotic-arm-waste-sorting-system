import os

from .app import create_app


def main():
    app = create_app()
    app.run(host=os.environ.get("BACKEND_HOST", "0.0.0.0"),
            port=int(os.environ.get("BACKEND_PORT", "5002")), debug=False)


if __name__ == "__main__":
    main()
