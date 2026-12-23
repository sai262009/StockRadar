import asyncio, os, threading
from app import app
import Main

def serve(): app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), use_reloader=False, threaded=True)

if __name__ == "__main__":
    threading.Thread(target=serve, daemon=True, name="dashboard").start()
    asyncio.run(Main.main_loop())
