# Contributing

Contributions that improve reliability, documentation, accessibility or chart correctness are welcome.

## Before opening a pull request

1. Open an issue first for significant changes so the proposed behaviour can be discussed.
2. Keep changes focused and explain the user-visible impact.
3. Never commit `.env`, API credentials, personal account data or downloaded market-data caches.
4. Install dependencies with `pip install -r requirements.txt`.
5. Run the checks:

   ```bash
   python -m compileall -q .
   node --check static/app.js
   ```

6. Include screenshots for visual changes, making sure they do not reveal tokens or private data.

Market-data handling must respect the [Upstox API usage policy](https://upstox.com/developer/api-documentation/api-usage-policy/).
