"""Open the search page after Uvicorn has bound the local port."""
import webbrowser

import uvicorn


class LocalServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started:
            url = "http://127.0.0.1:8000/"
            print(f"Open {url} in your browser. Press Ctrl+C here to stop.")
            webbrowser.open(url)


if __name__ == "__main__":
    LocalServer(uvicorn.Config("catalogiq.api:app", host="127.0.0.1", port=8000)).run()
