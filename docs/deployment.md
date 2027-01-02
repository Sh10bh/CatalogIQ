# Standalone release checklist

The [hosted demo](https://catalogiq-demo.onrender.com/) serves 12 invented products across two isolated catalogues. The same Python package serves the playground, interactive API documentation and HTTP search endpoint. No store connection is required.

The live demo uses a manually deployed Docker service with automatic deployments off. After changing main, wait for CI to pass, deploy the checked revision on Render and run the hosted verification workflow. The optional Blueprint for new installations uses checksPass.

## Image assets and rollback

The build downloads the pinned English MiniLM tokenizer and quantized ONNX file and verifies their SHA-256 digests. It then builds two FAISS indexes from the allowlisted example files. Startup loads and verifies those files and exercises inference before readiness. There is no runtime download, mounted data directory or external database. Use one worker and the provided 512 MiB Compose memory limit.

Keep [v0.1.0](https://github.com/Sh10bh/CatalogIQ/releases/tag/v0.1.0) available for a keyword-only rollback. Restore commit `713994d47159c985888b69506f40188a2d52210f` through the service dashboard if needed, then run the smoke script without --vectors and with --revision set to that SHA. Confirm the two demo catalogue counts and leave automatic deploys off.

## Test before publishing

From the project root, run the following on a machine with Python 3.12 and Docker Compose.

```bash
python bootstrap.py
docker compose up --build --detach --wait --wait-timeout 90
python scripts/smoke_api.py --vectors
docker compose restart
python scripts/smoke_api.py --vectors
docker compose down
```

The GitHub Actions workflow **CatalogIQ checks** runs these checks on pushes and pull requests. It checks that the service runs as a non-root user and the image contains only the two example catalogues. A local Python run alone does not verify the container.

## Host a separate copy on Render

1. Push the reviewed source to an empty GitHub repository on `main`. Keep the local data folder, exported CSVs, evaluation files, credentials and private archives outside that repository. Only the code and sample files are needed.
2. Wait for **CatalogIQ checks** to pass. Investigate any build, packaging or restart failure before continuing.
3. Create a [Render Blueprint](https://dashboard.render.com/blueprints) from this repository using `render.yaml`. Review the proposed resources before approving. The specification requests a single free Docker web service in Singapore. Decline any paid resource. No environment secrets or database should be added.
4. Use the URL Render actually assigns. Visit its root page and select **Electronics**. Verify that “Products under ₹500” returns one lamp and “Products up to ₹500” returns two. Confirm the same results in another browser.
5. Run **Verify hosted CatalogIQ** under GitHub Actions on the deployed branch. Enter the host label before `.onrender.com`. The workflow checks that the service reports the expected commit and then checks both catalogues. Repeat after restarting the service.
6. Record the URL, verified commit, workflow run and date. Publish a stable tag only after these checks pass against the intended stable build. Use the exact commit checked by the hosted workflow.

Free web services can sleep when idle. The client allows for startup time. The first request may take longer than subsequent searches. Check workspace usage limits before sharing a demo widely.

## Run the external check from a terminal

From the corresponding Git checkout, replace SERVICE with the assigned subdomain. This also works in PowerShell.

```bash
python scripts/smoke_api.py --render-service SERVICE --revision "$(git rev-parse HEAD)"
```

The service obtains the revision from Render's `RENDER_GIT_COMMIT` variable. If the deployed revision differs or is missing, investigate the selected branch and service before tagging. For a generic host without revision information, `python scripts/smoke_api.py https://YOUR-HOST` checks behaviour only.

## Rollback

Keep the last verified commit and test run available. If a new version fails, restore the last known working revision through the host, verify that exact revision and rerun the search checks. For a first deployment without a verified version, suspend a failing demo until repaired.

## References

- [Render Blueprint specification](https://render.com/docs/blueprint-spec)
- [Free instance limits](https://render.com/docs/free)
- [Render environment variables](https://render.com/docs/environment-variables)
