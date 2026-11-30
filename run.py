"""Run the development server:  python run.py"""
import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from hms import create_app

app = create_app()

if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
